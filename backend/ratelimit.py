"""One sliding-window limiter shared by feedback, builds, welcomes and
suggestions, plus the client IP of the current request.

State lives in memory: single uvicorn worker, counters reset on restart."""

import ipaddress
import threading
import time
from contextvars import ContextVar

from fastapi import HTTPException

client_ip: ContextVar[str] = ContextVar("client_ip", default="")

_hits: dict[tuple[str, str], list[float]] = {}
_lock = threading.Lock()


def _take(bucket: str, key: str, limit: int, window_s: int) -> bool:
    now = time.time()
    with _lock:
        recent = [t for t in _hits.get((bucket, key), []) if now - t < window_s]
        if len(recent) >= limit:
            _hits[(bucket, key)] = recent
            return False
        recent.append(now)
        _hits[(bucket, key)] = recent
        return True


def allow(bucket: str, key: str, limit: int, window_s: int) -> bool:
    """Counts one hit; False when over the limit. An empty key never limits."""
    return not key or _take(bucket, key, limit, window_s)


def give_back(bucket: str, key: str) -> None:
    """Undoes the latest hit of `key`, for a request that failed after it was counted."""
    with _lock:
        hits = _hits.get((bucket, key))
        if hits:
            hits.pop()


def check(bucket: str, key: str, limit: int, window_s: int, detail=None) -> None:
    """Counts one hit; raises 429 when over the limit."""
    if not allow(bucket, key, limit, window_s):
        raise HTTPException(429, detail if detail is not None else {"code": "ip_limit"})


def resolve_ip(scope) -> str:
    """The caller's IP. CF-Connecting-IP is trusted only when the peer is the
    local cloudflared (127.0.0.1). X-Forwarded-For is never read."""
    client = scope.get("client")
    peer = client[0] if client else ""
    if peer == "127.0.0.1":
        for k, v in scope.get("headers", []):
            if k == b"cf-connecting-ip":
                try:
                    return _key(v.decode("latin-1").strip())
                except ValueError:
                    break
        return ""  # loopback without a client IP: skip limiting, never share one bucket
    try:
        return _key(peer)
    except ValueError:
        return peer


def _key(raw: str) -> str:
    """Limiter key: IPv4-mapped IPv6 as IPv4, other IPv6 by its /64 network."""
    ip = ipaddress.ip_address(raw)
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    return str(ip)
