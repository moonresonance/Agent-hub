"""FastAPI application entrypoint with Windows Proactor policy and dual API prefixes."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    _backend_root = str(Path(__file__).resolve().parents[1])
    if _backend_root not in sys.path:
        sys.path.insert(0, _backend_root)

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.api.v1 import api_router
from app.context.service import ContextManager
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.intent.router import IntentRouter
from app.observability.service import MonitoringService
from app.observability.tracer import ObservabilityService
from app.ocr.providers import PyPDFOCRProvider, RapidOCRProvider, TesseractOCRProvider
from app.ocr.service import OCRService
from app.providers.embedding_client import EmbeddingClient
from app.providers.llm_client import LLMClient
from app.providers.ocr_client import OCRClient
from app.providers.registry import ProviderRegistry
from app.providers.rerank_client import RerankerClient
from app.storage.db import DatabaseManager
from app.storage.migrations import run_migrations
from app.storage.vector_store import VectorStore
from app.tools.builtins import register_builtin_tools
from app.tools.demo_mcp_server import build_demo_mcp_server
from app.tools.mcp_manager import MCPClientManager
from app.tools.registry import ToolRegistry
from app.wiki.service import WikiService
from app.workflow.engine import WorkflowEngine
from app.workflow.templates import seed_workflow_templates


def create_app(
    settings: Settings | None = None,
    *,
    langsmith_client_factory: Callable[
        [str, str, Callable[[Exception], None]], Any
    ]
    | None = None,
) -> FastAPI:
    """Create and configure the agent-hub FastAPI application."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    demo_mcp = build_demo_mcp_server()
    mcp_http_app = demo_mcp.streamable_http_app(streamable_http_path="/")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = DatabaseManager(
            resolved_settings.resolved_db_path,
            vector_backend_preference=resolved_settings.vector_backend,
        )
        await db.connect()
        await run_migrations(db)

        vector_store = VectorStore(db)
        tracer = ObservabilityService(
            db,
            langsmith_client_factory=langsmith_client_factory,
        )
        monitoring = MonitoringService(db, tracer)
        registry = ProviderRegistry(db, resolved_settings)
        await registry.seed_defaults()

        resolved_settings.resolved_uploads_dir.mkdir(parents=True, exist_ok=True)

        llm_client = LLMClient(registry, tracer)
        embedding_client = EmbeddingClient(registry, tracer)
        ocr_client = OCRClient(registry, tracer, llm_client)
        ocr_client.register_provider(RapidOCRProvider())
        ocr_client.register_provider(PyPDFOCRProvider(ocr_client))
        ocr_client.register_provider(TesseractOCRProvider())
        rerank_client = RerankerClient(registry, tracer)

        wiki_service = WikiService(
            db,
            vector_store,
            embedding_client,
            tracer,
            resolved_settings,
            ocr_client=ocr_client,
            llm_client=llm_client,
            rerank_client=rerank_client,
        )
        context_manager = ContextManager(db, llm_client, tracer)
        ocr_service = OCRService(
            db,
            resolved_settings,
            ocr_client,
            wiki_service,
            context_manager,
            tracer,
        )

        tool_registry = ToolRegistry(tracer)
        register_builtin_tools(
            tool_registry,
            wiki_service=wiki_service,
            context_manager=context_manager,
        )
        mcp_manager = MCPClientManager(db, tracer)
        await mcp_manager.seed_defaults()

        await seed_workflow_templates(db)
        intent_router = IntentRouter(db, llm_client, tracer)
        await intent_router.seed_defaults()

        workflow_engine = WorkflowEngine(
            db,
            tracer,
            llm_client=llm_client,
            wiki_service=wiki_service,
            ocr_service=ocr_service,
            context_manager=context_manager,
            intent_router=intent_router,
            tool_registry=tool_registry,
            mcp_manager=mcp_manager,
        )

        app.state.settings = resolved_settings
        app.state.db = db
        app.state.vector_store = vector_store
        app.state.tracer = tracer
        app.state.monitoring = monitoring
        app.state.registry = registry
        app.state.llm_client = llm_client
        app.state.embedding_client = embedding_client
        app.state.ocr_client = ocr_client
        app.state.rerank_client = rerank_client
        app.state.wiki_service = wiki_service
        app.state.context_manager = context_manager
        app.state.ocr_service = ocr_service
        app.state.tool_registry = tool_registry
        app.state.mcp_manager = mcp_manager
        app.state.intent_router = intent_router
        app.state.workflow_engine = workflow_engine
        app.state.demo_mcp_server = demo_mcp

        mcp_ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        mcp_stop = asyncio.Event()

        async def _run_demo_mcp() -> None:
            try:
                async with demo_mcp.session_manager.run():
                    if not mcp_ready.done():
                        mcp_ready.set_result(None)
                    await mcp_stop.wait()
            except Exception as exc:
                if not mcp_ready.done():
                    mcp_ready.set_exception(exc)

        mcp_task = asyncio.create_task(_run_demo_mcp(), name="demo-mcp-session-mgr")
        await mcp_ready
        try:
            yield
        finally:
            mcp_stop.set()
            with suppress(BaseException):
                await asyncio.wait_for(mcp_task, timeout=5.0)
            if not mcp_task.done():
                mcp_task.cancel()
                with suppress(BaseException):
                    await mcp_task
            await mcp_manager.close_all()
            await tracer.shutdown()
            await db.close()

    app = FastAPI(
        title="agent-hub",
        version=resolved_settings.app_version,
        description="Personal glass-box Agent Orchestration Workbench backend",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    # Mount identical routes at both /api/v1 and /api compatibility prefix
    app.include_router(api_router, prefix="/api/v1")
    app.include_router(api_router, prefix="/api", include_in_schema=False)

    # Mount built-in Demo MCP Streamable HTTP server at /mcp without 307 trailing-slash redirect
    app.router.routes.append(
        Route("/mcp", endpoint=mcp_http_app.routes[0].app, methods=["GET", "POST", "DELETE"])
    )
    app.mount("/mcp", mcp_http_app)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    _settings = get_settings()
    uvicorn.run(app, host=_settings.host, port=_settings.port)
