"""
Structured logging with JSON output.
Each log entry includes request_id, event_type, metrics, and redacted errors.
"""

import json
import time
from typing import Optional, Dict, Any
from datetime import datetime
from pathlib import Path


class StructuredLogger:
    """Emit structured logs to file and stdout."""
    
    def __init__(self, log_file: str = "logs/audit.jsonl"):
        self.log_file = Path(log_file)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
    
    def log_event(
        self,
        event_type: str,
        request_id: str,
        status: str = "START",
        action: str = "",
        details: Optional[Dict[str, Any]] = None,
        error: Optional[Exception] = None,
    ):
        """Log structured event."""
        log_entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": "ERROR" if error else "INFO",
            "request_id": request_id,
            "event_type": event_type,
            "action": action,
            "status": status,
            "metrics": details or {},
        }
        
        if error:
            log_entry["error"] = {
                "message": "[REDACTED for security]",
                "type": type(error).__name__,
            }
        
        # Write to log file
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_entry) + "\n")
        except Exception:
            pass  # Silently fail to not break processing
    
    def read_audit_log(self, limit: int = 100) -> list:
        """Read recent log entries."""
        if not self.log_file.exists():
            return []
        
        try:
            with open(self.log_file, "r", encoding="utf-8") as f:
                lines = f.readlines()
            
            return [json.loads(line) for line in lines[-limit:] if line.strip()]
        except Exception:
            return []
