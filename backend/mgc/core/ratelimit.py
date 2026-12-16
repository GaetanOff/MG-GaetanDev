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
        self._next_sweep = 0.0

    def check(self, key: str) -> None:
        """Compte une tentative. Lève TooManyRequests si la limite est dépassée."""
        now = self._clock()
        if now >= self._next_sweep:
            self._sweep(now)
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            raise TooManyRequests(int(hits[0] + self._window - now) + 1)
        hits.append(now)

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)

    def _sweep(self, now: float) -> None:
        """Libère les clés oubliées, une fois par fenêtre."""
        horizon = now - self._window
        self._hits = {key: hits for key, hits in self._hits.items() if hits and hits[-1] > horizon}
        self._next_sweep = now + self._window
