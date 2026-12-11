"""`python -m evals.run [--modes rules,single_pass,agent] [--repeats 3] [--cases fixtures/cases] [--workers 4] [--limit N]`

Runs every labeled case in each mode against a THROWAWAY database (never the live one), then
writes artifacts/evals/<UTC timestamp>/{results.jsonl, summary.json, summary.md}.

LLM modes call the configured real model (MODEL_API_KEY required); `--modes rules` is free.
Metrics (evals.metrics): flag precision/recall/F1 (positive = escalate), key-finding recall,
supported-claim rate before/after G5, gap correctness, self-correction trigger rate,
retrieval iterations, latency p50/p95, tokens and cost per case, mean ± sd across repeats.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _prepare_env(tmp: str) -> None:
    os.environ["DATA_DIR"] = tmp
    os.environ["RUN_BACKGROUND_WORKERS"] = "false"
    os.environ.setdefault("RUNS_PER_MINUTE", "10000")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", default="rules,single_pass,agent")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--cases", default=None, help="folder of labeled cases (default: fixtures/cases)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="only the first N cases (smoke test)")
    ap.add_argument("--out", default="artifacts/evals")
    args = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="caselens-eval-")
    _prepare_env(tmp)

    from app import db, seed_demo, services
    from app.agent.graph import runtime
    from app.config import get_settings, reset_settings
    from app.models import User
    from evals.baselines import MODES
    from evals.metrics import key_finding_hits, summarize

    reset_settings()
    settings = get_settings()
    seed_demo.seed()
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    llm = None
    if any(m != "rules" for m in modes):
        from app.llm import get_llm

        llm = get_llm()
        runtime.configure(llm=llm, checkpoint_path=str(Path(tmp) / "checkpoints.db"))
    user_row = db.query_one("SELECT id, username, role FROM users WHERE username = 'reviewer'")
    user = User(id=user_row["id"], username=user_row["username"], role=user_row["role"])

    cases_dir = Path(args.cases or Path(settings.fixtures_dir) / "cases")
    case_dirs = sorted(p for p in cases_dir.iterdir() if (p / "label.json").exists())
    if args.limit:
        case_dirs = case_dirs[: args.limit]

    jobs = [(mode, rep, cd) for mode in modes for rep in range(1, (1 if mode == "rules" else args.repeats) + 1) for cd in case_dirs]
    print(f"{len(case_dirs)} cases × modes {modes} → {len(jobs)} runs (model {settings.model_id if llm else 'n/a'})", flush=True)

    def one(mode: str, rep: int, cd: Path) -> dict[str, Any]:
        label = json.loads((cd / "label.json").read_text())
        case_id = services.create_case(f"eval {mode} r{rep} {cd.name}", user)
        for name in ("email.eml", "invoice.pdf", "transactions.csv"):
            if (cd / name).exists():
                services.upload(case_id, name, (cd / name).read_bytes(), "eval")
        try:
            out = MODES[mode](case_id, user, llm)
        except Exception as exc:  # noqa: BLE001 — an error is a result, not a crash
            out = {"risk": "error", "report": {}, "citation_stats": {}, "latency_s": 0.0, "llm_calls": 0, "input_tokens": 0,
                   "output_tokens": 0, "cost_usd": 0.0, "plan_revisions": 0, "retrieval_steps": 0, "error": f"{type(exc).__name__}: {exc}"}
        hit, total = key_finding_hits(label, out.get("report") or {})
        db.close_thread_connection()
        return {"mode": mode, "repeat": rep, "case": cd.name, "tags": label["tags"], "expected": label["expected_risk"],
                "predicted": out["risk"], "kf_hit": hit, "kf_total": total, **{k: v for k, v in out.items() if k not in ("risk",)}}

    started = time.time()
    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(one, *j) for j in jobs]
        for i, f in enumerate(as_completed(futures), 1):
            r = f.result()
            results.append(r)
            mark = "ok " if r["predicted"] == r["expected"] else "XX "
            print(f"[{i}/{len(jobs)}] {mark}{r['mode']:<11} r{r['repeat']} {r['case']:<34} expected={r['expected']:<21} got={r['predicted']}"
                  + (f"  ({r.get('error')})" if r.get("error") else ""), flush=True)

    summary = summarize(results)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out) / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {"date_utc": stamp, "model_id": settings.model_id if llm else None, "effort": settings.model_effort,
            "cases": len(case_dirs), "modes": modes, "repeats": args.repeats, "wall_clock_s": round(time.time() - started, 1),
            "python": sys.version.split()[0], "platform": platform.platform(), "fixtures": str(cases_dir)}
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as fh:
        for r in sorted(results, key=lambda r: (r["mode"], r["repeat"], r["case"])):
            fh.write(json.dumps(r, default=str) + "\n")
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, "modes": summary}, indent=2, default=str), encoding="utf-8")
    (out_dir / "summary.md").write_text(render_md(meta, summary), encoding="utf-8")
    print(render_md(meta, summary))
    print(f"wrote {out_dir}")


def render_md(meta: dict[str, Any], summary: dict[str, Any]) -> str:
    keys = ["accuracy", "precision", "recall", "f1", "key_finding_recall", "supported_claim_rate_before_g5", "gap_correctness",
            "self_correction_trigger_rate", "mean_retrieval_steps", "latency_p50_s", "latency_p95_s", "mean_input_tokens",
            "mean_output_tokens", "mean_cost_usd", "errors"]
    modes = list(summary)
    lines = [f"# CaseLens eval — {meta['date_utc']}", "",
             f"Model: `{meta['model_id']}` (effort {meta['effort']}) · cases: {meta['cases']} · repeats (LLM modes): {meta['repeats']} · "
             f"wall clock: {meta['wall_clock_s']} s", "",
             "| metric | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for k in keys:
        cells = []
        for m in modes:
            v = summary[m]["metrics"][k]
            fmt = "{:.4f}" if "cost" in k else "{:.2f}" if v["mean"] < 100 else "{:.0f}"
            cells.append(fmt.format(v["mean"]) + (f" ± {fmt.format(v['sd'])}" if summary[m]["repeats"] > 1 else ""))
        lines.append(f"| {k} | " + " | ".join(cells) + " |")
    lines += ["", "## Confusion (expected→predicted, all repeats)", ""]
    for m in modes:
        lines.append(f"- **{m}**: " + ", ".join(f"{k}: {v}" for k, v in summary[m]["confusion"].items()))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
