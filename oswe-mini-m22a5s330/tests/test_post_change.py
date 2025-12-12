import json
import os
import sys
import time
# make project importable in test runner
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from src.appointments import AppointmentService, CircuitOpenError
from mocks.calendar import MockCalendarClient


def run_case(case):
    behavior = case.get('behavior', {})
    mock = MockCalendarClient(behavior=behavior)
    svc = AppointmentService(calendar_client=mock)
    req = case['payload']
    request_id = case['request_id']
    out = {'name': case['name'], 'request_id': request_id}
    try:
        res = svc.create_appointment(request_id, req)
        out['result'] = res
        out['outbox'] = svc.outbox.copy()
        out['reconcile'] = svc.reconcile()
        out['logs'] = open('logs/log_post.txt').read()[-2000:]
    except CircuitOpenError as ce:
        out['error'] = 'circuit_open'
    except Exception as e:
        out['error'] = str(e)
    with open(f'results/{request_id}.json','w') as fh:
        json.dump(out, fh, default=str, indent=2)
    return out


def test_all_cases():
    with open('data/test_data.json') as fh:
        cases = json.load(fh)
    results = []
    for c in cases:
        r = run_case(c)
        results.append(r)
    # idempotency test: call r4 twice
    c = [c for c in cases if c['request_id']=='r4'][0]
    behavior = c.get('behavior', {})
    mock = MockCalendarClient(behavior=behavior)
    svc = AppointmentService(calendar_client=mock)
    first = svc.create_appointment('r4', c['payload'])
    second = svc.create_appointment('r4', c['payload'])
    assert first == second, 'idempotency failed'
    assert len(svc.outbox) == 1, 'duplicate outbox entries'

    # retry then success should have retries >0
    r2 = [r for r in results if r['request_id']=='r2'][0]
    assert r2['result']['retries'] >= 1

    # timeout-then-open-circuit should lead to circuit open on repeated failures
    r3 = [r for r in results if r['request_id']=='r3'][0]
    assert r3['result']['status'] == 'failed'

    # compensation scenario: status failing
    r5 = [r for r in results if r['request_id']=='r5'][0]
    assert r5['result']['status'] == 'failed'

    # write aggregated results
    with open('results/results_post.json','w') as fh:
        json.dump(results,fh,indent=2)

    # simple pass/fail metric
    passes = 5 - sum(1 for r in results if r.get('result',{}).get('status')=='failed')
    metrics = {'total': len(results), 'passes': passes}
    with open('results/metrics.json','w') as fh:
        json.dump(metrics, fh, indent=2)

    assert passes >= 2
