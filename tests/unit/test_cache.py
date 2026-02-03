"""Tests for cache module."""

import pytest

from liedetector.data.cache import Cache


class TestCache:
    """Tests for Cache class."""

    def test_cache_set_and_get(self, temp_cache_dir):
        """Test basic set and get operations."""
        cache = Cache("test", cache_dir=temp_cache_dir)

        cache.set("key1", "value1", ttl=3600)
        result = cache.get("key1")

        assert result == "value1"
        cache.close()

    def test_cache_miss_returns_default(self, temp_cache_dir):
        """Test that cache miss returns default value."""
        cache = Cache("test", cache_dir=temp_cache_dir)

        result = cache.get("nonexistent", default="default_value")

        assert result == "default_value"
        cache.close()

    def test_cache_delete(self, temp_cache_dir):
        """Test cache deletion."""
        cache = Cache("test", cache_dir=temp_cache_dir)

        cache.set("key1", "value1")
        assert cache.get("key1") == "value1"

        cache.delete("key1")
        assert cache.get("key1") is None
        cache.close()

    def test_cache_clear(self, temp_cache_dir):
        """Test clearing cache."""
        cache = Cache("test", cache_dir=temp_cache_dir)

        cache.set("key1", "value1")
        cache.set("key2", "value2")

        count = cache.clear()

        assert count >= 2
        assert cache.get("key1") is None
        assert cache.get("key2") is None
        cache.close()

    def test_cache_stores_complex_objects(self, temp_cache_dir):
        """Test storing complex objects."""
        cache = Cache("test", cache_dir=temp_cache_dir)

        complex_data = {
            "list": [1, 2, 3],
            "nested": {"a": 1, "b": 2},
            "number": 42.5,
        }

        cache.set("complex", complex_data)
        result = cache.get("complex")

        assert result == complex_data
        cache.close()

    def test_cache_stats(self, temp_cache_dir):
        """Test cache statistics."""
        cache = Cache("test", cache_dir=temp_cache_dir)

        cache.set("key1", "value1")
        cache.set("key2", "value2")

        stats = cache.stats()

        assert stats["namespace"] == "test"
        assert stats["entries"] >= 2
        assert "size_mb" in stats
        cache.close()

    def test_get_or_set(self, temp_cache_dir):
        """Test get_or_set with factory function."""
        cache = Cache("test", cache_dir=temp_cache_dir)
        call_count = {"count": 0}

        def factory():
            call_count["count"] += 1
            return "computed_value"

        # First call should compute
        result1 = cache.get_or_set("key", factory)
        assert result1 == "computed_value"
        assert call_count["count"] == 1

        # Second call should use cache
        result2 = cache.get_or_set("key", factory)
        assert result2 == "computed_value"
        assert call_count["count"] == 1  # Factory not called again

        cache.close()
