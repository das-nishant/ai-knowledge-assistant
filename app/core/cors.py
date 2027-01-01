"""Validate browser origins before installing the API middleware."""
from ipaddress import ip_address
import re
from urllib.parse import urlsplit


def _https_origin(value: str) -> str:
    if not value.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in value):
        raise ValueError
    parsed = urlsplit(value)
    host = parsed.hostname
    port = parsed.port
    if (parsed.scheme != "https" or not host or parsed.path not in ("", "/")
            or any(c in value for c in "*@?#%\\") or port == 0):
        raise ValueError
    try:
        address = ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (len(host) > 253 or len(labels) < 2 or labels[-1] == "localhost"
                or re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", labels[-1])
                or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                           for label in labels)):
            raise ValueError
    else:
        if address.is_loopback or address.is_unspecified:
            raise ValueError
        host = f"[{address}]" if address.version == 6 else str(address)
    authority = host if port is None else f"{host}:{port}"
    if parsed.netloc.lower() != authority:
        raise ValueError
    return "https://" + (host if port == 443 else authority)


def browser_origins(environment: str, origins: list[str]) -> list[str]:
    if environment != "production":
        return origins
    try:
        if not origins:
            raise ValueError
        return list(dict.fromkeys(_https_origin(value) for value in origins))
    except ValueError:
        raise RuntimeError(
            "Production ALLOWED_ORIGINS must list explicit HTTPS origins "
            "such as https://app.example.com, without credentials, wildcards or paths."
        ) from None


def email_frontend_url(environment: str, origins: list[str], configured: str | None) -> str:
    """Build account links using the same origin policy as the browser app."""
    value = (configured or "").strip()
    allowed = browser_origins(environment, origins)
    if not value:
        return next((url for url in allowed if url != "*"), "http://localhost:5173").rstrip("/")
    if environment != "production":
        return value.rstrip("/")
    try:
        origin = _https_origin(value)
    except ValueError:
        origin = None
    if origin is None or origin not in allowed:
        raise RuntimeError("Production FRONTEND_URL must be an HTTPS origin in ALLOWED_ORIGINS.")
    return origin
