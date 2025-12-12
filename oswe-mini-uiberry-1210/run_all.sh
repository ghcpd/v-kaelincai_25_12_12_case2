#!/usr/bin/env bash
set -euo pipefail

echo "Run legacy project tests (if available) and v2 tests, collect artifacts."

ROOT_DIR=$(pwd)

# 1) legacy project (issue_project)
LEGACY_DIR="${ROOT_DIR}/../issue_project"
if [ -d "${LEGACY_DIR}" ]; then
  echo "Running legacy tests in ${LEGACY_DIR}..."
  pushd "${LEGACY_DIR}" >/dev/null
  pytest -q tests/test_ranking.py -q | tee "${ROOT_DIR}/results/results_pre.txt" || true
  popd >/dev/null
else
  echo "Legacy project not found at ${LEGACY_DIR}, skipping..."
fi

# 2) v2 project
echo "Running v2 integration tests..."
pushd "${ROOT_DIR}" >/dev/null
./run_tests.sh
popd >/dev/null

echo "All runs finished. See ./results and ./logs for artifacts."
