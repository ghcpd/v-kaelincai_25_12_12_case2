"""
Integration tests: idempotency and resilience.
"""

import pytest
import time
from src.schemas import RankingRequest, StatusCode, StudentInput
from src.orchestrator import Orchestrator
from src.logging_config import StructuredLogger


class TestIdempotency:
    """Idempotency tests."""
    
    def test_duplicate_request_uses_cache(self, two_tied_first, orchestrator):
        """Test Case: Idempotency on Duplicate Requests."""
        request = RankingRequest(
            students=two_tied_first,
            idempotency_key="test_idempotency_001"
        )
        
        # First request
        result1 = orchestrator.process(request)
        assert result1.status == StatusCode.SUCCESS
        assert result1.cache_hit == False
        
        # Second request (same idempotency key)
        result2 = orchestrator.process(request)
        assert result2.status == StatusCode.SUCCESS
        assert result2.cache_hit == True
        
        # Results should be identical
        assert result1.request_id == result2.request_id
        assert len(result1.rankings) == len(result2.rankings)
        for r1, r2 in zip(result1.rankings, result2.rankings):
            assert r1.rank == r2.rank
            assert r1.name == r2.name
    
    def test_different_idempotency_key_recalculates(self, two_tied_first, orchestrator):
        """Test Case: Different Idempotency Key Triggers Recalculation."""
        req1 = RankingRequest(students=two_tied_first, idempotency_key="key1")
        req2 = RankingRequest(students=two_tied_first, idempotency_key="key2")
        
        result1 = orchestrator.process(req1)
        assert result1.cache_hit == False
        
        result2 = orchestrator.process(req2)
        assert result2.cache_hit == False
