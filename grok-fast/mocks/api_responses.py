"""
Mock API responses for testing different scenarios
"""

from datetime import datetime
from typing import List, Dict, Any
import json

# Mock responses for different states
MOCK_RESPONSES = {
    "immediate_success": {
        "rankings": [
            {
                "id": "550e8400-e29b-41d4-a716-446655440000",
                "name": "Alice",
                "score": 95.0,
                "rank": 1,
                "status": "active",
                "created_at": "2024-12-12T10:00:00Z",
                "updated_at": "2024-12-12T10:00:00Z"
            },
            {
                "id": "550e8400-e29b-41d4-a716-446655440001",
                "name": "Bob",
                "score": 95.0,
                "rank": 1,
                "status": "active",
                "created_at": "2024-12-12T10:00:00Z",
                "updated_at": "2024-12-12T10:00:00Z"
            },
            {
                "id": "550e8400-e29b-41d4-a716-446655440002",
                "name": "Charlie",
                "score": 90.0,
                "rank": 3,
                "status": "active",
                "created_at": "2024-12-12T10:00:00Z",
                "updated_at": "2024-12-12T10:00:00Z"
            }
        ],
        "total_students": 3,
        "calculated_at": "2024-12-12T10:00:00Z"
    },

    "pending_processing": {
        "status": "processing",
        "message": "Ranking calculation in progress",
        "estimated_completion": "2024-12-12T10:00:30Z"
    },

    "delayed_response": {
        "error": "Service temporarily unavailable",
        "retry_after": 30,
        "status_code": 503
    }
}

def get_mock_response(scenario: str) -> Dict[str, Any]:
    """Get mock response for testing"""
    return MOCK_RESPONSES.get(scenario, MOCK_RESPONSES["immediate_success"])

def save_mock_responses():
    """Save mock responses to files for testing"""
    for scenario, response in MOCK_RESPONSES.items():
        with open(f"data/mock_{scenario}.json", "w") as f:
            json.dump(response, f, indent=2, default=str)

if __name__ == "__main__":
    save_mock_responses()
    print("Mock responses saved to data/")