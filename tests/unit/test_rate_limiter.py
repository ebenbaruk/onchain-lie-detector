"""Tests for rate limiter module."""

import time

import pytest

from liedetector.data.rate_limiter import RateLimiter, TokenBucket


class TestTokenBucket:
    """Tests for TokenBucket class."""

    def test_bucket_allows_burst(self):
        """Test that bucket allows burst up to capacity."""
        bucket = TokenBucket(rate=1, capacity=5)

        # Should allow 5 requests immediately
        for _ in range(5):
            assert bucket.acquire(blocking=False) is True

        # 6th request should fail without blocking
        assert bucket.acquire(blocking=False) is False

    def test_bucket_refills_over_time(self):
        """Test that bucket refills tokens over time."""
        bucket = TokenBucket(rate=10, capacity=10)

        # Drain all tokens
        for _ in range(10):
            bucket.acquire(blocking=False)

        assert bucket.acquire(blocking=False) is False

        # Wait for refill (0.1s = 1 token at 10/s)
        time.sleep(0.15)

        assert bucket.acquire(blocking=False) is True

    def test_time_until_available(self):
        """Test time estimation for token availability."""
        bucket = TokenBucket(rate=2, capacity=2)

        # Drain tokens
        bucket.acquire(blocking=False)
        bucket.acquire(blocking=False)

        wait_time = bucket.time_until_available()

        # Should need ~0.5s for 1 token at 2/s
        assert 0.4 <= wait_time <= 0.6


class TestRateLimiter:
    """Tests for RateLimiter manager class."""

    def test_configure_limiter(self):
        """Test configuring a new limiter."""
        RateLimiter.configure("test_limiter", rate=10, capacity=20)

        stats = RateLimiter.stats()
        assert "test_limiter" in stats
        assert stats["test_limiter"]["rate"] == 10
        assert stats["test_limiter"]["capacity"] == 20

    def test_acquire_from_limiter(self):
        """Test acquiring tokens from named limiter."""
        RateLimiter.configure("test_acquire", rate=100)

        result = RateLimiter.acquire("test_acquire", blocking=False)
        assert result is True

    def test_unknown_limiter_allows_request(self):
        """Test that unknown limiter allows requests with warning."""
        result = RateLimiter.acquire("nonexistent_limiter", blocking=False)
        assert result is True
