import logging
import os
from pathlib import Path
from tempfile import TemporaryFile
from app.core.config import UPLOAD_DIR, CHROMA_PERSIST_DIR
from contextlib import asynccontextmanager
import anyio
from fastapi import FastAPI, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.core.migrations import migrate
from sqlalchemy.orm import Session

from app.api.diagnostics import router as diagnostics_router
from app.api.document import retry_retired_vectors
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.document import router as document_router, retry_pending_deletions, resume_indexing, retry_upload_cleanup
from app.api.search import router as search_router

from app.core.config import ALLOWED_ORIGINS, ENVIRONMENT, GROQ_API_KEY
from app.core.cors import browser_origins
from app.rag import embeddings
from app.core.events import RequestLog, configure_server_logging
from app.services.auth_limits import prune_expired
from app.core.database import engine, get_db


def railway_storage_status():
    mount = os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
    if not mount:
        return "missing" if os.getenv("RAILWAY_SERVICE_ID") else "unknown"
    try:
        root = Path(mount).resolve()
        if not os.path.ismount(root):
            # Linux bind mounts on the same filesystem can fail is_mount().
            mounts = Path("/proc/self/mountinfo")
            if not mounts.exists() or not any(line.split()[4] == str(root) for line in mounts.read_text().splitlines()):
                return "unmounted"
        for directory in (UPLOAD_DIR, CHROMA_PERSIST_DIR):
            path = Path(directory).resolve()
            if not path.is_relative_to(root):
                return "outside_volume"
            path.mkdir(parents=True, exist_ok=True)
            with TemporaryFile(dir=path) as probe:
                probe.write(b"test")
                probe.flush()
    except OSError:
        return "unwritable"
    return "configured"


def _init_database():
    """Create missing tables and auto-sync schema columns on app startup."""
    try:
        migrate(engine)
    except Exception as exc:
        # Lifespan failures are also rendered as text by the ASGI server.
        raise RuntimeError(f"Database initialization failed ({type(exc).__name__})") from None


async def _maintenance_loop(scan):
    cursor = 0
    while True:
        try:
            cursor = await anyio.to_thread.run_sync(scan, cursor)
        except Exception as exc:
            logging.getLogger(__name__).warning("%s failed (%s)", scan.__name__, type(exc).__name__)
        await anyio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await anyio.to_thread.run_sync(_init_database)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(_maintenance_loop, retry_upload_cleanup)
        tasks.start_soon(_maintenance_loop, prune_expired)
        tasks.start_soon(_maintenance_loop, retry_pending_deletions)
        # In-memory SQLite cannot survive restarts and may be thread-local.
        if engine.dialect.name == "postgresql" or (
            engine.dialect.name == "sqlite" and engine.url.database not in (None, "", ":memory:")
            and engine.url.query.get("mode") != "memory"
        ):
            tasks.start_soon(_maintenance_loop, resume_indexing)
        tasks.start_soon(_maintenance_loop, retry_retired_vectors)
        try:
            yield
        finally:
            tasks.cancel_scope.cancel()


configure_server_logging()
app = FastAPI(
    title="AI Knowledge Assistant",
    description="Production RAG AI Knowledge Assistant API powered by FastAPI, ChromaDB, and Groq LLM",
    version="1.0.0",
    lifespan=lifespan,
)

allowed_origins = browser_origins(ENVIRONMENT, ALLOWED_ORIGINS)
allow_wildcard = "*" in allowed_origins
cors_kwargs: dict = {
    "allow_origins": allowed_origins,
    "allow_credentials": not allow_wildcard,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
    "expose_headers": ["X-Request-ID", "X-Total-Count", "Retry-After"],
}
if not allow_wildcard and ENVIRONMENT != "production":
    cors_kwargs["allow_origin_regex"] = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"

app.add_middleware(CORSMiddleware, **cors_kwargs)
app.add_middleware(RequestLog)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Omit input and context, which can contain passwords and other private fields.
    details = [{key: error[key] for key in ("loc", "type", "msg")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": details})


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, exc: SQLAlchemyError):
    logging.getLogger(__name__).error("Database operation failed (%s)", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "Database unavailable. Please retry."})


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    response = JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers={"X-Request-ID": request.state.request_id},
    )
    # The outer server error handler runs after the normal CORS layer unwinds.
    return CORSMiddleware(response, **cors_kwargs)


# Register Routers
app.include_router(auth_router)
app.include_router(diagnostics_router)
app.include_router(chat_router)
app.include_router(document_router)
app.include_router(search_router)


@app.get("/")
def home():
    return {
        "message": "AI Knowledge Assistant API is running",
        "status": "online",
        "version": "1.0.0",
    }


@app.get("/live")
def live():
    return {"status": "alive"}


@app.get("/health")
def health(response: Response, db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        db_status = "connected"
        overall = "healthy"
    except Exception:
        db_status = "disconnected"
        overall = "degraded"
        response.status_code = 503

    # Recheck on each probe so a lost or restored mount is seen without restart.
    storage = railway_storage_status()
    if storage not in {"unknown", "configured"}:
        overall = "degraded"
        response.status_code = 503

    return {
        "status": overall,
        "database": db_status,
        # Passive diagnostics only. A configured key does not prove provider access.
        "rag_engine": "unverified" if GROQ_API_KEY else "unconfigured",
        "embedding_model": embeddings.model_status(),
        "llm": "configured" if GROQ_API_KEY else "unconfigured",
        "railway_storage": storage,
        "vector_database": "unchecked",
    }
