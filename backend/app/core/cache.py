"""Redis with an in-process fallback, used for query embeddings and rate limits."""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from functools import lru_cache

import numpy as np
import redis

from .config import get_settings
from .errors import TooManyRequests
from .logging import get_logger

log = get_logger(__name__)


@lru_cache
def get_redis() -> redis.Redis | None:
    url = get_settings().redis_url
    return redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2) if url else None


class _Local:
    """Small LRU used when Redis is absent or unreachable."""

    def __init__(self, size: int = 2048):
        self.size = size
        self.data: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: str):
        with self.lock:
            item = self.data.get(key)
            if item is None or item[0] < time.time():
                self.data.pop(key, None)
                return None
            self.data.move_to_end(key)
            return item[1]

    def set(self, key: str, value, ttl: float) -> None:
        with self.lock:
            self.data[key] = (time.time() + ttl, value)
            self.data.move_to_end(key)
            while len(self.data) > self.size:
                self.data.popitem(last=False)

    def incr(self, key: str, ttl: float) -> int:
        with self.lock:
            expiry, count = self.data.get(key, (0.0, 0))
            if expiry < time.time():
                expiry, count = time.time() + ttl, 0
            self.data[key] = (expiry, count + 1)
            return count + 1


_local = _Local()


def cached_query_embedding(text: str, model: str, compute) -> np.ndarray:
    """Embed a query, reusing the vector for repeated questions."""
    key = "emb:" + hashlib.sha256(f"{model}\0{text}".encode()).hexdigest()
    client = get_redis()
    if client is not None:
        try:
            if raw := client.get(key):
                return np.frombuffer(raw, dtype=np.float32)
        except redis.RedisError as exc:
            log.warning("cache_unavailable", error=str(exc))
            client = None
    elif (hit := _local.get(key)) is not None:
        return hit
    vector = compute(text)
    if client is not None:
        try:
            client.set(key, vector.astype(np.float32).tobytes(), ex=86400)
        except redis.RedisError as exc:
            log.warning("cache_unavailable", error=str(exc))
    else:
        _local.set(key, vector, 86400)
    return vector


def rate_limit(bucket: str, limit: int, window_seconds: int = 60) -> None:
    """Fixed-window limit. Falls back to per-process counting if Redis is down."""
    key = f"rl:{bucket}:{int(time.time() // window_seconds)}"
    client = get_redis()
    count = None
    if client is not None:
        try:
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds)
            count = pipe.execute()[0]
        except redis.RedisError as exc:
            log.warning("rate_limit_store_unavailable", error=str(exc))
    if count is None:
        count = _local.incr(key, window_seconds)
    if count > limit:
        raise TooManyRequests("Too many attempts. Wait a minute and try again.")
