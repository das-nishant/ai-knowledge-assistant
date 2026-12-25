import os
import warnings
from dotenv import load_dotenv

load_dotenv()

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()

AI_DIAGNOSTIC_USER_IDS = {
    value.strip() for value in os.getenv("AI_DIAGNOSTIC_USER_IDS", "").split(",") if value.strip()
}

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
DATABASE_URL = os.getenv("DATABASE_URL")

_DEV_FALLBACK_SECRET = "dev-only-insecure-secret-key-change-me"
_raw_secret = os.getenv("SECRET_KEY") or os.getenv("JWT_SECRET_KEY")
if ENVIRONMENT == "production":
    # Validate without silently changing the bytes used to sign existing tokens.
    candidate = (_raw_secret or "").strip()
    if (len(candidate.encode("utf-8")) < 32 or len(set(candidate)) == 1
            or candidate.casefold() in {
                _DEV_FALLBACK_SECRET,
                "replace_with_a_strong_random_secret_key",
                "test-secret-key-for-unit-tests-only",
            }):
        raise RuntimeError(
            "Production requires a private, randomly generated SECRET_KEY of at least 32 bytes."
        )
elif not _raw_secret:
    warnings.warn(
        "SECRET_KEY is not set; using insecure development-only fallback key.",
        RuntimeWarning,
        stacklevel=2,
    )
    _raw_secret = _DEV_FALLBACK_SECRET

SECRET_KEY = _raw_secret
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(60 * 24)))

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174",
)
ALLOWED_ORIGINS = [origin.strip() for origin in _raw_origins.split(",") if origin.strip()]

UPLOAD_DIR = os.getenv("UPLOAD_DIR", "app/data/documents")
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "app/data/chroma_db")
MAX_UPLOAD_SIZE_BYTES = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50")) * 1024 * 1024

USER_STORAGE_LIMIT_BYTES = int(os.getenv("USER_STORAGE_LIMIT_MB", "250")) * 1024 * 1024
USER_DOCUMENT_LIMIT = int(os.getenv("USER_DOCUMENT_LIMIT", "100"))
USER_DAILY_QUERY_LIMIT = int(os.getenv("USER_DAILY_QUERY_LIMIT", "200"))

_default_frontend = next(
    (origin for origin in ALLOWED_ORIGINS if origin != "*"),
    "http://localhost:5173",
)
FRONTEND_URL = os.getenv("FRONTEND_URL", _default_frontend).rstrip("/")
SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SMTP_FROM = os.getenv("SMTP_FROM") or SMTP_USER or "noreply@ai-knowledge-assistant.local"

# Opt in only after configuring a working delivery path.
REQUIRE_VERIFIED_EMAIL = os.getenv("REQUIRE_VERIFIED_EMAIL", "0").strip().lower() in {"1", "true", "yes", "on"}
if REQUIRE_VERIFIED_EMAIL and not SMTP_HOST and not (
    ENVIRONMENT in {"development", "test"} and os.getenv("SHOW_DEV_EMAIL_LINKS") == "1"
):
    raise RuntimeError("REQUIRE_VERIFIED_EMAIL needs SMTP_HOST or isolated local email previews.")
