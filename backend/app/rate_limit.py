from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from fastapi import HTTPException, Request

_events: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def public_chat_limit(request: Request) -> None:
    # Lightweight single-process guard. Use a shared Redis/edge limiter for multi-worker deployments.
    ip = request.client.host if request.client else "unknown"
    key = f"public-chat:{ip}"
    now = monotonic()
    with _lock:
        events = _events[key]
        while events and now - events[0] > 60:
            events.popleft()
        if len(events) >= 20:
            raise HTTPException(429, "This shared assistant has received several questions. Please try again in a minute.")
        events.append(now)


def signup_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    key = f"signup:{ip}"
    now = monotonic()
    with _lock:
        events = _events[key]
        while events and now - events[0] > 3600:
            events.popleft()
        if len(events) >= 5:
            raise HTTPException(429, "Too many sign-up attempts from this connection. Try again later.")
        events.append(now)
