from typing import List, Dict, Tuple


class Student:
    def __init__(self, name: str, score: float):
        self.name = name
        self.score = score
        self.rank = None

    def to_dict(self):
        return {"name": self.name, "score": self.score, "rank": self.rank}


def competition_ranking(students: List[Student]) -> List[Student]:
    """
    Compute standard competition ranking ("1224" style): equal scores share a rank, and the rank of the next student is the position index + 1.

    Example: scores [95,95,85] -> ranks [1,1,3]
    """
    # Sort students descending by score
    sorted_students = sorted(students, key=lambda s: s.score, reverse=True)

    prev_score = None
    prev_rank = 0
    for idx, s in enumerate(sorted_students, start=1):
        if prev_score is None or s.score != prev_score:
            # New score, rank equals current index
            s.rank = idx
            prev_rank = idx
            prev_score = s.score
        else:
            # Same score as previous, share the prev_rank
            s.rank = prev_rank

    return sorted_students


def build_ranking_from_payload(payload: List[Dict]) -> List[Dict]:
    students = [Student(item['name'], float(item['score'])) for item in payload]
    ranked = competition_ranking(students)
    return [s.to_dict() for s in ranked]
