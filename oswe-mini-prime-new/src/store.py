from typing import Dict, List, Any
import time


class InMemoryStore:
    def __init__(self):
        self.meta: Dict[str, Any] = {}
        self.students: List[Dict] = []
        self.outbox: List[Dict] = []

    def write_students(self, students: List[Dict]):
        """Write students snapshots into student's table and create outbox entry."""
        timestamp = time.time()
        for s in students:
            entry = {"name": s['name'], "score": s['score'], "created_at": timestamp}
            self.students.append(entry)
        self.outbox.append({"type": "students_write", "payload": students, "timestamp": timestamp})

    def clear(self):
        self.students = []
        self.outbox = []
        self.meta = {}

    def get_state(self):
        return {"students": list(self.students), "outbox": list(self.outbox), "meta": dict(self.meta)}


store = InMemoryStore()
