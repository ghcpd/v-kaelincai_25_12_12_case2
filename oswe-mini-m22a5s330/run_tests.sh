#!/usr/bin/env bash
set -e
rm -rf results/* || true
mkdir -p results
pytest -q tests/test_post_change.py || true
python - <<'PY'
import json,glob
results = {'tests': []}
for f in glob.glob('results/*.json'):
    with open(f) as fh:
        results['tests'].append(json.load(fh))
with open('results/aggregated_metrics.json','w') as out:
    json.dump(results,out,indent=2)
print('Results collected to results/aggregated_metrics.json')
PY
