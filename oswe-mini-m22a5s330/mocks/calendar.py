"""MockCalendarClient simulates external calendar service with configurable failures/delays"""
import time

class MockCalendarClient:
    def __init__(self, behavior=None):
        # behavior: dict mapping request_id to list of responses: 'ok', 'timeout', 'error', 'delay'
        self.behavior = behavior or {}
        self.calls = {}

    def schedule(self, payload, timeout=1):
        request_id = payload.get('request_id')
        self.calls[request_id] = self.calls.get(request_id, 0) + 1
        mode_list = self.behavior.get(request_id, ['ok'])
        # cycle through behaviors
        mode = mode_list[min(self.calls[request_id]-1, len(mode_list)-1)]
        if mode == 'ok':
            return {'calendar_id': 'cal-' + request_id}
        if mode == 'timeout':
            time.sleep(timeout + 0.1)
            raise TimeoutError('calendar timeout')
        if mode == 'error':
            raise Exception('calendar error')
        if mode == 'delay':
            time.sleep(0.01)
            return {'calendar_id': 'cal-' + request_id}
        # default
        raise Exception('unknown-mode')

    def cancel(self, calendar_id):
        # succeed unless special flag
        if calendar_id and str(calendar_id).startswith('fail-cancel'):
            raise Exception('cancel-failed')
        return {'status': 'cancelled'}
