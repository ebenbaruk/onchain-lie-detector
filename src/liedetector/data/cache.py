"""Disk-based caching with TTL support."""

import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Optional

from diskcache import Cache as DiskCache

from liedetector.config import CacheTTL, get_settings

logger = logging.getLogger(__name__)


class Cache:
    """Thread-safe disk cache with TTL support and namespacing."""

    def __init__(self, namespace: str = "default", cache_dir: Optional[Path] = None):
        """Initialize cache with namespace for isolation.

        Args:
            namespace: Cache namespace (e.g., "defillama", "etherscan", "rpc")
            cache_dir: Override default cache directory
        """
        settings = get_settings()
        base_dir = cache_dir or settings.cache_dir
        self._cache_path = base_dir / namespace
        self._cache_path.mkdir(parents=True, exist_ok=True)

        # Size limit per namespace (divide total by expected namespaces)
        size_limit = int(settings.cache_size_limit_gb * 1e9 / 5)  # ~5 namespaces

        self._cache = DiskCache(
            str(self._cache_path),
            size_limit=size_limit,
            eviction_policy="least-recently-used",
        )
        self._namespace = namespace
        logger.debug(f"Initialized cache namespace '{namespace}' at {self._cache_path}")

    def _make_key(self, key: str) -> str:
        """Create a cache key with namespace prefix and hash for long keys."""
        full_key = f"{self._namespace}:{key}"
        if len(full_key) > 200:
            # Hash long keys to avoid filesystem issues
            key_hash = hashlib.sha256(full_key.encode()).hexdigest()[:32]
            return f"{self._namespace}:{key_hash}"
        return full_key

    def get(self, key: str, default: Any = None) -> Any:
        """Get value from cache.

        Args:
            key: Cache key
            default: Default value if not found

        Returns:
            Cached value or default
        """
        cache_key = self._make_key(key)
        value = self._cache.get(cache_key, default)
        if value is not default:
            logger.debug(f"Cache HIT: {key[:50]}...")
        else:
            logger.debug(f"Cache MISS: {key[:50]}...")
        return value

    def set(
        self,
        key: str,
        value: Any,
        ttl: Optional[int] = CacheTTL.HOUR,
    ) -> bool:
        """Set value in cache with TTL.

        Args:
            key: Cache key
            value: Value to cache (must be JSON-serializable)
            ttl: Time-to-live in seconds (None = forever)

        Returns:
            True if successful
        """
        cache_key = self._make_key(key)
        try:
            self._cache.set(cache_key, value, expire=ttl)
            logger.debug(f"Cache SET: {key[:50]}... (TTL: {ttl}s)")
            return True
        except Exception as e:
            logger.warning(f"Cache SET failed for {key}: {e}")
            return False

    def delete(self, key: str) -> bool:
        """Delete value from cache.

        Args:
            key: Cache key

        Returns:
            True if key existed and was deleted
        """
        cache_key = self._make_key(key)
        return self._cache.delete(cache_key)

    def clear(self) -> int:
        """Clear all entries in this namespace.

        Returns:
            Number of entries cleared
        """
        count = len(self._cache)
        self._cache.clear()
        logger.info(f"Cleared {count} entries from cache namespace '{self._namespace}'")
        return count

    def stats(self) -> dict[str, Any]:
        """Get cache statistics.

        Returns:
            Dict with cache stats
        """
        return {
            "namespace": self._namespace,
            "path": str(self._cache_path),
            "size_bytes": self._cache.volume(),
            "size_mb": round(self._cache.volume() / 1e6, 2),
            "entries": len(self._cache),
        }

    def get_or_set(
        self,
        key: str,
        factory: callable,
        ttl: Optional[int] = CacheTTL.HOUR,
    ) -> Any:
        """Get from cache or compute and store.

        Args:
            key: Cache key
            factory: Callable to compute value if not cached
            ttl: Time-to-live in seconds

        Returns:
            Cached or computed value
        """
        value = self.get(key)
        if value is not None:
            return value

        value = factory()
        if value is not None:
            self.set(key, value, ttl)
        return value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._cache.close()

    def close(self):
        """Close the cache connection."""
        self._cache.close()


class CacheManager:
    """Manages multiple cache namespaces."""

    _instances: dict[str, Cache] = {}

    @classmethod
    def get_cache(cls, namespace: str) -> Cache:
        """Get or create a cache instance for a namespace."""
        if namespace not in cls._instances:
            cls._instances[namespace] = Cache(namespace)
        return cls._instances[namespace]

    @classmethod
    def clear_all(cls) -> dict[str, int]:
        """Clear all cache namespaces.

        Returns:
            Dict mapping namespace to count of cleared entries
        """
        results = {}
        for namespace, cache in cls._instances.items():
            results[namespace] = cache.clear()
        return results

    @classmethod
    def stats_all(cls) -> dict[str, dict[str, Any]]:
        """Get stats for all cache namespaces."""
        return {ns: cache.stats() for ns, cache in cls._instances.items()}

    @classmethod
    def close_all(cls):
        """Close all cache connections."""
        for cache in cls._instances.values():
            cache.close()
        cls._instances.clear()
