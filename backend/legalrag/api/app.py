"""FastAPI application factory. Run: uvicorn legalrag.api.app:create_app --factory"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from legalrag.analysis.store import recover_interrupted_analyses
from legalrag.config import Settings, get_settings
from legalrag.db import Database, migrate
from legalrag.generation.llm import LLM, OpenAICompatLLM, RateLimiter
from legalrag.ingest.jobs import recover_interrupted
from legalrag.retrieval.embedder import BgeEmbedder, Embedder
from legalrag.retrieval.rerank import CrossEncoderReranker, Reranker


def api_error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _load(name: str, factory):
    try:
        return factory(name)
    except Exception as exc:  # noqa: BLE001 - fail fast with a readable message
        raise RuntimeError(f"Could not load model {name}: {exc}") from exc


MISSING_KEY = (
    "Set LLM_API_KEY (or GROQ_API_KEY) to use the hosted LLM, or point LLM_BASE_URL at a local "
    "server such as Ollama."
)


def _build_llm(settings: Settings) -> LLM:
    if not settings.llm_api_key and not settings.llm_is_local:
        raise RuntimeError(MISSING_KEY)
    return OpenAICompatLLM(
        settings.llm_base_url,
        settings.llm_api_key,
        RateLimiter(settings.llm_rpm, settings.llm_tpm),
        reasoning_effort=settings.llm_reasoning_effort,
    )


def create_app(
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    llm: LLM | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        if llm is None:
            _build_llm(settings)  # fail fast on a missing key before loading models
        db = Database(settings.db_path)
        migrate(db)
        recover_interrupted(db)
        recover_interrupted_analyses(db)
        app.state.settings = settings
        app.state.db = db
        app.state.embedder = embedder or _load(settings.embed_model, BgeEmbedder)
        app.state.reranker = reranker or _load(settings.rerank_model, CrossEncoderReranker)
        app.state.llm = llm or _build_llm(settings)
        yield

    app = FastAPI(title="LegalRAG API", version="2.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    from legalrag.api.routes_analysis import router as analysis_router
    from legalrag.api.routes_chat import router as chat_router
    from legalrag.api.routes_docs import router as docs_router
    from legalrag.api.routes_eval import router as eval_router
    from legalrag.api.routes_search import router as search_router

    app.include_router(docs_router)
    app.include_router(search_router)
    app.include_router(eval_router)
    app.include_router(chat_router)
    app.include_router(analysis_router)
    return app
