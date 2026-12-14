import logging
from contextlib import asynccontextmanager
import anyio
from fastapi import FastAPI, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.document import router as document_router, retry_pending_deletions, resume_indexing

from app.core.config import ALLOWED_ORIGINS, ENVIRONMENT, GROQ_API_KEY
from app.rag import embeddings
from app.core.events import RequestLog
from app.core.database import Base, engine, get_db
import app.models  # noqa: F401 — ensure all ORM models are registered on Base


def _init_database():
    """Create missing tables and auto-sync schema columns on app startup."""
    try:
        Base.metadata.create_all(bind=engine)
        if engine.dialect.name == "sqlite":
            if "session_version" not in {c["name"] for c in inspect(engine).get_columns("users")}:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"))
            if "vector_collection_id" not in {c["name"] for c in inspect(engine).get_columns("documents")}:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE documents ADD COLUMN vector_collection_id VARCHAR"))
        if engine.dialect.name == "postgresql":
            with engine.connect() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0"))
                conn.execute(text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS vector_collection_id VARCHAR"))
                conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;'))
                conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_size INTEGER DEFAULT 0;'))
                conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS page_count INTEGER DEFAULT 0;'))
                conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT \'indexed\';'))
                conn.execute(text('ALTER TABLE conversations ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;'))
                conn.execute(text('ALTER TABLE conversations ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();'))
                conn.execute(text('ALTER TABLE messages ADD COLUMN IF NOT EXISTS sources JSON;'))
                conn.commit()
    except Exception:
        logging.getLogger(__name__).exception("Database initialization failed")
        raise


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
    _init_database()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(_maintenance_loop, retry_pending_deletions)
        if engine.dialect.name == "postgresql":
            tasks.start_soon(_maintenance_loop, resume_indexing)
        try:
            yield
        finally:
            tasks.cancel_scope.cancel()


app = FastAPI(
    title="AI Knowledge Assistant",
    description="Production RAG AI Knowledge Assistant API powered by FastAPI, ChromaDB, and Groq LLM",
    version="1.0.0",
    lifespan=lifespan,
)

allow_wildcard = "*" in ALLOWED_ORIGINS
cors_kwargs: dict = {
    "allow_origins": ALLOWED_ORIGINS,
    "allow_credentials": not allow_wildcard,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
    "expose_headers": ["X-Request-ID"],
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
app.include_router(chat_router)
app.include_router(document_router)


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

    return {
        "status": overall,
        "database": db_status,
        # Passive diagnostics only. A configured key does not prove provider access.
        "rag_engine": "unverified" if GROQ_API_KEY else "unconfigured",
        "embedding_model": "loaded" if embeddings.model_loaded() else "not_loaded",
        "llm": "configured" if GROQ_API_KEY else "unconfigured",
        "vector_database": "unchecked",
    }
