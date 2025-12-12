#!/usr/bin/env bash
set -e
# Run prototype tests and collect artifacts
./run_tests.sh
ls -la results
ls -la logs
echo "Artifacts in results/ and logs/"
