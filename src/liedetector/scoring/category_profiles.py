"""Category-specific scoring profiles.

Different protocol categories have different "normal" behaviors:
- Lending protocols naturally have high user retention (users keep positions open)
- DEX protocols have more one-time users (swappers)
- Bridges have very high one-time user rates (cross-chain transfers)

This module adjusts thresholds based on protocol category to reduce false positives.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class CategoryProfile:
    """Scoring profile for a protocol category."""

    category: str
    # TVL concentration thresholds
    normal_top10_concentration: float  # Expected top-10 holder % (0-100)
    critical_top10_concentration: float  # Red flag threshold
    # User engagement thresholds
    normal_one_time_user_rate: float  # Expected one-time user % (0-100)
    warning_one_time_user_rate: float  # Warning threshold
    # Sybil thresholds
    expected_sybil_rate: float  # Base sybil rate to expect (0-100)
    # Description for reports
    description: str


# Default profile for unknown categories
DEFAULT_PROFILE = CategoryProfile(
    category="Unknown",
    normal_top10_concentration=50,
    critical_top10_concentration=70,
    normal_one_time_user_rate=50,
    warning_one_time_user_rate=70,
    expected_sybil_rate=10,
    description="Unknown category - using default thresholds",
)


# Category-specific profiles
CATEGORY_PROFILES: dict[str, CategoryProfile] = {
    # LENDING PROTOCOLS
    # High retention (users keep positions), moderate concentration
    "lending": CategoryProfile(
        category="Lending",
        normal_top10_concentration=60,  # Whales are normal
        critical_top10_concentration=80,
        normal_one_time_user_rate=70,  # Many users borrow once
        warning_one_time_user_rate=85,
        expected_sybil_rate=5,  # Low sybil incentive
        description="Lending protocols typically have higher concentration due to institutional depositors",
    ),
    "cdp": CategoryProfile(
        category="CDP",
        normal_top10_concentration=65,
        critical_top10_concentration=85,
        normal_one_time_user_rate=60,
        warning_one_time_user_rate=80,
        expected_sybil_rate=5,
        description="CDP protocols have high concentration as large players mint stablecoins",
    ),

    # DEX PROTOCOLS
    # Lower retention (one-off swaps), lower concentration
    "dexes": CategoryProfile(
        category="Dexes",
        normal_top10_concentration=40,  # More distributed LP
        critical_top10_concentration=60,
        normal_one_time_user_rate=50,  # Mix of regular traders and one-off
        warning_one_time_user_rate=70,
        expected_sybil_rate=8,  # Some airdrop farming
        description="DEXes have more distributed liquidity but moderate one-time users",
    ),
    "dex aggregator": CategoryProfile(
        category="DEX Aggregator",
        normal_top10_concentration=30,  # No LP, just routing
        critical_top10_concentration=50,
        normal_one_time_user_rate=60,
        warning_one_time_user_rate=75,
        expected_sybil_rate=10,
        description="Aggregators have high transaction volume but many one-time users",
    ),

    # YIELD PROTOCOLS
    # High concentration (yield farmers are whales)
    "yield": CategoryProfile(
        category="Yield",
        normal_top10_concentration=65,
        critical_top10_concentration=85,
        normal_one_time_user_rate=40,  # Yield farmers stay
        warning_one_time_user_rate=60,
        expected_sybil_rate=15,  # Airdrop farming common
        description="Yield protocols attract sophisticated farmers, often with large positions",
    ),
    "yield aggregator": CategoryProfile(
        category="Yield Aggregator",
        normal_top10_concentration=60,
        critical_top10_concentration=80,
        normal_one_time_user_rate=45,
        warning_one_time_user_rate=65,
        expected_sybil_rate=12,
        description="Aggregators pool yield strategies, attracting larger depositors",
    ),

    # LIQUID STAKING
    # Very high concentration (institutional stakers)
    "liquid staking": CategoryProfile(
        category="Liquid Staking",
        normal_top10_concentration=70,  # Institutional staking
        critical_top10_concentration=90,
        normal_one_time_user_rate=50,
        warning_one_time_user_rate=70,
        expected_sybil_rate=5,
        description="Liquid staking has high institutional concentration, which is normal",
    ),
    "restaking": CategoryProfile(
        category="Restaking",
        normal_top10_concentration=70,
        critical_top10_concentration=90,
        normal_one_time_user_rate=60,
        warning_one_time_user_rate=80,
        expected_sybil_rate=15,  # Points farming
        description="Restaking protocols often have points systems that attract farmers",
    ),

    # BRIDGES
    # Very low retention (cross-chain transfers are one-time)
    "bridge": CategoryProfile(
        category="Bridge",
        normal_top10_concentration=30,  # Distributed bridgers
        critical_top10_concentration=50,
        normal_one_time_user_rate=80,  # Most users bridge once
        warning_one_time_user_rate=95,
        expected_sybil_rate=20,  # High airdrop farming
        description="Bridges naturally have very high one-time user rates",
    ),
    "cross chain": CategoryProfile(
        category="Cross Chain",
        normal_top10_concentration=35,
        critical_top10_concentration=55,
        normal_one_time_user_rate=75,
        warning_one_time_user_rate=90,
        expected_sybil_rate=18,
        description="Cross-chain protocols have high one-time user rates due to bridging patterns",
    ),

    # DERIVATIVES
    # Moderate concentration, active traders stay
    "derivatives": CategoryProfile(
        category="Derivatives",
        normal_top10_concentration=55,
        critical_top10_concentration=75,
        normal_one_time_user_rate=40,  # Active traders return
        warning_one_time_user_rate=60,
        expected_sybil_rate=8,
        description="Derivatives platforms have sticky users who trade regularly",
    ),
    "options": CategoryProfile(
        category="Options",
        normal_top10_concentration=60,
        critical_top10_concentration=80,
        normal_one_time_user_rate=45,
        warning_one_time_user_rate=65,
        expected_sybil_rate=8,
        description="Options protocols have sophisticated users with ongoing positions",
    ),

    # STABLECOINS
    # Variable concentration
    "stablecoin": CategoryProfile(
        category="Stablecoin",
        normal_top10_concentration=50,
        critical_top10_concentration=70,
        normal_one_time_user_rate=55,
        warning_one_time_user_rate=75,
        expected_sybil_rate=10,
        description="Stablecoin protocols vary widely in user distribution",
    ),

    # INSURANCE
    # High concentration (large policies)
    "insurance": CategoryProfile(
        category="Insurance",
        normal_top10_concentration=65,
        critical_top10_concentration=85,
        normal_one_time_user_rate=60,
        warning_one_time_user_rate=80,
        expected_sybil_rate=5,
        description="Insurance protocols typically have concentrated underwriters",
    ),

    # GAMING/NFT
    # Very distributed, high one-time
    "gaming": CategoryProfile(
        category="Gaming",
        normal_top10_concentration=25,
        critical_top10_concentration=45,
        normal_one_time_user_rate=70,
        warning_one_time_user_rate=85,
        expected_sybil_rate=25,  # High bot/multi-account farming
        description="Gaming protocols have many casual users and high sybil activity",
    ),
    "nft marketplace": CategoryProfile(
        category="NFT Marketplace",
        normal_top10_concentration=35,
        critical_top10_concentration=55,
        normal_one_time_user_rate=65,
        warning_one_time_user_rate=80,
        expected_sybil_rate=20,
        description="NFT marketplaces have high user churn and wash trading concerns",
    ),

    # LAUNCHPAD
    # High sybil risk
    "launchpad": CategoryProfile(
        category="Launchpad",
        normal_top10_concentration=40,
        critical_top10_concentration=60,
        normal_one_time_user_rate=75,
        warning_one_time_user_rate=90,
        expected_sybil_rate=30,  # Very high sybil farming
        description="Launchpads are heavily targeted by sybil farmers for allocations",
    ),
}


def get_category_profile(category: str) -> CategoryProfile:
    """Get the scoring profile for a category.

    Args:
        category: Protocol category (e.g., "Lending", "Dexes")

    Returns:
        CategoryProfile
    """
    # Normalize category name
    category_lower = category.lower().strip()

    # Direct match
    if category_lower in CATEGORY_PROFILES:
        return CATEGORY_PROFILES[category_lower]

    # Partial match
    for key, profile in CATEGORY_PROFILES.items():
        if key in category_lower or category_lower in key:
            return profile

    return DEFAULT_PROFILE


def adjust_concentration_threshold(
    category: str, base_threshold: float
) -> float:
    """Adjust concentration threshold based on category.

    Args:
        category: Protocol category
        base_threshold: Default threshold

    Returns:
        Adjusted threshold
    """
    profile = get_category_profile(category)
    # Return the category-specific threshold instead of base
    return profile.critical_top10_concentration


def adjust_one_time_user_threshold(
    category: str, base_threshold: float
) -> float:
    """Adjust one-time user threshold based on category.

    Args:
        category: Protocol category
        base_threshold: Default threshold

    Returns:
        Adjusted threshold
    """
    profile = get_category_profile(category)
    return profile.warning_one_time_user_rate


def adjust_sybil_threshold(category: str, base_threshold: float) -> float:
    """Adjust sybil rate threshold based on category.

    Args:
        category: Protocol category
        base_threshold: Default threshold

    Returns:
        Adjusted threshold
    """
    profile = get_category_profile(category)
    # Add category's expected sybil rate to base threshold
    return base_threshold + profile.expected_sybil_rate


def is_concentration_normal(category: str, top10_pct: float) -> bool:
    """Check if concentration is normal for the category.

    Args:
        category: Protocol category
        top10_pct: Top 10 holder percentage (0-100)

    Returns:
        True if concentration is within normal range
    """
    profile = get_category_profile(category)
    return top10_pct <= profile.normal_top10_concentration


def is_one_time_rate_normal(category: str, one_time_pct: float) -> bool:
    """Check if one-time user rate is normal for the category.

    Args:
        category: Protocol category
        one_time_pct: One-time user percentage (0-100)

    Returns:
        True if rate is within normal range
    """
    profile = get_category_profile(category)
    return one_time_pct <= profile.normal_one_time_user_rate


def get_category_context(category: str, metrics: dict) -> dict:
    """Get contextual information for a category.

    Helps explain findings in context of what's normal for this category.

    Args:
        category: Protocol category
        metrics: Analysis metrics

    Returns:
        Context information for reporting
    """
    profile = get_category_profile(category)

    context = {
        "category": profile.category,
        "description": profile.description,
        "thresholds": {
            "normal_concentration": profile.normal_top10_concentration,
            "critical_concentration": profile.critical_top10_concentration,
            "normal_one_time_users": profile.normal_one_time_user_rate,
            "expected_sybil_rate": profile.expected_sybil_rate,
        },
        "assessments": [],
    }

    # Assess concentration if available
    if "concentration" in metrics and "top_10_pct" in metrics.get("concentration", {}):
        top10 = metrics["concentration"]["top_10_pct"]
        if top10 <= profile.normal_top10_concentration:
            context["assessments"].append(
                f"Concentration ({top10:.0f}%) is normal for {profile.category}"
            )
        elif top10 <= profile.critical_top10_concentration:
            context["assessments"].append(
                f"Concentration ({top10:.0f}%) is elevated but acceptable for {profile.category}"
            )
        else:
            context["assessments"].append(
                f"Concentration ({top10:.0f}%) exceeds normal range for {profile.category}"
            )

    # Assess one-time users if available
    if "engagement" in metrics and "one_time_ratio" in metrics.get("engagement", {}):
        one_time = metrics["engagement"]["one_time_ratio"]
        if one_time <= profile.normal_one_time_user_rate:
            context["assessments"].append(
                f"User retention ({100-one_time:.0f}% return) is healthy for {profile.category}"
            )
        elif one_time <= profile.warning_one_time_user_rate:
            context["assessments"].append(
                f"User retention is moderate ({100-one_time:.0f}% return) for {profile.category}"
            )
        else:
            context["assessments"].append(
                f"Low user retention ({one_time:.0f}% one-time users)"
            )

    # Assess sybil rate if available
    if "sybil" in metrics and "sybil_rate" in metrics.get("sybil", {}):
        sybil = metrics["sybil"]["sybil_rate"]
        adjusted_threshold = 15 + profile.expected_sybil_rate  # Base + category expectation

        if sybil <= profile.expected_sybil_rate:
            context["assessments"].append(
                f"Sybil rate ({sybil:.0f}%) is within expectations for {profile.category}"
            )
        elif sybil <= adjusted_threshold:
            context["assessments"].append(
                f"Sybil rate ({sybil:.0f}%) is elevated but common for {profile.category}"
            )
        else:
            context["assessments"].append(
                f"Sybil rate ({sybil:.0f}%) is high even for {profile.category}"
            )

    return context
