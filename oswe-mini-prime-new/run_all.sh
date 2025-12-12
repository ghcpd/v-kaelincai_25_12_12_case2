#!/usr/bin/env bash
set -e

# Run old project's tests
pushd ../issue_project
pytest -q || true
popd

# Run new project's tests
pytest -q || true

# Compare results (very simple)
python - <<'PY'
import json, subprocess
r = subprocess.run(['pytest','-q','--disable-warnings','-k','not slow'], capture_output=True, text=True)
print('New tests output:')
print(r.stdout)
PY
