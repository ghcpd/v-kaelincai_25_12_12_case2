#!/usr/bin/env bash
set -euo pipefail

echo "Running v2 integration tests (pytest)..."
PYTEST_ARGS="-q"

# ensure venv exists
if [ -d .venv ]; then
  . .venv/Scripts/activate
fi

pytest ${PYTEST_ARGS} tests/test_post_change.py::test_01_healthy_path_and_correctness -q || true
pytest ${PYTEST_ARGS} tests/test_post_change.py -q

echo "Tests finished. Artifacts are in ./results and logs in ./logs"
