"""Shared, thread-safe upstream usage budgets (G6).

Per-client throttles (DRF) stop one visitor from hammering the API; these budgets cap what
the whole server process may spend at the providers, whoever is asking. Every physical
upstream attempt (retries included) must reserve units first, so a request that would
exceed a budget is refused *before* any provider call.

Units: TomTom = HTTP requests; Open-Meteo = forecast locations (a conservative internal
estimate of provider "calls", not a verified billing count).

Limits are in-memory and per process: they reset on restart and are not shared between
workers. Deploy with one worker (see docs/deployment.md); a multi-instance service would
need distributed enforcement.
"""

import threading
import time
from collections.abc import Callable
from contextlib import contextmanager

from django.conf import settings

MINUTE, HOUR, DAY = 60, 3_600, 86_400


class UsageBudget:
    """Fixed-window counters (minute/hour/UTC day). ``try_reserve`` is all-or-nothing."""

    def __init__(self, name: str, limits: dict[int, int], clock: Callable[[], float] = time.time):
        self.name = name
        self._limits = {w: n for w, n in limits.items() if n > 0}
        self._clock = clock
        self._lock = threading.Lock()
        self._used: dict[int, tuple[int, int]] = {}  # window -> (window index, used)

    def try_reserve(self, units: int = 1) -> bool:
        if units <= 0:
            return True
        now = self._clock()
        with self._lock:
            current = {}
            for window, limit in self._limits.items():
                index = int(now // window)
                start, used = self._used.get(window, (index, 0))
                used = used if start == index else 0
                if used + units > limit:
                    return False
                current[window] = (index, used + units)
            self._used.update(current)
            return True

    def used(self, window: int) -> int:
        index, used = self._used.get(window, (None, 0))
        return used if index == int(self._clock() // window) else 0


class ConcurrencyLimit:
    """Caps simultaneous upstream HTTP requests across all request threads."""

    def __init__(self, limit: int, wait_s: float):
        self._semaphore = threading.BoundedSemaphore(max(1, limit))
        self._wait_s = wait_s

    @contextmanager
    def slot(self):
        if not self._semaphore.acquire(timeout=self._wait_s):
            raise TimeoutError("upstream concurrency limit")
        try:
            yield
        finally:
            self._semaphore.release()


_lock = threading.Lock()
_registry: dict[str, object] = {}


def _get(name: str, factory):
    with _lock:
        if name not in _registry:
            _registry[name] = factory()
        return _registry[name]


def tomtom_budget(operation: str) -> UsageBudget:
    limits = settings.ROUTEGUARD_BUDGETS[f"tomtom_{operation}"]
    return _get(f"tomtom_{operation}", lambda: UsageBudget(f"tomtom_{operation}", limits))


def openmeteo_budget() -> UsageBudget:
    limits = settings.ROUTEGUARD_BUDGETS["openmeteo_locations"]
    return _get("openmeteo", lambda: UsageBudget("openmeteo", limits))


class ProviderCooldown:
    """Provider-wide pause after the provider says it is rate limited (HTTP 429): until
    then no request is sent, so no budget is spent and the provider is not hammered."""

    def __init__(self):
        self._lock = threading.Lock()
        self._until = 0.0

    def block_until(self, timestamp: float) -> None:
        with self._lock:
            self._until = max(self._until, timestamp)

    def blocked(self, now: float) -> bool:
        with self._lock:
            return now < self._until


def openmeteo_cooldown() -> ProviderCooldown:
    return _get("openmeteo_cooldown", ProviderCooldown)


def weatherapi_budget() -> UsageBudget:
    limits = settings.ROUTEGUARD_BUDGETS["weatherapi_requests"]
    return _get("weatherapi", lambda: UsageBudget("weatherapi", limits))


def weatherapi_cooldown() -> ProviderCooldown:
    return _get("weatherapi_cooldown", ProviderCooldown)


def upstream_slots(provider: str) -> ConcurrencyLimit:
    limit = settings.ROUTEGUARD_UPSTREAM_CONCURRENCY
    if provider == "weatherapi":  # one request per location; measured safe at 8 parallel
        limit = settings.ROUTEGUARD_WEATHERAPI_CONCURRENCY
    return _get(f"slots_{provider}", lambda: ConcurrencyLimit(limit, wait_s=15.0))


def reset_all() -> None:
    """Tests only: forget all counters (settings may have changed)."""
    with _lock:
        _registry.clear()
