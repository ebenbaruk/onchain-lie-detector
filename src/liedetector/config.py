"""Configuration management for Onchain Lie Detector."""

from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Chain(str, Enum):
    """Supported blockchain networks."""

    ETHEREUM = "ethereum"
    BASE = "base"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # API Keys
    alchemy_api_key: str = Field(default="", description="Alchemy API key for RPC access")
    dune_api_key: str = Field(default="", description="Dune Analytics API key")
    etherscan_api_key: str = Field(default="", description="Etherscan API key")
    basescan_api_key: str = Field(default="", description="Basescan API key for Base chain")

    # RPC Endpoints (with fallbacks)
    eth_rpc_endpoints: list[str] = Field(
        default_factory=lambda: [
            "https://eth.llamarpc.com",
            "https://rpc.ankr.com/eth",
            "https://ethereum.publicnode.com",
        ]
    )
    base_rpc_endpoints: list[str] = Field(
        default_factory=lambda: [
            "https://base.llamarpc.com",
            "https://rpc.ankr.com/base",
            "https://base.publicnode.com",
        ]
    )

    # Cache settings
    cache_dir: Path = Field(default=Path(".cache"))
    cache_size_limit_gb: float = Field(default=5.0, ge=0.1, le=100)

    # Rate limiting (requests per second)
    rate_limit_etherscan: int = Field(default=5, ge=1, le=100)
    rate_limit_dune: int = Field(default=55, ge=1, le=100)
    rate_limit_rpc: int = Field(default=50, ge=1, le=500)

    # Logging
    log_level: str = Field(default="INFO")

    # Analysis thresholds
    tvl_concentration_critical: float = Field(default=0.70, description="Top 10 > 70% = CRITICAL")
    tvl_concentration_warning: float = Field(default=0.50, description="Top 10 > 50% = WARNING")
    gini_penalty_threshold: float = Field(default=0.80, description="Gini > 0.8 = penalty")
    sybil_cluster_threshold: int = Field(default=10, description="10+ wallets = HIGH sybil")
    sybil_time_window_hours: int = Field(default=48, description="Creation time proximity window")

    @field_validator("eth_rpc_endpoints", "base_rpc_endpoints", mode="before")
    @classmethod
    def parse_endpoints(cls, v: str | list[str]) -> list[str]:
        """Parse comma-separated endpoint strings into lists."""
        if isinstance(v, str):
            return [e.strip() for e in v.split(",") if e.strip()]
        return v

    def get_rpc_endpoints(self, chain: Chain) -> list[str]:
        """Get RPC endpoints for a specific chain, with Alchemy prepended if configured."""
        endpoints = []

        if self.alchemy_api_key:
            if chain == Chain.ETHEREUM:
                endpoints.append(
                    f"https://eth-mainnet.g.alchemy.com/v2/{self.alchemy_api_key}"
                )
            elif chain == Chain.BASE:
                endpoints.append(
                    f"https://base-mainnet.g.alchemy.com/v2/{self.alchemy_api_key}"
                )

        if chain == Chain.ETHEREUM:
            endpoints.extend(self.eth_rpc_endpoints)
        elif chain == Chain.BASE:
            endpoints.extend(self.base_rpc_endpoints)

        return endpoints

    def get_etherscan_base_url(self, chain: Chain) -> str:
        """Get the appropriate Etherscan API base URL for the chain."""
        if chain == Chain.ETHEREUM:
            return "https://api.etherscan.io/api"
        elif chain == Chain.BASE:
            return "https://api.basescan.org/api"
        raise ValueError(f"Unsupported chain: {chain}")

    def get_etherscan_api_key(self, chain: Chain) -> str:
        """Get the appropriate Etherscan API key for the chain."""
        if chain == Chain.ETHEREUM:
            return self.etherscan_api_key
        elif chain == Chain.BASE:
            return self.basescan_api_key or self.etherscan_api_key
        return self.etherscan_api_key


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Cache TTL constants (in seconds)
class CacheTTL:
    """Cache time-to-live constants."""

    FOREVER = None  # Never expires (contract ABIs)
    WEEK = 7 * 24 * 60 * 60  # Transaction data
    DAY = 24 * 60 * 60  # TVL history
    HOUR = 60 * 60  # Holder data
    FIVE_MIN = 5 * 60  # Current TVL
