#!/usr/bin/env bash
set -e

# Run the integration test suite and collect results
pytest -q --maxfail=1 || true
pytest -q tests/test_ranking_v2.py -q --disable-warnings -q | tee results/test_results.txt
