"""Run analyses as background jobs whose status and result live in analysis_cache.

Each job owns a run id from mark_running. Its final write only lands while that run is still
the row's live run, so a job that was superseded, or whose document was reindexed or deleted
meanwhile, cannot overwrite or resurrect the row. LLM calls happen outside any write
transaction: sessions are short and each one commits before the next slow step.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from pydantic import BaseModel

from legalrag.analysis.compare import run_compare
from legalrag.analysis.prompts import ANALYSIS_PROMPT_VERSION
from legalrag.analysis.risk import run_risk
from legalrag.analysis.store import get_state, is_current, mark_failed, mark_ready, mark_running
from legalrag.analysis.worry import run_worry
from legalrag.db import Database
from legalrag.generation.llm import LLMError
from legalrag.schemas import RiskReport

logger = logging.getLogger(__name__)
UNEXPECTED = "The analysis failed unexpectedly. Run it again."


def run_job(
    db: Database, doc_key: str, kind: str, run_id: str, compute: Callable[[], BaseModel]
) -> None:
    """Compute and store a result; record a readable error instead of raising."""
    try:
        result = compute()
    except LLMError as exc:
        error = exc.message
    except Exception:  # noqa: BLE001 - a background job must always end in a stored state
        logger.exception("%s analysis failed for %s", kind, doc_key)
        error = UNEXPECTED
    else:
        with db.session() as conn:
            mark_ready(conn, doc_key, kind, result.model_dump(), run_id)
        return
    with db.session() as conn:
        mark_failed(conn, doc_key, kind, error, run_id)


def _scan(state, doc_id: str) -> RiskReport:
    with state.db.session() as conn:
        return run_risk(conn, doc_id, state.llm, state.settings.utility_model)


def _risk_for_worry(state, doc_id: str, doc_key: str, run_id: str) -> RiskReport:
    """Reuse a current risk scan, or run one and store it while the worry run is still live."""
    with state.db.session() as conn:
        cached = get_state(conn, doc_key, "risk")
    if (
        cached
        and cached.status == "ready"
        and cached.prompt_version == ANALYSIS_PROMPT_VERSION
        and cached.result
    ):
        return RiskReport(**cached.result)
    report = _scan(state, doc_id)
    with state.db.session() as conn:
        risk = get_state(conn, doc_key, "risk")
        if is_current(conn, doc_key, "worry", run_id) and not (risk and risk.status == "running"):
            risk_run = mark_running(conn, doc_key, "risk", [doc_id], ANALYSIS_PROMPT_VERSION)
            mark_ready(conn, doc_key, "risk", report.model_dump(), risk_run)
    return report


def risk_job(state, doc_id: str, doc_key: str, run_id: str) -> None:
    run_job(state.db, doc_key, "risk", run_id, lambda: _scan(state, doc_id))


def worry_job(state, doc_id: str, doc_key: str, run_id: str) -> None:
    def compute():
        risk = _risk_for_worry(state, doc_id, doc_key, run_id)
        return run_worry(risk, state.llm, state.settings.answer_model)

    run_job(state.db, doc_key, "worry", run_id, compute)


def compare_job(state, doc_a: str, doc_b: str, doc_key: str, run_id: str) -> None:
    def compute():
        with state.db.session() as conn:
            return run_compare(
                conn,
                doc_a,
                doc_b,
                state.embedder,
                state.reranker,
                state.llm,
                state.settings.answer_model,
            )

    run_job(state.db, doc_key, "compare", run_id, compute)
