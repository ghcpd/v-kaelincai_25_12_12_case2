"""
Integration tests: input validation.
"""

import pytest
from src.schemas import RankingRequest, StudentInput, StatusCode


class TestInputValidation:
    """Input validation and constraint checking."""
    
    def test_empty_name_rejected(self):
        """Test: Empty student name rejected."""
        students = [StudentInput(name="", score=90)]
        request = RankingRequest(students=students)
        
        errors = request.validate()
        assert len(errors) > 0
        assert any("name" in e.lower() for e in errors)
    
    def test_name_exceeds_max_length(self):
        """Test: Name exceeding 200 chars rejected."""
        long_name = "A" * 201
        students = [StudentInput(name=long_name, score=90)]
        request = RankingRequest(students=students)
        
        errors = request.validate()
        assert len(errors) > 0
    
    def test_score_out_of_range(self):
        """Test: Score outside [0, 100] rejected."""
        invalid_scores = [-1, 101, 150]
        
        for score in invalid_scores:
            students = [StudentInput(name="Alice", score=score)]
            request = RankingRequest(students=students)
            
            errors = request.validate()
            assert len(errors) > 0
    
    def test_duplicate_student_names_rejected(self):
        """Test: Duplicate student names rejected."""
        students = [
            StudentInput(name="Alice", score=90),
            StudentInput(name="Alice", score=85),
        ]
        request = RankingRequest(students=students)
        
        errors = request.validate()
        assert len(errors) > 0
        assert any("duplicate" in e.lower() for e in errors)
    
    def test_empty_students_list_rejected(self):
        """Test: Empty students list rejected."""
        request = RankingRequest(students=[])
        
        errors = request.validate()
        assert len(errors) > 0
    
    def test_valid_request_passes(self):
        """Test: Valid request passes all checks."""
        students = [
            StudentInput(name="Alice", score=95.5),
            StudentInput(name="Bob", score=85.0),
            StudentInput(name="Charlie", score=0),
            StudentInput(name="Dave", score=100),
        ]
        request = RankingRequest(students=students)
        
        errors = request.validate()
        assert len(errors) == 0
