#!/bin/bash
# Run all tests for the Greenfield Ranking System

echo "Running unit tests..."
pytest tests/ -v --tb=short

echo "Running integration tests..."
pytest tests/test_integration.py -v --tb=short

echo "Generating test report..."
pytest tests/ --html=results/test_report.html --self-contained-html

echo "Tests complete. Check results/test_report.html"