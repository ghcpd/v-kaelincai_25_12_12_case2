"""AppointmentService: minimal runtime demonstrating idempotency, retry/backoff, timeout, circuit breaker and SAGA/outbox compensation."""
import time
import uuid
import logging

logger = logging.getLogger('appointment')
logger.setLevel(logging.DEBUG)
handler = logging.FileHandler('logs/log_post.txt')
formatter = logging.Formatter('%(asctime)s %(levelname)s %(request_id)s %(message)s')
handler.setFormatter(formatter)
logger.addHandler(handler)

class CircuitOpenError(Exception):
    pass

class AppointmentService:
    def __init__(self, calendar_client, storage=None, outbox=None, max_retries=3, timeout_sec=1):
        self.calendar = calendar_client
        self.storage = storage or {}  # idempotency: request_id -> result
        self.outbox = outbox or []
        self.max_retries = max_retries
        self.timeout_sec = timeout_sec
        self.failures = 0
        self.circuit_open = False
        self.circuit_threshold = 3

    def _log(self, level, msg, request_id=None, **kwargs):
        extra = {'request_id': request_id or '-'}
        logger.log(level, msg, extra=extra)

    def create_appointment(self, request_id, payload):
        if request_id in self.storage:
            self._log(logging.INFO, 'idempotent-hit', request_id)
            return self.storage[request_id]

        if self.circuit_open:
            self._log(logging.WARNING, 'circuit-open', request_id)
            raise CircuitOpenError('circuit is open')

        appointment_id = str(uuid.uuid4())
        record = {'id': appointment_id, 'status': 'pending', 'payload': payload, 'retries': 0}
        self.storage[request_id] = record

        # attempt to write to external calendar with retry/backoff
        attempt = 0
        while attempt <= self.max_retries:
            try:
                self._log(logging.INFO, f'calendar-call attempt={attempt}', request_id)
                res = self.calendar.schedule(payload, timeout=self.timeout_sec)
                # success
                record['status'] = 'confirmed'
                record['calendar_id'] = res.get('calendar_id')
                self.outbox.append({'event': 'appointment_created', 'id': appointment_id, 'payload': payload})
                self.failures = 0
                self._log(logging.INFO, 'created', request_id)
                return record
            except Exception as e:
                self._log(logging.WARNING, f'calendar-fail attempt={attempt} err={e}', request_id)
                attempt += 1
                record['retries'] = attempt
                time.sleep(0.01 * attempt)
        # all retries failed -> open circuit and compensate
        self.failures += 1
        if self.failures >= self.circuit_threshold:
            self.circuit_open = True
            self._log(logging.WARNING, 'circuit-opened', request_id)
        record['status'] = 'failed'
        # saga compensation (best-effort cancel if partial)
        try:
            self.calendar.cancel(appointment_id)
            self._log(logging.INFO, 'compensated', request_id)
        except Exception:
            self._log(logging.ERROR, 'compensation-failed', request_id)
        return record

    def cancel_appointment(self, request_id):
        rec = self.storage.get(request_id)
        if not rec:
            self._log(logging.INFO, 'cancel-missing', request_id)
            return None
        # attempt calendar cancel
        try:
            self.calendar.cancel(rec.get('calendar_id') or rec['id'])
            rec['status'] = 'cancelled'
            self.outbox.append({'event': 'appointment_cancelled', 'id': rec['id']})
            self._log(logging.INFO, 'cancelled', request_id)
            return rec
        except Exception as e:
            self._log(logging.ERROR, f'cancel-failed err={e}', request_id)
            return None

    def reconcile(self):
        """Checks storage vs outbox and returns list of divergences for audit."""
        divergences = []
        created_ids = {e['id'] for e in self.outbox if e['event'] == 'appointment_created'}
        for req_id, rec in self.storage.items():
            if rec['status'] == 'confirmed' and rec['id'] not in created_ids:
                divergences.append({'request_id': req_id, 'reason': 'missing-outbox'})
        return divergences
