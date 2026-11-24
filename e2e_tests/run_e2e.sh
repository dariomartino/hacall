#!/usr/bin/env bash
set -e
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )/.." && pwd )"
cd "$DIR"
export PYTHONPATH="$DIR/backend:$DIR"
export MOCK_MODE="true"
export DEFAULT_AI_PROVIDER="mock"

echo "======================================================="
echo "Running HA Voice Call End-to-End Test Suite (pytest)"
echo "======================================================="
pytest e2e_tests/ -v --tb=short
echo "[SUCCESS] All E2E Tests Passed!"
