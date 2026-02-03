# Onchain Lie Detector V3 Demo

This demo showcases the **V3 exploit history detection** feature, which identifies protocols with known hacks and applies appropriate score penalties.

## Quick Start

```bash
# From project root
cd Demo && bash run_demo.sh
```

Or run individual analyses:

```bash
# Clean protocol (expected: ~95)
liedetector analyze aave

# Hacked but recovered (expected: ~55-65)
liedetector analyze euler

# Hacked, not recovered (expected: ~35-50)
liedetector analyze harvest-finance
```

## V3 New Features

### 1. Exploit History Detection
- Registry of 20+ known DeFi exploits
- Tracks amount lost, recovery status, attack type
- Historical data from 2020-2023

### 2. Intelligent Penalty System
- Base penalty by severity (CRITICAL: 30, HIGH: 20, MEDIUM: 10)
- 50% reduction if funds were fully recovered
- +5 recency penalty for hacks < 1 year old
- Maximum penalty capped at 35 points

### 3. Improved Scoring
- Increased severity penalties (CRITICAL: 15 -> 20)
- "Death spiral" for 3+ critical findings
- Penalty cap increased from 50 to 60

## Expected Results

| Protocol | Category | V3 Score | Trust Level | Key Factor |
|----------|----------|----------|-------------|------------|
| **Aave** | Clean | 90-98 | HIGH | Blue-chip, DAO governed |
| **Uniswap** | Clean | 90-95 | HIGH | Blue-chip, well-distributed |
| **Compound** | Clean | 88-95 | HIGH | Blue-chip, DAO governed |
| **Euler** | Hacked (Recovered) | 55-70 | LOW/MODERATE | $197M hack, funds returned |
| **Wormhole** | Hacked (Recovered) | 55-70 | LOW/MODERATE | $320M hack, Jump covered |
| **Harvest** | Hacked (Not Recovered) | 35-50 | LOW/VERY_LOW | $34M hack, partial recovery |
| **Ronin** | Hacked (Not Recovered) | 30-45 | VERY_LOW | $624M hack, no recovery |
| **Badger** | Hacked (Not Recovered) | 35-50 | LOW/VERY_LOW | $120M frontend attack |

## Score Breakdown Example

For a hacked protocol like Euler:

```
Base Module Score:     ~80/100
Exploit Penalty:       -15 (CRITICAL hack, but recovered = 30/2)
Reputation Bonus:       +0 (not in trusted registry)
Governance Bonus:      +10 (if DAO detected)
---------------------------------
Final Score:           ~65/100 (LOW trust)
```

For a clean protocol like Aave:

```
Base Module Score:     ~80/100
Exploit Penalty:        0 (no hacks)
Reputation Bonus:      +15 (Blue-chip tier)
Governance Bonus:      +10 (DAO + timelock)
---------------------------------
Final Score:           ~98/100 (HIGH trust, capped at 98)
```

## Files Generated

After running the demo, you'll find:

```
Demo/reports/
  SUMMARY.md              # Comparison table of all protocols
  aave_trust_report.md    # Detailed report for Aave
  euler_trust_report.md   # Detailed report with exploit history
  ronin_trust_report.md   # Detailed report showing unrecovered hack
  ...
```

## Why This Matters

Before V3, a hacked protocol like Euler could score in the 90s because:
- Good TVL distribution
- Low sybil rate
- Verified contracts

V3 fixes this by:
- Checking against known exploit registry
- Applying penalties proportional to severity
- Rewarding protocols that recovered funds
- Providing transparent penalty breakdown in reports

This makes the trust scores much more useful for actual due diligence.
