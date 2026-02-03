"""Token bucket rate limiter for API calls."""

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class TokenBucket:
    """Token bucket for rate limiting.

    Tokens are added at a fixed rate up to a maximum capacity.
    Each request consumes one token.
    """

    rate: float  # Tokens per second
    capacity: float  # Maximum tokens
    tokens: float = field(init=False)
    last_update: float = field(init=False, default_factory=time.monotonic)
    lock: threading.Lock = field(init=False, default_factory=threading.Lock)

    def __post_init__(self):
        self.tokens = self.capacity

    def _refill(self) -> None:
        """Refill tokens based on elapsed time."""
        now = time.monotonic()
        elapsed = now - self.last_update
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_update = now

    def acquire(self, tokens: float = 1.0, blocking: bool = True) -> bool:
        """Acquire tokens from the bucket.

        Args:
            tokens: Number of tokens to acquire
            blocking: If True, wait until tokens are available

        Returns:
            True if tokens were acquired, False if non-blocking and unavailable
        """
        with self.lock:
            self._refill()

            if self.tokens >= tokens:
                self.tokens -= tokens
                return True

            if not blocking:
                return False

            # Calculate wait time
            needed = tokens - self.tokens
            wait_time = needed / self.rate
            logger.debug(f"Rate limited, waiting {wait_time:.2f}s for tokens")

        # Wait outside lock
        time.sleep(wait_time)

        # Retry after waiting
        with self.lock:
            self._refill()
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            return False

    async def acquire_async(self, tokens: float = 1.0) -> bool:
        """Async version of acquire."""
        with self.lock:
            self._refill()

            if self.tokens >= tokens:
                self.tokens -= tokens
                return True

            needed = tokens - self.tokens
            wait_time = needed / self.rate

        logger.debug(f"Rate limited, waiting {wait_time:.2f}s for tokens")
        await asyncio.sleep(wait_time)

        with self.lock:
            self._refill()
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            return False

    def time_until_available(self, tokens: float = 1.0) -> float:
        """Get time until requested tokens are available.

        Returns:
            Seconds until tokens available (0 if available now)
        """
        with self.lock:
            self._refill()
            if self.tokens >= tokens:
                return 0.0
            needed = tokens - self.tokens
            return needed / self.rate


class RateLimiter:
    """Manages multiple rate limiters by name."""

    _limiters: dict[str, TokenBucket] = {}
    _lock = threading.Lock()

    @classmethod
    def get_limiter(
        cls,
        name: str,
        rate: Optional[float] = None,
        capacity: Optional[float] = None,
    ) -> TokenBucket:
        """Get or create a rate limiter.

        Args:
            name: Limiter name (e.g., "etherscan", "dune")
            rate: Requests per second (required for new limiters)
            capacity: Burst capacity (defaults to rate * 2)

        Returns:
            TokenBucket instance
        """
        with cls._lock:
            if name not in cls._limiters:
                if rate is None:
                    raise ValueError(f"Rate required for new limiter '{name}'")
                capacity = capacity or rate * 2
                cls._limiters[name] = TokenBucket(rate=rate, capacity=capacity)
                logger.debug(f"Created rate limiter '{name}': {rate}/s, capacity {capacity}")
            return cls._limiters[name]

    @classmethod
    def configure(cls, name: str, rate: float, capacity: Optional[float] = None) -> TokenBucket:
        """Configure a rate limiter (creates or updates).

        Args:
            name: Limiter name
            rate: Requests per second
            capacity: Burst capacity

        Returns:
            TokenBucket instance
        """
        with cls._lock:
            capacity = capacity or rate * 2
            cls._limiters[name] = TokenBucket(rate=rate, capacity=capacity)
            logger.info(f"Configured rate limiter '{name}': {rate}/s, capacity {capacity}")
            return cls._limiters[name]

    @classmethod
    def acquire(cls, name: str, tokens: float = 1.0, blocking: bool = True) -> bool:
        """Acquire tokens from a named limiter.

        Args:
            name: Limiter name
            tokens: Tokens to acquire
            blocking: Wait if unavailable

        Returns:
            True if acquired
        """
        limiter = cls._limiters.get(name)
        if limiter is None:
            logger.warning(f"Unknown rate limiter '{name}', allowing request")
            return True
        return limiter.acquire(tokens, blocking)

    @classmethod
    async def acquire_async(cls, name: str, tokens: float = 1.0) -> bool:
        """Async acquire tokens from a named limiter."""
        limiter = cls._limiters.get(name)
        if limiter is None:
            logger.warning(f"Unknown rate limiter '{name}', allowing request")
            return True
        return await limiter.acquire_async(tokens)

    @classmethod
    def stats(cls) -> dict[str, dict]:
        """Get stats for all limiters."""
        with cls._lock:
            return {
                name: {
                    "rate": limiter.rate,
                    "capacity": limiter.capacity,
                    "tokens_available": limiter.tokens,
                }
                for name, limiter in cls._limiters.items()
            }


def rate_limited(limiter_name: str, tokens: float = 1.0):
    """Decorator to rate limit a function.

    Args:
        limiter_name: Name of the rate limiter to use
        tokens: Tokens to consume per call
    """

    def decorator(func):
        def wrapper(*args, **kwargs):
            RateLimiter.acquire(limiter_name, tokens)
            return func(*args, **kwargs)

        async def async_wrapper(*args, **kwargs):
            await RateLimiter.acquire_async(limiter_name, tokens)
            return await func(*args, **kwargs)

        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return wrapper

    return decorator
