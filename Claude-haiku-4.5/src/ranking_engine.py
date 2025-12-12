"""
Pure ranking logic. No I/O, no state mutation, no side effects.
Fully testable, reusable, stateless.
"""

from typing import List, Tuple
from src.schemas import RankedStudent, RankingSummary, StudentInput


class RankingEngine:
    """Pure ranking calculation using competition rules."""
    
    @staticmethod
    def calculate_rankings(students: List[StudentInput]) -> Tuple[List[RankedStudent], RankingSummary]:
        """
        Calculate rankings using competition ranking rules.
        
        Rules:
        - Same score → same rank
        - Next rank = count of students ranked + 1
        - All ranks ≥ 1
        
        Args:
            students: List of (name, score) tuples
        
        Returns:
            (ranked_students, summary)
        
        Raises:
            ValueError: If input is invalid
        """
        if not students:
            raise ValueError("students list cannot be empty")
        
        # Sort by score descending
        sorted_students = sorted(students, key=lambda s: s.score, reverse=True)
        
        ranked = []
        current_rank = 1
        
        for i, student in enumerate(sorted_students):
            # If score differs from previous student, update rank
            if i > 0 and sorted_students[i].score < sorted_students[i-1].score:
                # Rank = count of students already ranked + 1
                current_rank = i + 1
            
            ranked_student = RankedStudent(
                rank=current_rank,
                name=student.name,
                score=student.score,
                students_ahead=current_rank - 1,
            )
            ranked.append(ranked_student)
        
        # Compute summary
        summary = RankingEngine._compute_summary(sorted_students, ranked)
        
        return ranked, summary
    
    @staticmethod
    def _compute_summary(sorted_students: List[StudentInput], 
                         ranked: List[RankedStudent]) -> RankingSummary:
        """Compute summary statistics."""
        scores = [s.score for s in sorted_students]
        unique_scores = len(set(scores))
        
        # Count tied groups (groups of students with same rank)
        tied_groups = 0
        prev_rank = None
        for ranked_student in ranked:
            if prev_rank is not None and ranked_student.rank != prev_rank:
                # Check if previous group was a tie (count > 1)
                count_at_prev_rank = sum(1 for r in ranked if r.rank == prev_rank)
                if count_at_prev_rank > 1:
                    tied_groups += 1
            prev_rank = ranked_student.rank
        
        # Check last group
        if ranked and prev_rank is not None:
            count_at_last_rank = sum(1 for r in ranked if r.rank == prev_rank)
            if count_at_last_rank > 1:
                tied_groups += 1
        
        return RankingSummary(
            total_students=len(ranked),
            unique_scores=unique_scores,
            min_score=min(scores),
            max_score=max(scores),
            num_tied_groups=tied_groups,
        )
    
    @staticmethod
    def validate_rankings(ranked: List[RankedStudent]) -> List[str]:
        """
        Validate output invariants.
        Return list of errors (empty = valid).
        """
        errors = []
        
        if not ranked:
            errors.append("ranked list cannot be empty")
            return errors
        
        # Check all ranks ≥ 1
        for r in ranked:
            if r.rank < 1:
                errors.append(f"Invalid rank {r.rank} < 1")
        
        # Check students_ahead = rank - 1
        for r in ranked:
            if r.students_ahead != r.rank - 1:
                errors.append(
                    f"Student {r.name}: students_ahead ({r.students_ahead}) "
                    f"!= rank - 1 ({r.rank - 1})"
                )
        
        # Check all same-score students have same rank
        score_to_ranks = {}
        for r in ranked:
            if r.score not in score_to_ranks:
                score_to_ranks[r.score] = []
            score_to_ranks[r.score].append(r.rank)
        
        for score, ranks in score_to_ranks.items():
            unique_ranks = set(ranks)
            if len(unique_ranks) > 1:
                errors.append(
                    f"Students with score {score} have different ranks: {unique_ranks}"
                )
        
        # Check ranks are monotonic (with ties allowed)
        prev_rank = None
        prev_count = 0
        for r in ranked:
            if prev_rank is None:
                prev_rank = r.rank
                prev_count = 1
            elif r.rank == prev_rank:
                prev_count += 1
            else:
                # New rank group
                expected_next_rank = prev_rank + prev_count
                if r.rank != expected_next_rank:
                    errors.append(
                        f"Rank gap detected: after rank {prev_rank} "
                        f"(count={prev_count}), expected rank {expected_next_rank}, got {r.rank}"
                    )
                prev_rank = r.rank
                prev_count = 1
        
        return errors
