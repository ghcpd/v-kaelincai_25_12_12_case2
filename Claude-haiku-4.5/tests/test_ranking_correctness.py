"""
Integration tests: ranking correctness.
Focus on tie-handling and competition ranking rules.
"""

import pytest
from src.schemas import RankingRequest, StatusCode, StudentInput
from src.ranking_engine import RankingEngine


class TestRankingCorrectness:
    """Core ranking algorithm tests."""
    
    def test_no_ties_baseline(self, simple_no_ties):
        """Test Case 1: No Ties (Baseline)."""
        ranked, summary = RankingEngine.calculate_rankings(simple_no_ties)
        
        assert len(ranked) == 4
        assert ranked[0].rank == 1 and ranked[0].score == 100
        assert ranked[1].rank == 2 and ranked[1].score == 85
        assert ranked[2].rank == 3 and ranked[2].score == 70
        assert ranked[3].rank == 4 and ranked[3].score == 55
        assert summary.total_students == 4
        assert summary.unique_scores == 4
        assert summary.num_tied_groups == 0
    
    def test_two_tied_first_place(self, two_tied_first, orchestrator):
        """Test Case 2: Two Students Tied for First Place."""
        request = RankingRequest(students=two_tied_first)
        result = orchestrator.process(request)
        
        assert result.status == StatusCode.SUCCESS
        assert len(result.rankings) == 3
        
        alice = [r for r in result.rankings if r.name == "Alice"][0]
        bob = [r for r in result.rankings if r.name == "Bob"][0]
        charlie = [r for r in result.rankings if r.name == "Charlie"][0]
        
        assert alice.rank == 1
        assert bob.rank == 1
        assert charlie.rank == 3  # Rank = 2 students ahead + 1 = 3 (competition ranking)
        assert result.summary.unique_scores == 2
        assert result.summary.num_tied_groups == 1
    
    def test_multiple_tied_groups(self, multiple_tied_groups, orchestrator):
        """Test Case 3: Multiple Tied Groups."""
        request = RankingRequest(students=multiple_tied_groups)
        result = orchestrator.process(request)
        
        assert result.status == StatusCode.SUCCESS
        assert len(result.rankings) == 6
        
        by_name = {r.name: r for r in result.rankings}
        
        assert by_name["A"].rank == 1
        assert by_name["B"].rank == 1
        assert by_name["C"].rank == 3
        assert by_name["D"].rank == 3
        assert by_name["E"].rank == 3
        assert by_name["F"].rank == 6
        
        assert result.summary.unique_scores == 3
        assert result.summary.num_tied_groups == 2
    
    def test_all_same_score(self, all_tied, orchestrator):
        """Test Case 4: All Students Same Score."""
        request = RankingRequest(students=all_tied)
        result = orchestrator.process(request)
        
        assert result.status == StatusCode.SUCCESS
        assert len(result.rankings) == 5
        
        for r in result.rankings:
            assert r.rank == 1
        
        assert result.summary.unique_scores == 1
        assert result.summary.num_tied_groups == 1
    
    def test_students_ahead_field(self, two_tied_first, orchestrator):
        """Test Case 5: Verify students_ahead Field."""
        request = RankingRequest(students=two_tied_first)
        result = orchestrator.process(request)
        
        assert result.status == StatusCode.SUCCESS
        
        for ranked in result.rankings:
            expected_ahead = ranked.rank - 1
            assert ranked.students_ahead == expected_ahead


class TestEdgeCases:
    """Edge cases and boundary conditions."""
    
    def test_single_student(self):
        """Edge: single student."""
        students = [StudentInput(name="Alice", score=90)]
        ranked, summary = RankingEngine.calculate_rankings(students)
        
        assert len(ranked) == 1
        assert ranked[0].rank == 1
        assert ranked[0].students_ahead == 0
    
    def test_decimal_scores(self):
        """Edge: decimal scores."""
        students = [
            StudentInput(name="Alice", score=95.5),
            StudentInput(name="Bob", score=95.5),
            StudentInput(name="Charlie", score=95.49),
        ]
        ranked, summary = RankingEngine.calculate_rankings(students)
        
        assert ranked[0].rank == 1 and ranked[0].score == 95.5
        assert ranked[1].rank == 1 and ranked[1].score == 95.5
        assert ranked[2].rank == 3 and ranked[2].score == 95.49
    
    def test_extreme_scores(self):
        """Edge: boundary scores."""
        students = [
            StudentInput(name="Perfect", score=100),
            StudentInput(name="Failing", score=0),
        ]
        ranked, summary = RankingEngine.calculate_rankings(students)
        
        assert ranked[0].score == 100 and ranked[0].rank == 1
        assert ranked[1].score == 0 and ranked[1].rank == 2
