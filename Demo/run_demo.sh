#!/bin/bash
# Onchain Lie Detector V3 Demo Script
# ====================================
# Demonstrates the new exploit history detection feature
# that penalizes protocols with known hacks/exploits.

set -e

echo "=============================================="
echo "   Onchain Lie Detector V3 Demo"
echo "=============================================="


# Change to project root
cd "$(dirname "$0")/.."

# Ensure output directory exists
mkdir -p Demo/reports

echo "Running batch analysis on demo protocols..."
echo "This will take a few minutes..."
echo ""

# Run batch analysis
liedetector batch Demo/protocols.txt -o Demo/reports/

echo ""
echo "=============================================="
echo "Demo Complete!"
echo "=============================================="
echo ""
echo "Reports saved to: Demo/reports/"
echo ""
echo "Key files to review:"
echo "  - Demo/reports/SUMMARY.md - Overview of all protocols"
echo "  - Demo/reports/euler_trust_report.md - Hacked but recovered"
echo "  - Demo/reports/ronin_trust_report.md - Hacked, not recovered"
echo "  - Demo/reports/aave_trust_report.md - Clean blue-chip"
echo ""

