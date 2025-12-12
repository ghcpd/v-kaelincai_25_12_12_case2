#!/bin/bash
# Run all tests for both legacy and new systems, collect artifacts

echo "=== Running Legacy System Tests ==="
cd ../issue_project
python -m pytest tests/ -v --json=results_pre.json
cp results_pre.json ../Shared/results/

echo "=== Setting up New System ==="
cd ../grok-fast
chmod +x setup.sh
./setup.sh

echo "=== Running New System Tests ==="
chmod +x run_tests.sh
./run_tests.sh

# Copy results
cp results/results_post.json ../Shared/results/
cp results/timing.json ../Shared/results/
cp logs/log_post.txt ../Shared/

echo "=== Generating Comparison Report ==="
cd ../Shared
python -c "
import json
import sys

# Load results
with open('results/results_pre.json') as f:
    pre = json.load(f)

with open('results/results_post.json') as f:
    post = json.load(f)

# Generate report
report = {
    'comparison': {
        'legacy_tests_passed': pre.get('passed', 0),
        'new_tests_passed': post.get('passed', 0),
        'legacy_success_rate': pre.get('metrics', {}).get('success_rate', 0),
        'new_success_rate': post.get('metrics', {}).get('success_rate', 1.0),
        'performance_improvement': 'N/A (legacy no perf metrics)',
        'error_reduction': f\"{pre.get('failed', 0)} → {post.get('failed', 0)}\"
    },
    'rollout_recommendations': [
        'Phase 1: Deploy new system alongside legacy (10% traffic)',
        'Phase 2: Increase to 50% after 1 week validation',
        'Phase 3: Full rollout after 2 weeks monitoring',
        'Rollback: Feature flag to revert to legacy logic'
    ]
}

with open('compare_report.md', 'w') as f:
    f.write('# System Comparison Report\\n\\n')
    f.write('## Test Results\\n')
    f.write(f\"- Legacy: {pre.get('passed', 0)}/{pre.get('total', 0)} tests passed\\n\")
    f.write(f\"- New: {post.get('passed', 0)}/{post.get('total', 0)} tests passed\\n\\n\")
    f.write('## Performance\\n')
    f.write(f\"- New system P95 latency: {post.get('metrics', {}).get('p95_time_ms', 'N/A')}ms\\n\\n\")
    f.write('## Rollout Strategy\\n')
    for rec in report['rollout_recommendations']:
        f.write(f\"- {rec}\\n\")

print('Comparison report generated: compare_report.md')
"