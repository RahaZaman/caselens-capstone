"""FastAPI application entry point.

- SessionMiddleware: signed, HttpOnly, SameSite=Lax cookie (settings.session_secret)
- lifespan: init schema + seed users/reference data, start the run worker and the outbox
  dispatcher, and continue runs interrupted by a restart
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.observability import configure_logging
from app.routes import auth, cases, evidence, health, reviews, runs

configure_logging()

# Same headers nginx sends in the docker compose deployment (web/nginx.conf).
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    from app import seed_demo
    from app.outbox import OutboxDispatcher
    from app.worker import RunWorker

    seed_demo.seed()
    workers = []
    if get_settings().run_background_workers:
        workers = [RunWorker(), OutboxDispatcher()]
        for w in workers:
            w.start()
    yield
    for w in workers:
        w.stop()


app = FastAPI(title="CaseLens API", version="1.0.0", docs_url="/api/v1/docs", openapi_url="/api/v1/openapi.json", lifespan=lifespan)
_s = get_settings()
app.add_middleware(SessionMiddleware, secret_key=_s.session_secret, session_cookie="caselens_session",
                   max_age=_s.session_max_age_s, same_site="lax", https_only=_s.cookie_secure)


@app.middleware("http")
async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/docs"):  # Swagger UI loads its own assets
        return response
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    return response


@app.exception_handler(NotImplementedError)
async def not_implemented_handler(_: Request, exc: NotImplementedError) -> JSONResponse:
    return JSONResponse(status_code=501, content={"detail": f"Not implemented: {exc}"})


API = "/api/v1"
for module in (health, auth, cases, evidence, runs, reviews):
    app.include_router(module.router, prefix=API)

# Single-service deployment (Cloud Run): FastAPI also serves the built React UI.
# Under docker compose STATIC_DIR is unset and nginx in the web container serves it instead.
_static = Path(_s.static_dir) if _s.static_dir else None
if _static and (_static / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        candidate = (_static / path).resolve()
        if path and not path.startswith("api/") and candidate.is_file() and _static.resolve() in candidate.parents:
            return FileResponse(candidate)
        if path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})  # type: ignore[return-value]
        return FileResponse(_static / "index.html")
