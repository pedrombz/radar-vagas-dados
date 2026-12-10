"""Security helpers: constant-time auth, SSRF validation, log redaction, and rate limiting."""

from __future__ import annotations

import hmac
import ipaddress
import re
import threading
import time
from collections import defaultdict, deque
from collections.abc import MutableMapping
from typing import Any
from urllib.parse import urlparse

import structlog

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Google API Key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("Google Cloud Key", re.compile(r"\bAQ\.[0-9A-Za-z_-]{30,}\b")),
    ("Telegram Bot Token", re.compile(r"(?<!\d)\d{8,12}:[A-Za-z0-9_-]{30,}\b")),
    ("GitHub Token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{24,}\b")),
]

_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "169.254.169.254", "metadata.google.internal"}


def redact_secrets(text: str) -> str:
    redacted = text
    for label, pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(f"[REDACTED:{label}]", redacted)
    return redacted


def _redact_processor(
    _logger: Any,
    _method: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    for key, val in list(event_dict.items()):
        if isinstance(val, str):
            event_dict[key] = redact_secrets(val)
    return event_dict


def configure_secure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            _redact_processor,
            structlog.dev.ConsoleRenderer(),
        ]
    )


def constant_time_equals(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def validate_safe_url(url: str) -> tuple[bool, str]:
    raw = (url or "").strip()
    if not raw:
        return False, "Empty URL"
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return False, f"Blocked scheme: {parsed.scheme}"
    if parsed.username or parsed.password:
        return False, "Credentials in URL"
    host = (parsed.hostname or "").lower().strip(".")
    if not host or host in _BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        return False, f"Blocked host: {host}"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False, f"Blocked non-public IP: {host}"
    except ValueError:
        if "." not in host:
            return False, f"Blocked internal host: {host}"
    return True, ""


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter for Telegram commands and manual scans."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True
