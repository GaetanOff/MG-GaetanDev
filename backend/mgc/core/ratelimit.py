"""Limitation de débit en mémoire. Suffisant ici : l'API tourne dans un seul processus."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

from mgc.core.errors import TooManyRequests


class SlidingWindowLimiter:
    def __init__(
        self, limit: int, window_seconds: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> None:
        """Compte une tentative. Lève TooManyRequests si la limite est dépassée."""
        now = self._clock()
        self._evict(now)
        hits = self._hits.setdefault(key, deque())
        if len(hits) >= self._limit:
            raise TooManyRequests(int(hits[0] + self._window - now) + 1)
        hits.append(now)

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)

    def _evict(self, now: float) -> None:
        horizon = now - self._window
        for key in list(self._hits):
            hits = self._hits[key]
            while hits and hits[0] <= horizon:
                hits.popleft()
            if not hits:
                del self._hits[key]
