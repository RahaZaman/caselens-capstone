"""Server configuration, loaded from environment (.env via docker compose).

Every security-relevant value (ticket destination, budgets, limits) is fixed here and never
taken from request bodies or model output.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    # nvidia    = NVIDIA NIM, OpenAI-compatible endpoint (real runs, evals, adversarial tests).
    # anthropic = Claude via the official SDK (also supported).
    # offline   = deterministic stand-in (app.llm.offline) for CI and UI testing without a key.
    llm_provider: Literal["nvidia", "anthropic", "offline"] = "nvidia"
    model_id: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    model_api_key: str = ""
    model_effort: Literal["low", "medium", "high"] = "medium"
    model_max_tokens: int = 8000
    model_base_url: str = "https://integrate.api.nvidia.com/v1"  # nvidia only
    model_calls_per_minute: int = 35  # nvidia only: stay under the free tier's per-minute limit

    # agent budgets
    max_iterations: int = 4
    run_timeout_s: int = 180
    max_retrieval_steps: int = 3

    # auth
    session_secret: str = "dev-only-insecure"
    session_max_age_s: int = 8 * 3600
    cookie_secure: bool = False  # set true behind HTTPS
    demo_reviewer_password: str = "reviewer"
    demo_analyst_password: str = "analyst"
    demo_reviewer2_password: str = "reviewer2"

    # open access: no login page. Each browser gets its own guest workspace (see app.auth.create_guest);
    # case isolation and the approval gate still apply. Off by default; .env.example turns it on.
    open_access: bool = False
    runs_per_day: int = 60     # whole-site cap on runs in 24 h while open_access is on (G8); 0 = no cap

    # uploads / rate limits (G1, G8)
    max_upload_bytes: int = 5 * 1024 * 1024
    runs_per_minute: int = 5
    uploads_per_minute: int = 20
    logins_per_minute: int = 10
    reviews_per_minute: int = 30

    # ticket destination (fixed; G6/G7/G9)
    ticket_sink_url: str = "http://ticket-sink:8001/tickets"
    ticket_sink_token: str = ""

    # storage
    data_dir: str = "/data"
    fixtures_dir: str = str(next((p for p in (Path(__file__).resolve().parents[1] / "fixtures",
                                              Path(__file__).resolve().parents[2] / "fixtures") if p.is_dir()),
                                 Path("/app/fixtures")))

    # background threads (disabled in unit tests, which drive the worker directly)
    run_background_workers: bool = True

    # Cloud Run deployment (deploy/cloudrun/). All optional; defaults keep docker compose behaviour.
    static_dir: str = ""            # serve the built React UI from FastAPI (single-service deploy)
    originals_path: str = ""        # e.g. a Cloud Storage FUSE mount for uploaded originals
    log_format: Literal["text", "json"] = "text"  # json = structured logs for Cloud Logging
    ticket_sink_audience: str = ""  # Cloud Run IAM: send an ID token for this audience to ticket-sink

    @property
    def db_path(self) -> str:
        return f"{self.data_dir}/cases.db"

    @property
    def checkpoint_db_path(self) -> str:
        return f"{self.data_dir}/checkpoints.db"

    @property
    def originals_dir(self) -> str:
        return self.originals_path or f"{self.data_dir}/originals"

    @property
    def ticket_destination_label(self) -> str:
        """Shown to the reviewer next to the ticket. Display only; never editable."""
        return f"{self.ticket_sink_url} (fixed in server config)"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    """Tests change env vars between cases; drop the cached Settings."""
    get_settings.cache_clear()
