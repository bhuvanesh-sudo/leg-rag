"""Read-only access to stored evaluation runs."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from legalrag.api.app import api_error
from legalrag.eval_runs import get_eval_run, list_eval_runs
from legalrag.schemas import EvalRun

router = APIRouter(prefix="/eval", tags=["eval"])


class EvalRunList(BaseModel):
    runs: list[EvalRun]


@router.get("/runs", response_model=EvalRunList)
def get_runs(request: Request):
    with request.app.state.db.session() as conn:
        return EvalRunList(runs=list_eval_runs(conn))


@router.get("/runs/{run_id}", response_model=EvalRun)
def get_run(request: Request, run_id: int):
    with request.app.state.db.session() as conn:
        run = get_eval_run(conn, run_id)
    if run is None:
        raise api_error(404, "not_found", "Eval run not found.")
    return run
