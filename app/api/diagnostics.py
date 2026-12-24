"""Explicit dependency checks. Never invoke these from liveness or readiness."""
from math import isfinite

from fastapi import APIRouter, Depends, HTTPException, Response
from groq import Groq
from sqlalchemy.orm import Session

from app.api.deps import get_ai_user
from app.core.config import AI_DIAGNOSTIC_USER_IDS, GROQ_API_KEY, GROQ_MODEL
from app.core.database import get_db
from app.models.user import User
from app.rag.embeddings import get_embedding_model
from app.rag.vectorstore import _existing_collection
from app.services.usage_service import reserve_generation

router = APIRouter(tags=["Diagnostics"])


def _embedding():
    try:
        vector = get_embedding_model().embed_query("Synthetic diagnostic")
        if vector and all(isfinite(value) for value in vector) and any(vector):
            return vector
    except Exception:
        pass
    return None


def _vectors(vector, user_id: int) -> str:
    try:
        collection = _existing_collection()
        if not collection.count():
            return "empty"
        if vector is None:
            return "readable"
        collection.query(query_embeddings=[vector], n_results=1,
                         where={"user_id": user_id}, include=[])
        return "ok"
    except Exception:
        return "unavailable"


def _provider() -> str:
    if not GROQ_API_KEY:
        return "unconfigured"
    try:
        with Groq(api_key=GROQ_API_KEY, timeout=10.0, max_retries=0) as client:
            result = client.chat.completions.create(
                model=GROQ_MODEL, max_completion_tokens=128,
                messages=[{"role": "user", "content": "Reply only with OK."}],
            )
        return "ok" if (result.choices[0].message.content or "").strip() else "empty"
    except Exception:
        return "unavailable"


@router.post("/diagnostics/ai")
def diagnose_ai(response: Response, user: User = Depends(get_ai_user),
                db: Session = Depends(get_db)):
    """Run active checks. A configured provider consumes one daily generation attempt."""
    user_id = user.id
    if str(user_id) not in AI_DIAGNOSTIC_USER_IDS:
        raise HTTPException(403, "AI diagnostics are restricted.")
    db.rollback()
    if GROQ_API_KEY:
        reserve_generation(db, user_id)
    provider = _provider()
    vector = _embedding()
    checks = {
        "llm": provider,
        "embedding_model": "ok" if vector is not None else "unavailable",
        "vector_database": _vectors(vector, user_id),
    }
    response.headers["Cache-Control"] = "no-store"
    if any(value != "ok" for value in checks.values()):
        response.status_code = 503
        return {"status": "degraded", **checks}
    return {"status": "healthy", **checks}
