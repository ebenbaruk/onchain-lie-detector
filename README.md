# Onchain Lie Detector

**Automated Trust Reports for Crypto Protocol Due Diligence**


---

## The Problem

**Crypto investment firms waste hundreds of hours manually verifying protocol claims.**

Most protocols exaggerate their metrics:
- **Inflated TVL** through circular deposits and recursive leverage
- **Fake user counts** via sybil wallets funded from the same source
- **Manufactured growth** through unsustainable token incentives
- **Hidden risks** from past exploits, unverified contracts, and EOA admin keys

**Getting fooled means losing money. Catching lies early means better investment decisions.**

Currently, this verification process is manual, inconsistent, and requires deep technical expertise.

---

## The Solution

A CLI tool that takes a **protocol name or contract address** as input and outputs a **Trust Report** — an automated audit that compares on-chain reality against claimed metrics.

```bash
$ liedetector analyze harvest-finance

Trust Score: 36.8/100
Trust Level: VERY_LOW

Protocol shows multiple warning signs. High risk - proceed only
with extreme caution and limited exposure.

Key Findings:
- [HIGH] Exploit History: $34M hack in 2020, funds not fully recovered
- [MEDIUM] Moderate Sybil Indicators: 7.1% potential sybil rate
- [MEDIUM] High TVL Concentration: Top 10 holders control 68%
```

**The tool doesn't replace human judgment. It accelerates it** by surfacing red flags and evidence that would take hours to find manually.

---

## Key Features

###Exploit History Detection

Automatically identifies protocols with known hacks and applies intelligent penalties:

| Protocol | Hack Amount | Recovered? | Score Impact |
|----------|-------------|------------|--------------|
| Euler | $197M | Yes | -15 points |
| Ronin | $624M | No | -30 points |
| Harvest | $34M | Partial | -20 points |

```python
# Penalty Logic
- Base penalty by severity (CRITICAL: 30, HIGH: 20, MEDIUM: 10)
- 50% reduction if funds were fully recovered
- +5 recency penalty for hacks < 1 year old
- Maximum penalty capped at 35 points
```

### TVL Authenticity Analysis

Detects inflated TVL through multiple methods:

- **Concentration Analysis**: Gini coefficient, HHI, top-N holder percentages
- **Circular TVL Detection**: Johnson's algorithm for cycle detection in fund flows
- **Recursive Leverage**: Identifies wash deposits and self-referential positions

### Sybil Detection

Identifies fake users through graph analysis:

- **Funding Tree Analysis**: Traces first ETH transaction to find common funders
- **Louvain Clustering**: Community detection for behavioral patterns
- **Temporal Analysis**: Flags accounts created in coordinated time windows

### Red Flag Scanner

Surfaces security concerns:

- Contract verification status (verified vs unverified)
- Proxy patterns (EIP-1967) and upgradeability risks
- Admin key assessment (DAO vs multisig vs EOA)
- Team wallet activity monitoring

---

## Demo Results

Real analysis comparing clean protocols vs hacked protocols:

| Protocol | Score | Trust Level | Key Factor |
|----------|-------|-------------|------------|
| **Aave V3** | 98 | HIGH | Clean blue-chip, DAO governed |
| **Uniswap V3** | 98 | HIGH | Clean blue-chip, well-distributed |
| **Euler V2** | 81.7 | HIGH | $197M hack but funds recovered |
| **Compound V3** | 71.8 | MODERATE | Clean, minor concentration issues |
| **Badger DAO** | 63.4 | MODERATE | $120M hack, not recovered |
| **Harvest Finance** | 36.8 | VERY_LOW | $34M hack, partial recovery |

### View Sample Reports

Full trust reports are available in the [`Demo/`](Demo/) folder:

| Report | Score | View |
|--------|-------|------|
| Aave V3 (Clean) | 98 | [aave_trust_report.md](Demo/reports/aave_trust_report.md) |
| Harvest Finance (Hacked) | 36.8 | [harvest-finance_trust_report.md](Demo/reports/harvest-finance_trust_report.md) |
| Euler V2 (Recovered) | 81.7 | [euler_trust_report.md](Demo/reports/euler_trust_report.md) |

Run the demo yourself: `cd Demo && bash run_demo.sh`

---

## Installation

```bash
# Clone the repository
git clone https://github.com/panga-capital/onchain-lie-detector.git
cd onchain-lie-detector

# Install with pip (editable mode)
pip install -e .

# Or with development dependencies
pip install -e ".[dev]"
```

## Configuration

Create a `.env` file with your API keys:

```bash
cp .env.example .env
```

Required API keys (all have generous free tiers):

| Provider | Purpose | Free Tier |
|----------|---------|-----------|
| **Alchemy** | RPC blockchain access | 30M compute units/month |
| **Dune Analytics** | Indexed transaction data | 55 requests/min |
| **Etherscan** | Contract ABIs & labels | 100k calls/day |

---

## Usage

### Analyze a Single Protocol

```bash
# Basic analysis
liedetector analyze aave

# Specify chain
liedetector analyze gmx --chain base

# Save report to file
liedetector analyze compound -o reports/compound.md

# JSON output for programmatic use
liedetector analyze aave --json
```

### Batch Analysis

```bash
# Analyze multiple protocols
liedetector batch protocols.txt -o reports/

# protocols.txt format:
# aave
# compound
# uniswap
```

### Search Protocols

```bash
liedetector search "lending" --limit 10
```

### Run the Demo

```bash
cd Demo && bash run_demo.sh
```

---

## Trust Score Methodology

The final score combines multiple weighted factors:

```
Base Score = Weighted Average of Module Scores
  - TVL Module (weight: 1.5x)
  - Users Module (weight: 1.2x)
  - Redflags Module (weight: 1.3x)

Adjustments:
  - Exploit Penalty: -0 to -35 (hack history)
  - Reputation Bonus: +0 to +15 (blue-chip protocols)
  - Governance Modifier: +20 (DAO) to -20 (EOA admin)
  - Severity Penalties: -20 per CRITICAL finding

Final Score = min(98, max(0, adjusted_score))
```

### Trust Levels

| Score Range | Level | Recommendation |
|-------------|-------|----------------|
| 80-98 | HIGH | Proceed with standard due diligence |
| 60-79 | MODERATE | Investigate flagged items before proceeding |
| 40-59 | LOW | Conduct thorough investigation of all red flags |
| 20-39 | VERY_LOW | High risk - extreme caution required |
| 0-19 | CRITICAL | NOT RECOMMENDED - significant risk of loss |

---

## Architecture

```
src/liedetector/
├── cli.py                      # Typer CLI interface
├── orchestrator.py             # Module coordination & parallel execution
├── config.py                   # Environment configuration
│
├── data/
│   ├── cache.py                # DiskCache with TTL expiration
│   ├── rate_limiter.py         # Token bucket rate limiting
│   ├── exploit_history.py      # V3: Known exploits registry
│   ├── trusted_protocols.py    # Blue-chip protocol registry
│   └── providers/
│       ├── rpc_provider.py     # Multi-chain RPC with fallbacks
│       ├── defillama.py        # TVL & protocol metadata
│       ├── dune.py             # Indexed blockchain queries
│       └── etherscan.py        # Contract data & ABIs
│
├── modules/
│   ├── base_module.py          # Abstract base class
│   ├── tvl/
│   │   ├── concentration.py    # Gini, HHI, top-N analysis
│   │   └── circular.py         # Johnson's cycle detection
│   ├── users/
│   │   ├── sybil_detector.py   # Funding tree + Louvain
│   │   └── engagement.py       # User retention metrics
│   └── redflags/
│       ├── contract_scanner.py # Verification & proxy detection
│       └── governance.py       # Admin key assessment
│
├── scoring/
│   ├── scorer.py               # Unified trust score calculation
│   └── category_profiles.py    # Category-specific thresholds
│
└── reports/
    ├── generator.py            # Jinja2 report generation
    └── templates/
        └── trust_report.md.j2  # Markdown report template
```

---

## Detection Algorithms

### Circular TVL (Johnson's Algorithm)

```python
# Build directed graph of fund flows between addresses
# Detect cycles involving protocol contracts
# Calculate ratio of circular to total TVL

Flags:
- Deposits withdrawn and re-deposited within 7 days
- Strongly connected wallet components
- Rapid cycling patterns (same funds, multiple deposits)
```

### Sybil Detection (Funding Tree + Louvain)

```python
# Trace each wallet's first ETH transaction
# Build graph of funder → funded relationships
# Apply Louvain community detection

Thresholds:
- 10+ wallets from same funder = HIGH confidence sybil
- Accounts created within 48 hours = Additional signal
- Cluster size > 50 = CRITICAL finding
```

### Exploit History Lookup

```python
# Registry of 20+ known DeFi exploits (2020-2024)
# Matches protocol slug with partial matching
# Calculates penalty based on severity + recovery

Known exploits include:
- Ronin ($624M), Wormhole ($320M), Euler ($197M)
- Nomad ($190M), Beanstalk ($182M), Cream ($130M)
- Badger ($120M), Harvest ($34M), and more
```

---

## Development

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=liedetector

# Type checking
mypy src/liedetector

# Linting
ruff check src/liedetector

# Run specific test file
pytest tests/unit/test_exploit_history.py -v
```

### Test Coverage

- **108 unit tests** covering all modules
- **18 exploit history tests** for V3 features
- **Golden tests** for known protocol behavior

---

## API Rate Limits & Sustainability

Designed to operate entirely within free API tiers:

| Provider | Free Limit | Per Analysis | Monthly Capacity |
|----------|------------|--------------|------------------|
| Alchemy | 30M CU | ~50k CU | 600 analyses |
| Dune | 55 req/min | ~10 requests | Unlimited |
| Etherscan | 100k/day | ~50 calls | 2000 analyses |
| DefiLlama | Unlimited | ~5 calls | Unlimited |

**Sustainable for 500+ protocol analyses per month** without paid upgrades.

---

## Roadmap

- [x] V1: Core TVL and sybil detection
- [x] V2: Governance-aware scoring, reputation bonuses
- [x] V3: Exploit history detection
- [ ] V4: Token emission sustainability analysis
- [ ] V5: Cross-protocol exposure mapping
- [ ] V6: Real-time monitoring & alerts


---

<p align="center">
  <b>Crypto Due Diligence, Automated</b><br>
</p>
