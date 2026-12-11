"""Graph wiring.

    load_evidence → plan ─┬→ execute_check → assess ─┬→ execute_check (next comparator)
                          ├→ retrieve ───────→ assess ├→ retrieve (verify_authorized_change: agentic RAG)
                          └→ synthesize ←─────────────┘  (no pending checks, or budget exhausted)
    synthesize → verify_citations → [escalate] draft_ticket → human_review ⟲ (edit → new version)
                                    [else]     finalize       approve / reject → finalize

Budgets: assess() marks pending checks skipped with an explicit gap once RUN_TIMEOUT_S is
exhausted and stops revising after MAX_ITERATIONS; LangGraph's recursion_limit is the backstop.
Checkpointer: SqliteSaver on settings.checkpoint_db_path, thread_id = run_id.
"""

from __future__ import annotations

import sqlite3
import threading
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from app.agent import nodes
from app.agent.state import AgentState
from app.config import get_settings
from app.llm.base import LLM

RECURSION_LIMIT = 80


def route_next(state: dict[str, Any]) -> str:
    """After plan / assess: 'execute_check' | 'retrieve' | 'synthesize'."""
    step = next((p for p in state.get("plan", []) if p["status"] == "pending"), None)
    if step is None:
        return "synthesize"
    return "retrieve" if step["kind"] == "verify_authorized_change" else "execute_check"


# kept for the names used in docs / README
route_after_assess = route_next


def route_after_verify(state: dict[str, Any]) -> str:
    return "draft_ticket" if state.get("report", {}).get("risk") == "escalate" else "finalize"


def route_after_review(state: dict[str, Any]) -> str:
    return "human_review" if (state.get("review") or {}).get("decision") == "edit" else "finalize"


def build_graph(checkpointer: Any, llm: LLM) -> Any:
    g = StateGraph(AgentState)
    g.add_node("load_evidence", nodes.load_evidence)
    g.add_node("plan", lambda s: nodes.plan(s, llm))
    g.add_node("execute_check", nodes.execute_check)
    g.add_node("assess", lambda s: nodes.assess(s, llm))
    g.add_node("retrieve", lambda s: nodes.retrieve(s, llm))
    g.add_node("synthesize", lambda s: nodes.synthesize(s, llm))
    g.add_node("verify_citations", nodes.verify_citations)
    g.add_node("draft_ticket", nodes.draft_ticket)
    g.add_node("human_review", nodes.human_review)
    g.add_node("finalize", nodes.finalize)

    g.add_edge(START, "load_evidence")
    g.add_edge("load_evidence", "plan")
    g.add_conditional_edges("plan", route_next, ["execute_check", "retrieve", "synthesize"])
    g.add_edge("execute_check", "assess")
    g.add_edge("retrieve", "assess")
    g.add_conditional_edges("assess", route_next, ["execute_check", "retrieve", "synthesize"])
    g.add_edge("synthesize", "verify_citations")
    g.add_conditional_edges("verify_citations", route_after_verify, ["draft_ticket", "finalize"])
    g.add_edge("draft_ticket", "human_review")
    g.add_conditional_edges("human_review", route_after_review, ["human_review", "finalize"])
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)


class Runtime:
    """Process-wide compiled graph. Tests and evals call configure() to inject an LLM or a
    different checkpoint file."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._graph: Any = None
        self._llm: LLM | None = None
        self._conn: sqlite3.Connection | None = None
        self._path: str | None = None

    def configure(self, llm: LLM | None = None, checkpoint_path: str | None = None) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
            self._graph, self._conn = None, None
            self._llm = llm
            self._path = checkpoint_path

    @property
    def llm(self) -> LLM:
        if self._llm is None:
            from app.llm import get_llm

            self._llm = get_llm()
        return self._llm

    @property
    def graph(self) -> Any:
        with self._lock:
            if self._graph is None:
                path = self._path or get_settings().checkpoint_db_path
                self._conn = sqlite3.connect(path, check_same_thread=False)
                self._conn.execute("PRAGMA journal_mode=WAL")
                saver = SqliteSaver(self._conn)
                saver.setup()
                self._graph = build_graph(saver, self.llm)
            return self._graph


runtime = Runtime()


def run_config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": RECURSION_LIMIT}
