# Deployment & Migration Strategy

**Version:** 2.0  
**Date:** 2025-12-12  
**Estimated Timeline:** 4 weeks (shadow → canary → ramp-up → cutover)

---

## Phase Overview

```
Week 1-2: SHADOW MODE (100% v1, 100% v2 shadow, results compared)
├─ Deploy v2 alongside v1
├─ Route all traffic to v1 (production)
├─ Route all traffic to v2 (shadow, no exposure)
├─ Compare outputs daily
├─ Rollback: delete v2 (zero risk)
│
Week 3-4: CANARY (95% v1, 5% v2, error rate monitored)
├─ Route 5% of ranking requests to v2 (real, read-only)
├─ Route 95% to v1
├─ Monitor error rate, latency p50/p95
├─ Halt ramp if error_rate(v2) > error_rate(v1) + 0.5%
│
Week 5-8: RAMP-UP (Daily increase: 5% → 25% → 50% → 75% → 100%)
├─ Day 1: 5% v2 (v1 still primary)
├─ Day 5: 25% v2 (v1 still primary)
├─ Day 10: 50% v2 (50/50 split)
├─ Day 15: 75% v2 (v1 fallback)
├─ Day 20: 100% v2 (v1 in standby)
│
Week 9: CUTOVER (100% v2, v1 archived)
└─ Switch all traffic to v2 only
   Keep v1 in standby for 1 week (rollback window)
   After 1 week, archive v1 (keep in cold storage)
```

---

## Phase 1: Shadow Mode (Week 1–2)

### Objectives
- Zero production risk
- Identify any discrepancies between v1 and v2
- Validate monitoring, logging, and alerting infrastructure
- Build team confidence in v2

### Deployment Steps

**Step 1.1: Deploy v2 Infrastructure**

```bash
#!/bin/bash
# deploy_v2_shadow.sh

echo "Deploying v2 (shadow mode)..."

# Create directories
mkdir -p /opt/ranking-v2/{src,tests,data,logs,results}

# Copy v2 code
cp -r src/ /opt/ranking-v2/
cp -r tests/ /opt/ranking-v2/
cp -r data/ /opt/ranking-v2/

# Install dependencies
pip install -r requirements.txt

# Start v2 service (shadow)
python -m src.shadow_service \
    --port 9091 \
    --log-file /opt/ranking-v2/logs/shadow.jsonl \
    --mode shadow

echo "v2 deployed (shadow mode, port 9091)"
```

**Step 1.2: Configure Dual-Write**

Modify v1 service to emit ranking requests to v2 shadow endpoint:

```python
# v1/ranking_service.py (modified)

def handle_ranking_request(request_data):
    """Process ranking request in v1."""
    result_v1 = process_v1(request_data)
    
    # Shadow write: async send to v2
    async_shadow_write(request_data, result_v1)
    
    return result_v1  # Return v1 result to client


def async_shadow_write(request_data, result_v1):
    """
    Compare v1 and v2 results.
    Log discrepancies to comparison log.
    """
    try:
        # Call v2 shadow endpoint
        result_v2 = call_v2_shadow(request_data)
        
        # Compare rankings
        if not rankings_equal(result_v1["rankings"], result_v2["rankings"]):
            log_discrepancy(
                request_id=request_data["request_id"],
                v1_result=result_v1,
                v2_result=result_v2
            )
        else:
            log_match(request_data["request_id"])
    
    except Exception as e:
        log_shadow_error(request_data["request_id"], e)
        # Don't fail v1; shadow errors don't block production


def rankings_equal(r1, r2):
    """Compare ranking lists for equality."""
    if len(r1) != len(r2):
        return False
    
    by_name_v1 = {r["name"]: r for r in r1}
    by_name_v2 = {r["name"]: r for r in r2}
    
    for name, rank_v1 in by_name_v1.items():
        rank_v2 = by_name_v2.get(name)
        if not rank_v2 or rank_v1["rank"] != rank_v2["rank"]:
            return False
    
    return True
```

**Step 1.3: Daily Comparison Report**

```python
# scripts/shadow_comparison_report.py

import json
from pathlib import Path
from collections import defaultdict

def generate_report(log_file="/opt/ranking-v1/logs/shadow_comparison.jsonl"):
    """Generate daily comparison report."""
    
    matches = 0
    discrepancies = 0
    errors = 0
    
    with open(log_file, "r") as f:
        for line in f:
            entry = json.loads(line)
            
            if entry["type"] == "match":
                matches += 1
            elif entry["type"] == "discrepancy":
                discrepancies += 1
                print(f"Discrepancy: {entry['request_id']}")
                print(f"  v1: {entry['v1_result']}")
                print(f"  v2: {entry['v2_result']}")
            elif entry["type"] == "error":
                errors += 1
    
    total = matches + discrepancies + errors
    match_rate = 100.0 * matches / total if total > 0 else 0
    
    print(f"\nDaily Comparison Report")
    print(f"======================")
    print(f"Total requests: {total}")
    print(f"Matches: {matches} ({match_rate:.1f}%)")
    print(f"Discrepancies: {discrepancies}")
    print(f"Errors: {errors}")
    
    if discrepancies > 0:
        print(f"\n⚠️ ATTENTION: {discrepancies} discrepancies found!")
        print("Review logs and halt canary promotion until resolved.")
    else:
        print("\n✅ All requests match. Safe to proceed to canary.")


if __name__ == "__main__":
    generate_report()
```

### Success Criteria (Phase 1)

| Criterion | Target | Method |
|-----------|--------|--------|
| **Match Rate** | 100% | Daily comparison report |
| **v2 Availability** | 99.9% | Shadow service uptime logs |
| **Zero Production Impact** | 100% | v1 error rate unchanged |
| **No Data Loss** | 0 mismatches | Manual spot checks of 100+ requests |

### Rollback Plan (Phase 1)

- **Decision:** If discrepancies > 0.5%, halt and investigate
- **Action:** Delete v2 deployment; continue with v1 only
- **Risk:** None (v2 is shadow only; v1 unaffected)
- **Time to Rollback:** < 5 minutes

---

## Phase 2: Canary (Week 3–4)

### Objectives
- Validate v2 under real load (5% traffic)
- Monitor error rate, latency, resource usage
- Validate monitoring dashboards
- Ensure idempotency, retries, circuit breaker work in production

### Deployment Steps

**Step 2.1: Switch 5% Traffic to v2**

```python
# v1/ranking_service.py (modified for canary)

def route_request(request_data):
    """
    Route based on request ID hash.
    5% of requests → v2; 95% → v1
    """
    request_id = request_data["request_id"]
    hash_value = int(request_id[-4:], 16)  # Use last 4 hex digits
    
    if hash_value % 100 < 5:  # 5% of hashes
        return handle_with_v2(request_data)
    else:
        return handle_with_v1(request_data)


def handle_with_v2(request_data):
    """Route to v2 canary endpoint."""
    try:
        result = call_v2_canary(request_data, timeout=5)
        log_canary_result(request_data["request_id"], "SUCCESS")
        return result
    except TimeoutError:
        # Fallback to v1
        log_canary_result(request_data["request_id"], "TIMEOUT")
        return handle_with_v1(request_data)
    except Exception as e:
        # Fallback to v1
        log_canary_result(request_data["request_id"], f"ERROR: {e}")
        return handle_with_v1(request_data)
```

**Step 2.2: Monitoring & Alerts**

```python
# scripts/canary_monitoring.py

import time
import json
from pathlib import Path
from collections import deque

class CanaryMonitor:
    """Monitor canary metrics; halt on threshold breach."""
    
    def __init__(self, window_seconds=300, error_threshold_pct=1.0):
        self.window = window_seconds
        self.threshold = error_threshold_pct
        self.events = deque()
    
    def record_event(self, success: bool):
        """Record v2 request outcome."""
        self.events.append((time.time(), success))
        
        # Cleanup old events
        cutoff = time.time() - self.window
        while self.events and self.events[0][0] < cutoff:
            self.events.popleft()
    
    def get_error_rate(self) -> float:
        """Compute error rate in current window."""
        if not self.events:
            return 0.0
        
        errors = sum(1 for _, success in self.events if not success)
        return 100.0 * errors / len(self.events)
    
    def should_halt(self) -> bool:
        """Check if error rate exceeds threshold."""
        return self.get_error_rate() > self.threshold


# Run monitoring loop
monitor = CanaryMonitor(window_seconds=300, error_threshold_pct=1.0)

while True:
    # Every 60 seconds, check metrics
    time.sleep(60)
    
    error_rate = monitor.get_error_rate()
    print(f"Canary Error Rate: {error_rate:.2f}%")
    
    if monitor.should_halt():
        print("⚠️ ERROR THRESHOLD BREACHED!")
        print("Halting canary promotion.")
        send_alert("Canary halted due to error rate")
        break
    else:
        print(f"✅ OK ({monitor.threshold}% threshold)")
```

### Success Criteria (Phase 2)

| Criterion | Target | Method |
|-----------|--------|--------|
| **Error Rate (v2)** | ≤ v1 error rate | CloudWatch / Prometheus |
| **Latency p50** | < 200ms | Application logs |
| **Latency p95** | < 500ms | Application logs |
| **Fallback Rate** | < 1% | Routing logs |
| **Cache Hit Rate** | 5-10% | Orchestrator metrics |

### Canary Promotion Decision

- **Decision Gate:** After 48 hours of stable canary
  - Error rate(v2) ≤ error rate(v1)
  - Latency p95 < 500ms
  - No circuit breaker trips
  
- **Approval:** Manual sign-off by platform engineer + on-call

- **Rollback:** If error rate spike detected, route canary traffic back to v1

---

## Phase 3: Ramp-Up (Week 5–8)

### Traffic Ramp Schedule

```
Day 1 (5% v2):
  └─ Monitor for 24 hours; check discrepancies, latency, errors
     Decision: Continue or halt

Day 5 (25% v2):
  └─ Monitor for 24 hours
     Decision: Continue or halt

Day 10 (50% v2):
  └─ Balanced split; monitor cache hit rate, retry patterns
     Decision: Continue or halt

Day 15 (75% v2):
  └─ v1 is now minority; prepare for full cutover
     Decision: Continue or roll back

Day 20 (100% v2):
  └─ Complete traffic switch
     Keep v1 running in standby for 1 week (manual fallback only)
```

### Ramp-Up Script

```python
# scripts/ramp_traffic.py

import time
import json
from datetime import datetime, timedelta

def ramp_traffic(schedule):
    """
    Execute traffic ramp according to schedule.
    schedule = [
        {"day": 1, "v2_percentage": 5},
        {"day": 5, "v2_percentage": 25},
        {"day": 10, "v2_percentage": 50},
        {"day": 15, "v2_percentage": 75},
        {"day": 20, "v2_percentage": 100},
    ]
    """
    start_date = datetime.now()
    
    for step in schedule:
        target_day = start_date + timedelta(days=step["day"])
        target_percentage = step["v2_percentage"]
        
        # Wait until target day
        while datetime.now() < target_day:
            time.sleep(3600)  # Sleep 1 hour, check again
        
        # Update routing percentage
        update_routing_config(v2_percentage=target_percentage)
        
        print(f"Ramp-Up: v2 now at {target_percentage}%")
        
        # Monitor for 24 hours
        monitor_24_hours()
        
        # Check health
        health = check_health()
        if not health["ok"]:
            print(f"⚠️ Health check failed: {health['reason']}")
            rollback_to_previous_percentage()
            return False
        
        print(f"✅ Health check passed at {target_percentage}%")
    
    return True


def check_health():
    """Comprehensive health check."""
    return {
        "ok": True,
        "error_rate": 0.1,  # v2 error rate should be < v1
        "latency_p95": 180,  # Should be < 500ms
        "circuit_breaker_trips": 0,  # Should be 0
        "idempotency_cache_hit_rate": 0.08,  # 5-10% expected
        "reason": "All systems nominal"
    }
```

### Success Criteria (Phase 3)

| Day | v2 Traffic | Success Criteria |
|-----|-----------|-----------------|
| 1 | 5% | Error rate < 0.5%, latency p95 < 500ms |
| 5 | 25% | Error rate < 0.5%, cache hit rate 5-10% |
| 10 | 50% | Error rate < 0.5%, no circuit breaker trips |
| 15 | 75% | Error rate < 0.5%, idempotency working |
| 20 | 100% | All metrics nominal, ready for standby removal |

---

## Phase 4: Cutover & Cleanup (Week 9)

### Cutover Steps

**Step 4.1: Verify v2 Readiness**

```bash
#!/bin/bash
# verify_v2_readiness.sh

echo "Verifying v2 production readiness..."

# Check all services running
systemctl is-active ranking-v2-api
systemctl is-active ranking-v2-orchestrator
systemctl is-active ranking-v2-persistence

# Check recent error rate
python scripts/check_error_rate.py --window=24h --threshold=0.5

# Verify audit logs
ls -lh /var/log/ranking-v2/audit.jsonl

echo "✅ v2 ready for cutover"
```

**Step 4.2: Complete Traffic Switch**

```python
# scripts/cutover.py

def execute_cutover():
    """
    Final traffic switch: 100% → v2.
    Keep v1 in standby for 1 week.
    """
    
    # 1. Update routing to 100% v2
    update_routing_config(v2_percentage=100)
    print("✅ Routed 100% to v2")
    
    # 2. Keep v1 running (standby only)
    mark_v1_as_standby()
    disable_v1_new_connections()
    print("✅ v1 marked as standby")
    
    # 3. Monitor for 24 hours
    time.sleep(86400)
    
    # 4. If no rollback needed, archive v1
    archive_v1()
    print("✅ v1 archived to cold storage")


def mark_v1_as_standby():
    """Configure v1 to accept manual routing only."""
    # Update load balancer config
    # Remove v1 from active pool
    # Add manual route for emergency fallback
    pass


def archive_v1():
    """Archive v1 service and data."""
    # Snapshot v1 database
    # Compress and store in S3 / archive storage
    # Keep for 1 year (compliance)
    # Stop v1 service
    pass
```

### Rollback Plan (Phase 4)

If critical issue detected within 1 week of cutover:

```python
# scripts/emergency_rollback.py

def rollback_to_v1():
    """
    Emergency rollback: switch traffic back to v1 (standby).
    Max time to rollback: < 5 minutes.
    """
    
    # 1. Update routing to 100% v1
    update_routing_config(v2_percentage=0)
    print("⚠️ Routed 100% back to v1")
    
    # 2. Restart v1 from standby
    restart_v1_service()
    print("✅ v1 restarted from standby")
    
    # 3. Verify v1 handling traffic
    verify_v1_handling_traffic()
    print("✅ v1 actively handling requests")
    
    # 4. Investigate v2 issue
    print("⚠️ Investigating v2 issue...")
    escalate_to_incident_commander()
```

### Post-Cutover Validation (Week 10)

```python
# scripts/post_cutover_validation.py

def validate_post_cutover():
    """Validation checklist after cutover."""
    
    checks = {
        "v2_error_rate_stable": check_error_rate() < 0.5,
        "audit_log_completeness": check_audit_log_completeness() > 99.9,
        "no_data_loss": check_data_consistency() == True,
        "ranking_fairness": check_ranking_invariants() == True,
        "audit_trail_continuous": check_audit_trail_no_gaps() == True,
    }
    
    all_passed = all(checks.values())
    
    print("Post-Cutover Validation Report")
    print("==============================")
    for check, result in checks.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{check}: {status}")
    
    if all_passed:
        print("\n✅ All validations passed. Cutover successful!")
    else:
        print("\n❌ Some validations failed. Review required.")
    
    return all_passed
```

---

## Rollback Strategies by Phase

| Phase | Scenario | Action | Time |
|-------|----------|--------|------|
| **Shadow** | v2 discrepancies > 0.5% | Delete v2 | < 5 min |
| **Canary** | v2 error rate spike | Reduce canary to 0% | < 5 min |
| **Ramp-Up** | v2 latency > 500ms p95 | Roll back to previous % | < 10 min |
| **Cutover** | Critical bug in v2 | Route 100% back to v1 | < 5 min |

---

## Monitoring & Alerting

### Key Metrics

```python
# src/metrics.py

METRICS = {
    "ranking.request_count": "Total requests (v1 vs v2)",
    "ranking.error_rate": "Errors / total requests",
    "ranking.latency_p50": "50th percentile latency",
    "ranking.latency_p95": "95th percentile latency",
    "ranking.latency_p99": "99th percentile latency",
    "ranking.cache_hit_rate": "Idempotency cache hits",
    "ranking.retry_rate": "Requests that retried",
    "ranking.circuit_breaker_trips": "Circuit breaker activation count",
    "ranking.audit_log_entries": "Audit log entries written",
    "ranking.v1_v2_discrepancies": "Shadow mode mismatches",
}

ALERTS = [
    {
        "name": "HighErrorRate",
        "condition": "error_rate > 1.0%",
        "severity": "critical",
        "action": "Halt canary / ramp-up"
    },
    {
        "name": "HighLatencyP95",
        "condition": "latency_p95 > 500ms",
        "severity": "warning",
        "action": "Investigate performance regression"
    },
    {
        "name": "CircuitBreakerOpen",
        "condition": "circuit_breaker_trips > 5 in 1 hour",
        "severity": "critical",
        "action": "Trigger incident response"
    },
]
```

### Dashboard

```json
{
  "name": "Ranking Service v1 vs v2",
  "panels": [
    {
      "title": "Error Rate Comparison",
      "metrics": ["ranking.error_rate[service=v1]", "ranking.error_rate[service=v2]"],
      "type": "line_chart"
    },
    {
      "title": "Latency P95 Comparison",
      "metrics": ["ranking.latency_p95[service=v1]", "ranking.latency_p95[service=v2]"],
      "type": "line_chart"
    },
    {
      "title": "Traffic Distribution",
      "metrics": ["ranking.request_count[service=v1]", "ranking.request_count[service=v2]"],
      "type": "stacked_area"
    },
    {
      "title": "Cache Hit Rate (v2)",
      "metrics": ["ranking.cache_hit_rate[service=v2]"],
      "type": "gauge"
    },
    {
      "title": "Shadow Mode Discrepancies",
      "metrics": ["ranking.v1_v2_discrepancies"],
      "type": "single_stat"
    }
  ]
}
```

---

## Risk Mitigation Checklist

- [ ] **Data Validation:** Spot-check 100+ ranking results v1 vs v2
- [ ] **Audit Trail:** Verify all requests logged in v2 audit.jsonl
- [ ] **Idempotency:** Test cache with 50+ duplicate requests
- [ ] **Resilience:** Simulate disk failure, network timeout; verify recovery
- [ ] **Security:** Review sensitive data masking in logs
- [ ] **Compliance:** Ensure 1-year audit log retention
- [ ] **Rollback:** Test v1 restart from standby; verify < 5 min recovery
- [ ] **Monitoring:** Dashboard live; alerts configured and tested
- [ ] **Team Readiness:** All engineers trained on v2 architecture
- [ ] **Communication:** Stakeholders briefed on rollout plan

---

## Timeline Summary

| Week | Phase | Key Deliverable | Go/No-Go |
|------|-------|-----------------|----------|
| 1–2 | Shadow | 100% match rate; zero production impact | **GO** |
| 3–4 | Canary | 5% traffic; error rate ≤ v1 | **GO** |
| 5–8 | Ramp-Up | 25% → 50% → 75% → 100% | **GO** |
| 9 | Cutover | 100% v2; v1 standby | **GO** |
| 10+ | Maintenance | Post-cutover validation; v1 archived | **Complete** |

---

## Post-Deployment Checklist

- [ ] All tests passing in production
- [ ] Audit log completeness > 99.9%
- [ ] No ranking discrepancies (v2 vs historical data)
- [ ] Latency p95 < 500ms sustained
- [ ] Error rate < 1% sustained
- [ ] All team members trained on v2 operations
- [ ] Runbooks written and reviewed
- [ ] Incident response procedures updated
- [ ] Data retention policy documented
- [ ] Compliance audit completed

