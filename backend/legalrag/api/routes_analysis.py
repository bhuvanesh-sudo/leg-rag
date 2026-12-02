"""Risk scan, worry list and comparison: start with POST, poll with GET."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from legalrag.analysis.jobs import compare_job, risk_job, worry_job
from legalrag.analysis.prompts import ANALYSIS_PROMPT_VERSION
from legalrag.analysis.store import get_state, mark_running
from legalrag.api.app import api_error
from legalrag.api.routes_search import require_ready
from legalrag.schemas import AnalysisState

router = APIRouter(tags=["analysis"])


class Rerun(BaseModel):
    rerun: bool = False


class CompareRequest(BaseModel):
    doc_a: str
    doc_b: str
    rerun: bool = False


def _respond(status_code: int, state: AnalysisState) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=state.model_dump())


def _start(
    request: Request,
    tasks: BackgroundTasks,
    doc_key: str,
    kind: str,
    doc_ids: list[str],
    rerun: bool,
    job: Callable[[str], None],
) -> JSONResponse:
    with request.app.state.db.session() as conn:
        state = get_state(conn, doc_key, kind)
        if state and state.status == "running":
            return _respond(202, state)
        if (
            state
            and state.status == "ready"
            and state.prompt_version == ANALYSIS_PROMPT_VERSION
            and not rerun
        ):
            return _respond(200, state)
        run_id = mark_running(conn, doc_key, kind, doc_ids, ANALYSIS_PROMPT_VERSION)
        state = get_state(conn, doc_key, kind)
    tasks.add_task(job, run_id)
    return _respond(202, state)


def _read(request: Request, doc_key: str, kind: str) -> AnalysisState:
    with request.app.state.db.session() as conn:
        state = get_state(conn, doc_key, kind)
    if state is None:
        raise api_error(404, "not_run", "This analysis has not been run yet.")
    return state


def _doc_key(request: Request, doc_id: str) -> str:
    with request.app.state.db.session() as conn:
        return require_ready(conn, doc_id).sha256


def _pair_key(request: Request, doc_a: str, doc_b: str) -> str:
    if doc_a == doc_b:
        raise api_error(422, "same_document", "Choose two different documents.")
    return f"{_doc_key(request, doc_a)}:{_doc_key(request, doc_b)}"


@router.post("/documents/{doc_id}/risk", response_model=AnalysisState)
def start_risk(request: Request, tasks: BackgroundTasks, doc_id: str, body: Rerun | None = None):
    key = _doc_key(request, doc_id)
    state = request.app.state
    return _start(
        request,
        tasks,
        key,
        "risk",
        [doc_id],
        bool(body and body.rerun),
        lambda run_id: risk_job(state, doc_id, key, run_id),
    )


@router.get("/documents/{doc_id}/risk", response_model=AnalysisState)
def read_risk(request: Request, doc_id: str):
    return _read(request, _doc_key(request, doc_id), "risk")


@router.post("/documents/{doc_id}/worry", response_model=AnalysisState)
def start_worry(request: Request, tasks: BackgroundTasks, doc_id: str, body: Rerun | None = None):
    key = _doc_key(request, doc_id)
    state = request.app.state
    return _start(
        request,
        tasks,
        key,
        "worry",
        [doc_id],
        bool(body and body.rerun),
        lambda run_id: worry_job(state, doc_id, key, run_id),
    )


@router.get("/documents/{doc_id}/worry", response_model=AnalysisState)
def read_worry(request: Request, doc_id: str):
    return _read(request, _doc_key(request, doc_id), "worry")


@router.post("/compare", response_model=AnalysisState)
def start_compare(request: Request, tasks: BackgroundTasks, body: CompareRequest):
    key = _pair_key(request, body.doc_a, body.doc_b)
    state = request.app.state
    return _start(
        request,
        tasks,
        key,
        "compare",
        [body.doc_a, body.doc_b],
        body.rerun,
        lambda run_id: compare_job(state, body.doc_a, body.doc_b, key, run_id),
    )


@router.get("/compare", response_model=AnalysisState)
def read_compare(request: Request, doc_a: str, doc_b: str):
    return _read(request, _pair_key(request, doc_a, doc_b), "compare")
