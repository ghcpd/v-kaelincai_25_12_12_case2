"""
Pytest fixtures and test configuration.
"""

import pytest
import json
from pathlib import Path
from src.schemas import StudentInput, RankingRequest
from src.orchestrator import Orchestrator
from src.logging_config import StructuredLogger


@pytest.fixture
def logger():
    """Provide structured logger for tests."""
    test_log = Path("logs/test_audit.jsonl")
    test_log.parent.mkdir(parents=True, exist_ok=True)
    return StructuredLogger(str(test_log))


@pytest.fixture
def orchestrator(logger):
    """Provide orchestrator instance."""
    return Orchestrator(logger=logger, max_retries=3)


@pytest.fixture
def simple_no_ties():
    """Fixture: no ties (baseline case)."""
    return [
        StudentInput(name="Alice", score=100),
        StudentInput(name="Bob", score=85),
        StudentInput(name="Charlie", score=70),
        StudentInput(name="Dave", score=55),
    ]


@pytest.fixture
def two_tied_first():
    """Fixture: two students tied for first."""
    return [
        StudentInput(name="Alice", score=95),
        StudentInput(name="Bob", score=95),
        StudentInput(name="Charlie", score=90),
    ]


@pytest.fixture
def multiple_tied_groups():
    """Fixture: multiple tied groups."""
    return [
        StudentInput(name="A", score=95),
        StudentInput(name="B", score=95),
        StudentInput(name="C", score=85),
        StudentInput(name="D", score=85),
        StudentInput(name="E", score=85),
        StudentInput(name="F", score=80),
    ]


@pytest.fixture
def all_tied():
    """Fixture: all students with same score."""
    return [
        StudentInput(name=f"Student{i}", score=90)
        for i in range(5)
    ]
