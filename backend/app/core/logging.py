"""Secret masking, text/object redaction, and logging filters."""

from __future__ import annotations

import logging
import re
from typing import Any

_BEARER_RE = re.compile(r"((?:Bearer|Basic)\s+)[A-Za-z0-9._\-~+/=]+", re.IGNORECASE)
_KEY_PREFIX_RE = re.compile(
    r"\b(?:sk-|sk_|ls__|lsv2_|ghp_|gho_|glpat-|xox[baprs]-)[A-Za-z0-9_\-]{3,}"
)
_AUTH_VALUE_RE = re.compile(r"(?:^|\s)(?:Bearer|Basic)\s+\S+", re.IGNORECASE)
_KV_SECRET_RE = re.compile(
    r"(?i)(['\"]?(?:x-)?(?:api[-_]?key|authorization|client_secret|secret(?:_key)?|"
    r"access_token|refresh_token|auth[-_]?token|password)['\"]?\s*[:=]\s*)"
    r"(['\"]?)([^'\"\s,}]+)\2"
)

_SECRET_FIELD_NAMES = frozenset(
    {
        "api_key",
        "apikey",
        "x-api-key",
        "x-auth-token",
        "authorization",
        "secret",
        "secret_key",
        "client_secret",
        "password",
        "access_token",
        "refresh_token",
        "auth_token",
        "token",
    }
)


def mask_secret(value: str | None) -> str:
    """Mask secret values for safe UI/API display."""
    if not value:
        return ""
    length = len(value)
    if length <= 6:
        return "***"
    if length <= 8:
        return f"{value[:2]}***{value[-2:]}"
    return f"{value[:4]}***{value[-4:]}"


def is_masked_or_empty(value: str | None) -> bool:
    """Return True if an incoming secret field is empty or already masked."""
    if value is None:
        return True
    stripped = value.strip()
    return stripped == "" or "***" in stripped


def redact_text(text: str) -> str:
    """Scrub known API key patterns, Bearer tokens, and secret KV pairs from text."""
    if not text:
        return text
    result = _BEARER_RE.sub(r"\1[REDACTED]", text)
    result = _KEY_PREFIX_RE.sub("[REDACTED_KEY]", result)
    result = _KV_SECRET_RE.sub(r"\1\2[REDACTED]\2", result)
    return result


def is_secret_key_name(key: str) -> bool:
    """Return True if a key/header name represents a secret credential."""
    lowered = key.lower().strip()
    if lowered in _SECRET_FIELD_NAMES:
        return True
    return lowered.endswith(
        ("_api_key", "_secret", "_password", "_token", "-api-key", "-key", "-secret", "-token")
    )


def _is_secret_key_name(key: str) -> bool:
    return is_secret_key_name(key)


def is_secret_value(value: str | None) -> bool:
    """Return True if a value carries an auth scheme (Bearer/Basic) or known token prefix."""
    if not value:
        return False
    text = str(value).strip()
    if not text:
        return False
    if _AUTH_VALUE_RE.search(text):
        return True
    return bool(_KEY_PREFIX_RE.search(text))


def scrub_error_text(
    text: str,
    *,
    api_key: str = "",
    extra_headers: dict[str, Any] | None = None,
) -> str:
    """Scrub active api_key, secret extra.headers values, and known token patterns from errors."""
    scrubbed = text or ""
    clean_key = (api_key or "").strip()
    if clean_key:
        scrubbed = scrubbed.replace(api_key, "[REDACTED]")
        if clean_key != api_key:
            scrubbed = scrubbed.replace(clean_key, "[REDACTED]")
    if isinstance(extra_headers, dict):
        for hk, hv in extra_headers.items():
            if hv is None:
                continue
            hv_str = str(hv).strip()
            if not hv_str:
                continue
            if is_secret_key_name(str(hk)) or is_secret_value(hv_str) or len(hv_str) >= 8:
                scrubbed = scrubbed.replace(hv_str, "[REDACTED]")
                parts = hv_str.split(None, 1)
                if len(parts) == 2 and parts[0].lower() in ("bearer", "basic") and parts[1].strip():
                    scrubbed = scrubbed.replace(parts[1].strip(), "[REDACTED]")
    return redact_text(scrubbed)


def redact_obj(obj: Any) -> Any:
    """Recursively sanitize dicts, lists, and strings to prevent secret leakage."""
    if isinstance(obj, dict):
        sanitized: dict[Any, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            if _is_secret_key_name(key_str) and isinstance(v, str) and v != "":
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = redact_obj(v)
        return sanitized
    if isinstance(obj, list):
        return [redact_obj(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(redact_obj(item) for item in obj)
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs secrets from log messages, args, and tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = redact_obj(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(redact_obj(arg) for arg in record.args)
            else:
                record.args = redact_obj(record.args)
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure application logging with secret redaction on root and uvicorn loggers."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    redacting_filter = SecretRedactingFilter()

    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "app"):
        logger = logging.getLogger(logger_name)
        logger.setLevel(numeric_level)
        if not any(isinstance(f, SecretRedactingFilter) for f in logger.filters):
            logger.addFilter(redacting_filter)
        for handler in logger.handlers:
            if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
                handler.addFilter(redacting_filter)
