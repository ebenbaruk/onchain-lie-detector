"""Trusted protocol registry for reputation-based scoring.

Registry of established protocols with tier bonuses:
- Blue chip: +15 points (Aave, Uniswap, Compound, etc.)
- Established: +10 points (GMX, Lido, etc.)
- Growing: +5 points (newer but reputable protocols)

This prevents false positives for well-known protocols.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class ProtocolTier(str, Enum):
    """Protocol reputation tiers."""

    BLUE_CHIP = "blue_chip"  # Top protocols, multi-year track record
    ESTABLISHED = "established"  # Solid protocols, 1+ year track record
    GROWING = "growing"  # Newer but reputable protocols
    UNKNOWN = "unknown"  # No reputation data


@dataclass
class TrustedProtocolInfo:
    """Information about a trusted protocol."""

    slug: str
    name: str
    tier: ProtocolTier
    governance: str  # "dao", "multisig", "foundation"
    timelock_hours: Optional[float]
    audits: int  # Number of audits
    category: str  # "lending", "dex", "yield", etc.
    chains: list[str]  # Supported chains
    notes: str = ""


# Tier score bonuses
TIER_BONUS = {
    ProtocolTier.BLUE_CHIP: 15,
    ProtocolTier.ESTABLISHED: 10,
    ProtocolTier.GROWING: 5,
    ProtocolTier.UNKNOWN: 0,
}


# Registry of trusted protocols
TRUSTED_PROTOCOLS: dict[str, TrustedProtocolInfo] = {
    # ===== BLUE CHIP PROTOCOLS =====
    "aave": TrustedProtocolInfo(
        slug="aave",
        name="Aave",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=24,
        audits=10,
        category="Lending",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base", "avalanche"],
        notes="Largest lending protocol, DAO governed since 2020",
    ),
    "aave-v3": TrustedProtocolInfo(
        slug="aave-v3",
        name="Aave V3",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=24,
        audits=10,
        category="Lending",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base", "avalanche"],
    ),
    "uniswap": TrustedProtocolInfo(
        slug="uniswap",
        name="Uniswap",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=48,
        audits=8,
        category="Dexes",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base"],
        notes="Largest DEX by volume, pioneered AMM model",
    ),
    "uniswap-v3": TrustedProtocolInfo(
        slug="uniswap-v3",
        name="Uniswap V3",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=48,
        audits=8,
        category="Dexes",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base"],
    ),
    "compound": TrustedProtocolInfo(
        slug="compound",
        name="Compound",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=48,
        audits=8,
        category="Lending",
        chains=["ethereum"],
        notes="Pioneer of DeFi lending, highly audited",
    ),
    "compound-v3": TrustedProtocolInfo(
        slug="compound-v3",
        name="Compound V3",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=48,
        audits=6,
        category="Lending",
        chains=["ethereum", "polygon", "arbitrum", "base"],
    ),
    "makerdao": TrustedProtocolInfo(
        slug="makerdao",
        name="MakerDAO",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=48,
        audits=15,
        category="CDP",
        chains=["ethereum"],
        notes="DAI stablecoin, longest running major DeFi protocol",
    ),
    "lido": TrustedProtocolInfo(
        slug="lido",
        name="Lido",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=72,
        audits=12,
        category="Liquid Staking",
        chains=["ethereum", "polygon", "solana"],
        notes="Largest liquid staking protocol",
    ),
    "curve-dex": TrustedProtocolInfo(
        slug="curve-dex",
        name="Curve Finance",
        tier=ProtocolTier.BLUE_CHIP,
        governance="dao",
        timelock_hours=72,
        audits=10,
        category="Dexes",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base", "avalanche"],
        notes="Dominant stablecoin DEX",
    ),
    "convex-finance": TrustedProtocolInfo(
        slug="convex-finance",
        name="Convex Finance",
        tier=ProtocolTier.BLUE_CHIP,
        governance="multisig",
        timelock_hours=24,
        audits=6,
        category="Yield",
        chains=["ethereum"],
    ),
    "yearn-finance": TrustedProtocolInfo(
        slug="yearn-finance",
        name="Yearn Finance",
        tier=ProtocolTier.BLUE_CHIP,
        governance="multisig",
        timelock_hours=24,
        audits=8,
        category="Yield Aggregator",
        chains=["ethereum", "fantom", "arbitrum"],
    ),

    # ===== ESTABLISHED PROTOCOLS =====
    "gmx": TrustedProtocolInfo(
        slug="gmx",
        name="GMX",
        tier=ProtocolTier.ESTABLISHED,
        governance="multisig",
        timelock_hours=24,
        audits=5,
        category="Derivatives",
        chains=["arbitrum", "avalanche"],
    ),
    "gmx-v2": TrustedProtocolInfo(
        slug="gmx-v2",
        name="GMX V2",
        tier=ProtocolTier.ESTABLISHED,
        governance="multisig",
        timelock_hours=24,
        audits=4,
        category="Derivatives",
        chains=["arbitrum", "avalanche"],
    ),
    "rocket-pool": TrustedProtocolInfo(
        slug="rocket-pool",
        name="Rocket Pool",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=168,  # 7 days
        audits=6,
        category="Liquid Staking",
        chains=["ethereum"],
    ),
    "frax": TrustedProtocolInfo(
        slug="frax",
        name="Frax Finance",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=72,
        audits=5,
        category="Stablecoin",
        chains=["ethereum", "arbitrum", "optimism"],
    ),
    "synthetix": TrustedProtocolInfo(
        slug="synthetix",
        name="Synthetix",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=48,
        audits=10,
        category="Derivatives",
        chains=["ethereum", "optimism"],
    ),
    "balancer-v2": TrustedProtocolInfo(
        slug="balancer-v2",
        name="Balancer V2",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=24,
        audits=6,
        category="Dexes",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base"],
    ),
    "sushi": TrustedProtocolInfo(
        slug="sushi",
        name="SushiSwap",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=48,
        audits=5,
        category="Dexes",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base"],
    ),
    "1inch-network": TrustedProtocolInfo(
        slug="1inch-network",
        name="1inch",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=24,
        audits=6,
        category="DEX Aggregator",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base"],
    ),
    "morpho": TrustedProtocolInfo(
        slug="morpho",
        name="Morpho",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=24,
        audits=5,
        category="Lending",
        chains=["ethereum"],
    ),
    "spark": TrustedProtocolInfo(
        slug="spark",
        name="Spark Protocol",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=48,
        audits=4,
        category="Lending",
        chains=["ethereum"],
        notes="MakerDAO's lending arm",
    ),
    "pendle": TrustedProtocolInfo(
        slug="pendle",
        name="Pendle",
        tier=ProtocolTier.ESTABLISHED,
        governance="multisig",
        timelock_hours=24,
        audits=4,
        category="Yield",
        chains=["ethereum", "arbitrum"],
    ),
    "radiant-v2": TrustedProtocolInfo(
        slug="radiant-v2",
        name="Radiant Capital",
        tier=ProtocolTier.ESTABLISHED,
        governance="dao",
        timelock_hours=24,
        audits=4,
        category="Lending",
        chains=["arbitrum", "bsc"],
    ),

    # ===== GROWING PROTOCOLS =====
    "aerodrome": TrustedProtocolInfo(
        slug="aerodrome",
        name="Aerodrome",
        tier=ProtocolTier.GROWING,
        governance="multisig",
        timelock_hours=24,
        audits=3,
        category="Dexes",
        chains=["base"],
        notes="Leading DEX on Base",
    ),
    "velodrome-v2": TrustedProtocolInfo(
        slug="velodrome-v2",
        name="Velodrome V2",
        tier=ProtocolTier.GROWING,
        governance="multisig",
        timelock_hours=24,
        audits=3,
        category="Dexes",
        chains=["optimism"],
    ),
    "camelot": TrustedProtocolInfo(
        slug="camelot",
        name="Camelot",
        tier=ProtocolTier.GROWING,
        governance="multisig",
        timelock_hours=24,
        audits=3,
        category="Dexes",
        chains=["arbitrum"],
    ),
    "eigenlayer": TrustedProtocolInfo(
        slug="eigenlayer",
        name="EigenLayer",
        tier=ProtocolTier.GROWING,
        governance="multisig",
        timelock_hours=72,
        audits=5,
        category="Restaking",
        chains=["ethereum"],
    ),
    "ether.fi": TrustedProtocolInfo(
        slug="ether.fi",
        name="ether.fi",
        tier=ProtocolTier.GROWING,
        governance="multisig",
        timelock_hours=48,
        audits=4,
        category="Liquid Staking",
        chains=["ethereum"],
    ),
    "across": TrustedProtocolInfo(
        slug="across",
        name="Across Protocol",
        tier=ProtocolTier.GROWING,
        governance="dao",
        timelock_hours=24,
        audits=4,
        category="Bridge",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base"],
    ),
    "stargate": TrustedProtocolInfo(
        slug="stargate",
        name="Stargate Finance",
        tier=ProtocolTier.GROWING,
        governance="multisig",
        timelock_hours=24,
        audits=4,
        category="Bridge",
        chains=["ethereum", "polygon", "arbitrum", "optimism", "base", "avalanche"],
    ),
}


def get_protocol_tier(slug: str) -> ProtocolTier:
    """Get the tier for a protocol.

    Args:
        slug: Protocol slug (e.g., "aave", "uniswap")

    Returns:
        ProtocolTier
    """
    slug = slug.lower().strip()

    if slug in TRUSTED_PROTOCOLS:
        return TRUSTED_PROTOCOLS[slug].tier

    # Check for partial matches (e.g., "aave-v3" matches "aave")
    for key, info in TRUSTED_PROTOCOLS.items():
        if slug.startswith(key) or key.startswith(slug):
            return info.tier

    return ProtocolTier.UNKNOWN


def get_protocol_info(slug: str) -> Optional[TrustedProtocolInfo]:
    """Get trusted protocol information.

    Args:
        slug: Protocol slug

    Returns:
        TrustedProtocolInfo or None
    """
    slug = slug.lower().strip()

    if slug in TRUSTED_PROTOCOLS:
        return TRUSTED_PROTOCOLS[slug]

    # Check partial matches
    for key, info in TRUSTED_PROTOCOLS.items():
        if slug.startswith(key) or key.startswith(slug):
            return info

    return None


def get_tier_bonus(slug: str) -> int:
    """Get the reputation bonus for a protocol.

    Args:
        slug: Protocol slug

    Returns:
        Score bonus (0-15)
    """
    tier = get_protocol_tier(slug)
    return TIER_BONUS.get(tier, 0)


def is_trusted_protocol(slug: str) -> bool:
    """Check if a protocol is in the trusted registry.

    Args:
        slug: Protocol slug

    Returns:
        True if protocol is trusted
    """
    return get_protocol_tier(slug) != ProtocolTier.UNKNOWN


def get_expected_governance(slug: str) -> Optional[str]:
    """Get expected governance type for a protocol.

    Args:
        slug: Protocol slug

    Returns:
        Governance type ("dao", "multisig", "foundation") or None
    """
    info = get_protocol_info(slug)
    return info.governance if info else None


def get_expected_timelock(slug: str) -> Optional[float]:
    """Get expected timelock hours for a protocol.

    Args:
        slug: Protocol slug

    Returns:
        Timelock hours or None
    """
    info = get_protocol_info(slug)
    return info.timelock_hours if info else None
