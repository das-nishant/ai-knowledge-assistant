"""Translate upstream failures into safe HTTP and streaming responses."""
import re

from fastapi import HTTPException


class EmptyOutput(Exception):
    pass


def provider_limit(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is not None:
        return status if status in (413, 429) else None
    # Some wrappers discard HTTP metadata. Avoid matching arbitrary request IDs.
    text = str(exc).lower().strip()
    match = re.match(r"^(?:(?:http|error code|status)[: ]+)?(413|429)\b", text)
    if match:
        return int(match[1])
    if re.search(r"\b(rate_limit_exceeded|rate limit|tpm)\b", text):
        return 429
    return None


def provider_error(exc: Exception, output: str = "answer") -> HTTPException:
    if isinstance(exc, EmptyOutput):
        return HTTPException(502, f"The AI returned an empty {output}. Please try again.")
    limit = provider_limit(exc)
    if limit == 429:
        return HTTPException(429, "AI rate limit reached. Please try again later.")
    if limit == 413:
        return HTTPException(502, "The request exceeded the AI provider's size limit.")
    return HTTPException(503, "AI service unavailable. Please try again later.")
