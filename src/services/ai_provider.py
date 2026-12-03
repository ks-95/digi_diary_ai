"""Gemini-first, OpenAI-fallback provider adapter for document JSON extraction."""
import asyncio
import base64
import logging
import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Awaitable, Callable, TypeVar

from fastapi.concurrency import run_in_threadpool

from utils.settings import settings

logger = logging.getLogger(__name__)
_openai_client = None
_MAX_OPENAI_RETRIES = 1
_MAX_INLINE_RETRY_DELAY_SECONDS = 2.0
_Result = TypeVar("_Result")


def _openai_key() -> str:
    return (settings.OPENAI_API_KEY or "").strip()


def _is_transient_provider_error(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    response = getattr(exc, "response", None)
    status = status or getattr(response, "status_code", None) or getattr(exc, "code", None)
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = None
    if status in {408, 429, 500, 502, 503, 504}:
        return True
    message = str(exc).lower()
    return any(token in message for token in (
        "resource_exhausted", "resource exhausted", "quota", "rate limit",
        "temporarily unavailable", "service unavailable", "deadline exceeded",
        "timed out", "timeout", "overloaded", "high demand", "at capacity", "try again later",
    ))


def _retry_after_seconds(exc: Exception) -> float | None:
    """Read a provider Retry-After hint, including HTTP-date form."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    raw = headers.get("retry-after") if headers else None
    if raw is None:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(str(raw))
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            # A server supplied a delay we cannot safely interpret. Defer to
            # the caller instead of retrying earlier than the server requested.
            return float("inf")


def _should_retry_openai(exc: Exception) -> bool:
    if not _is_transient_provider_error(exc):
        return False
    message = str(exc).lower()
    code = str(getattr(exc, "code", "") or "").lower()
    if any(token in f"{code} {message}" for token in (
        "insufficient_quota", "billing_hard_limit", "credit_balance_exhausted",
        "billing", "payment required", "invalid_api_key",
    )):
        return False
    retry_after = _retry_after_seconds(exc)
    # A short server hint is honored. Long waits belong in a queued job or a
    # user-visible retry, not an open HTTP request.
    return retry_after is None or retry_after <= _MAX_INLINE_RETRY_DELAY_SECONDS


def _retry_delay(exc: Exception, attempt: int) -> float:
    retry_after = _retry_after_seconds(exc)
    if retry_after is not None:
        return retry_after + random.uniform(0.05, 0.2)
    return min(1.5, 0.4 * (2 ** attempt)) + random.uniform(0.05, 0.25)


async def _openai_request_with_retry(request: Callable[[], Awaitable[_Result]]) -> _Result:
    for attempt in range(_MAX_OPENAI_RETRIES + 1):
        try:
            return await request()
        except Exception as exc:
            if attempt >= _MAX_OPENAI_RETRIES or not _should_retry_openai(exc):
                raise
            delay = _retry_delay(exc, attempt)
            logger.warning("OpenAI request temporarily failed; retrying once after %.2fs.", delay)
            await asyncio.sleep(delay)


def _openai_sync_request_with_retry(request: Callable[[], _Result]) -> _Result:
    import time

    for attempt in range(_MAX_OPENAI_RETRIES + 1):
        try:
            return request()
        except Exception as exc:
            if attempt >= _MAX_OPENAI_RETRIES or not _should_retry_openai(exc):
                raise
            delay = _retry_delay(exc, attempt)
            logger.warning("OpenAI report request temporarily failed; retrying once after %.2fs.", delay)
            time.sleep(delay)


async def _get_openai_client():
    global _openai_client
    if _openai_client is None:
        if not _openai_key():
            raise RuntimeError("OpenAI fallback is not configured. Set OPENAI_API_KEY.")
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise RuntimeError("Install the 'openai' package to enable the fallback provider.") from exc
        _openai_client = AsyncOpenAI(api_key=_openai_key(), timeout=75.0, max_retries=0)
    return _openai_client


async def _openai_json(prompt: str, files: list[tuple[str, bytes, str]]) -> str:
    client = await _get_openai_client()
    content = [{"type": "input_text", "text": prompt}]
    for filename, data, mime_type in files:
        encoded = base64.b64encode(data).decode("ascii")
        data_url = f"data:{mime_type};base64,{encoded}"
        if mime_type.startswith("image/"):
            content.append({"type": "input_image", "image_url": data_url, "detail": "high"})
        else:
            content.append({"type": "input_file", "filename": filename, "file_data": data_url})
    response = await _openai_request_with_retry(lambda: client.responses.create(
            model=settings.OPENAI_MODEL,
            input=[{"role": "user", "content": content}],
            text={"format": {"type": "json_object"}},
            store=False,
        ))
    result = response.output_text
    if not result or not result.strip():
        raise RuntimeError("OpenAI returned an empty document extraction.")
    return result


async def generate_document_json(
    prompt: str,
    files: list[tuple[str, bytes, str]],
    gemini_call: Callable[[], str],
    *,
    force_openai: bool = False,
) -> tuple[str, str]:
    """Run preferred provider; in auto mode fail over only for transient Gemini failures."""
    if (settings.DEPLOYMENT_MODE or "").strip().upper() == "STATION_OFFLINE":
        raise RuntimeError(
            "Cloud AI providers (Gemini/OpenAI) are hard-disabled in STATION_OFFLINE mode for confidentiality."
        )
    mode = (settings.AI_PROVIDER or "auto").strip().lower()
    if force_openai or mode == "openai":
        return await _openai_json(prompt, files), "openai"

    has_gemini = bool((settings.GEMINI_API_KEY or "").strip())
    if not has_gemini:
        if mode == "auto" and _openai_key():
            logger.warning("Gemini is not configured; using configured OpenAI provider.")
            return await _openai_json(prompt, files), "openai"
        raise RuntimeError("No AI provider is configured. Set GEMINI_API_KEY or OPENAI_API_KEY.")

    try:
        return await run_in_threadpool(gemini_call), "gemini"
    except Exception as exc:
        if mode == "auto" and _openai_key() and _is_transient_provider_error(exc):
            logger.warning("Gemini extraction temporarily failed; retrying through OpenAI: %s", str(exc)[:240])
            return await _openai_json(prompt, files), "openai"
        raise


def generate_text_sync_with_fallback(gemini_call: Callable[[], str], prompt: str) -> tuple[str, str]:
    """Synchronous counterpart used by existing thread-pooled report generation."""
    if (settings.DEPLOYMENT_MODE or "").strip().upper() == "STATION_OFFLINE":
        raise RuntimeError(
            "Cloud AI providers (Gemini/OpenAI) are hard-disabled in STATION_OFFLINE mode for confidentiality."
        )
    mode = (settings.AI_PROVIDER or "auto").strip().lower()
    if mode == "openai":
        return _openai_sync_json(prompt), "openai"
    if not (settings.GEMINI_API_KEY or "").strip():
        if mode == "auto" and _openai_key():
            return _openai_sync_json(prompt), "openai"
        raise RuntimeError("No AI provider is configured. Set GEMINI_API_KEY or OPENAI_API_KEY.")
    try:
        return gemini_call(), "gemini"
    except Exception as exc:
        if mode == "auto" and _openai_key() and _is_transient_provider_error(exc):
            logger.warning("Gemini report generation temporarily failed; retrying through OpenAI: %s", str(exc)[:240])
            return _openai_sync_json(prompt), "openai"
        raise


def _openai_sync_json(prompt: str) -> str:
    if not _openai_key():
        raise RuntimeError("OpenAI provider is not configured. Set OPENAI_API_KEY.")
    from openai import OpenAI
    client = OpenAI(api_key=_openai_key(), timeout=75.0, max_retries=0)
    response = _openai_sync_request_with_retry(lambda: client.responses.create(
            model=settings.OPENAI_MODEL,
            input=prompt,
            text={"format": {"type": "json_object"}},
            store=False,
        ))
    if not response.output_text:
        raise RuntimeError("OpenAI returned an empty report response.")
    return response.output_text


async def close_ai_provider_clients() -> None:
    global _openai_client
    if _openai_client is not None:
        await _openai_client.close()
        _openai_client = None
