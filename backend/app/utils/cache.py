# backend/app/utils/cache.py
from threading import RLock
from typing import Any, Optional
import time
from cachetools import LRUCache


class SimpleCache:
    """Bounded thread-safe in-memory cache with per-key TTL (prevents unbounded RAM growth)."""

    def __init__(self, maxsize: int = 512):
        self._lock = RLock()
        self._store: LRUCache = LRUCache(maxsize=maxsize)

    def set(self, key: str, value: Any, ttl_seconds: int = 300):
        with self._lock:
            self._store[key] = (value, time.monotonic() + ttl_seconds)

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            value, expires_at = entry
            if time.monotonic() > expires_at:
                self._store.pop(key, None)
                return None
            return value

    def delete(self, key: str):
        with self._lock:
            self._store.pop(key, None)

    def delete_prefix(self, prefix: str):
        with self._lock:
            keys = [k for k in self._store.keys() if str(k).startswith(prefix)]
            for k in keys:
                self._store.pop(k, None)

    def clear(self):
        with self._lock:
            self._store.clear()

    def get_stats(self):
        with self._lock:
            now = time.monotonic()
            live_keys = [k for k, (_, exp) in self._store.items() if exp > now]
            return {
                "total_keys": len(live_keys),
                "maxsize": self._store.maxsize,
                "keys": live_keys,
            }


cache = SimpleCache(maxsize=512)
