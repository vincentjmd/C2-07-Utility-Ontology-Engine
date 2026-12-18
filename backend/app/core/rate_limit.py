"""Lightweight sliding-window rate limiter middleware for Cloud Run API protection."""

import math
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Deque, Dict, Optional, Tuple

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from backend.app.config import settings


def extract_client_ip(request: Request) -> str:
    """Resolve client IP honoring Cloud Run / reverse-proxy X-Forwarded-For headers."""
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-instance sliding-window rate limiter (60s window)."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._buckets: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(self, bucket: str, client_key: str, limit: int) -> Tuple[bool, int]:
        """Record request if under limit; returns (allowed, retry_after_seconds)."""
        if limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - self.window_seconds
        key = (bucket, client_key)
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(math.ceil(q[0] + self.window_seconds - now)))
                return False, retry_after
            q.append(now)
            return True, 0


rate_limiter = SlidingWindowRateLimiter(window_seconds=60)


def _classify_route(path: str) -> Optional[Tuple[str, int]]:
    """Map request path to (bucket_name, max_requests_per_minute), or None if exempt."""
    if not path.startswith("/api/"):
        return None
    if path == "/api/v1/auth/session-mode":
        return None
    if path.startswith("/api/v1/auth/"):
        return ("auth", settings.RATE_LIMIT_AUTH_PER_MINUTE)
    if path == "/api/v1/gateway/query":
        return ("gateway", settings.RATE_LIMIT_GATEWAY_PER_MINUTE)
    return ("api", settings.RATE_LIMIT_API_PER_MINUTE)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Enforce per-route sliding-window limits when settings.RATE_LIMIT_ENABLED is True."""

    async def dispatch(self, request: Request, call_next):
        if not settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        route_info = _classify_route(request.url.path)
        if not route_info:
            return await call_next(request)

        bucket, limit = route_info
        client_ip = extract_client_ip(request)
        allowed, retry_after = rate_limiter.check(bucket, client_ip, limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": (
                        f"Rate limit exceeded for {bucket} requests. "
                        f"Please wait {retry_after} second(s) before retrying."
                    ),
                    "retry_after_seconds": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

        return await call_next(request)
