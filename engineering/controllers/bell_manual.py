"""One site-wide server timer and admission guard for every manual Bell action."""
import json
import math
import os
import socket
from contextlib import contextmanager
from functools import wraps
from uuid import uuid4

import frappe
from redis.exceptions import LockError
from frappe.utils.background_jobs import get_job_status
from engineering.controllers.bell_client import BellRequestBlocked, fleet_retry_at

SETTINGS = 'API Bell Settings'
STATE = 'bell_manual_buttons'
COOLDOWN = 300
SCHEDULER_LOCKS = ('bell_additional_telemetry_scheduler', 'bell_fault_codes_scheduler')


def _now():
    seconds, micros = frappe.cache.time()
    return seconds + micros / 1_000_000


def _read():
    value = frappe.cache.get(frappe.cache.make_key(STATE))
    return json.loads(value) if value else {}


def _write(state):
    # Raw Redis commands fail closed; cache.set_value suppresses connection errors.
    frappe.cache.set(frappe.cache.make_key(STATE), json.dumps(state), ex=86400)


def _clean(state, now):
    if state.get('token'):
        if state.get('job_id'):
            job_status = get_job_status(state['job_id'])
            value = getattr(job_status, 'value', job_status)
            active = value in ('queued', 'started', 'deferred', 'scheduled')
            # enqueue_after_commit leaves a short reservation-to-queue gap.
            active |= value is None and now-state['started_at'] < 30
        else:
            active = now < state['active_until']
            if active and state.get('host') == socket.gethostname():
                try:
                    os.kill(state['pid'], 0)
                except ProcessLookupError:
                    active = False
                except PermissionError:
                    pass
        if not active:
            state['token'] = None
    return state


def _public(state, now, blocked=False):
    remaining = math.ceil(max(0, state.get('retry_at', 0)-now))
    active = bool(state.get('token'))
    status = 'in_progress' if active else 'cooldown' if remaining else 'ready'
    message = (f"Bell {state.get('action', 'retrieval')} is in progress."
        if active else f"Bell buttons are cooling down. Retry in {remaining} seconds."
        if remaining else 'Bell buttons are ready.')
    return dict(ok=not blocked, blocked=blocked, status=status, active=active,
        server_now=now, retry_at=state.get('retry_at'), retry_after=remaining,
        action=state.get('action'), message=message)


def _mutex():
    return frappe.cache.lock(frappe.cache.make_key(STATE+'_lock'), timeout=10, blocking_timeout=1)


def _external_busy():
    for name in SCHEDULER_LOCKS:
        result = frappe.db.sql('SELECT IS_USED_LOCK(%s)', (name,))
        if result and result[0][0] is not None:
            return True
    for name in (frappe.cache.make_key('bell_manual_sync'),
                 'bell_operating_hours_manual', 'bell_operating_hours_schedule'):
        if frappe.cache.lock(name).locked():
            return True
    return False


def _busy_response():
    return dict(ok=False, blocked=True, status='in_progress', active=True,
        server_now=_now(), retry_at=None, retry_after=0,
        message='A Bell pull is already in progress. Please wait for it to finish.')


def button_status():
    try:
        with _mutex():
            state = _clean(_read(), _now())
            if state:
                _write(state)
            result = _public(state, _now())
            if not result['active'] and _external_busy():
                result.update(status='in_progress', active=True,
                    message='A Bell pull is already in progress.')
            return result
    except LockError:
        return _busy_response()

def reserve(action, fleet=False, queued=False):
    try:
        with _mutex():
            now = _now()
            state = _clean(_read(), now)
            if state.get('token') or state.get('retry_at', 0) > now:
                return None, _public(state, now, blocked=True)
            if _external_busy():
                return None, _busy_response()
            token = uuid4().hex
            state = dict(token=token, action=action, started_at=now, retry_at=now+COOLDOWN,
                active_until=now+1200, pid=os.getpid(), host=socket.gethostname(), job_id='bell-manual-'+token if queued else None)
            _write(state)
            if fleet and fleet_retry_at(now):
                # An admitted button attempt consumes the shared timer even
                # when the separate scheduled/manual Fleet timer rejects it.
                state['token'] = None
                _write(state)
                response = _public(state, now, blocked=True)
                response['message'] = 'Bell Fleet is cooling down. ' + response['message']
                return None, response
            return token, _public(state, now)
    except LockError:
        return None, _busy_response()


def release(token):
    try:
        # Cleanup can wait beyond the short admission timeout. Never replace
        # a completed pull's result with an admission-lock contention error.
        with frappe.cache.lock(frappe.cache.make_key(STATE+'_lock'), timeout=10, blocking_timeout=12):
            state = _read()
            if state.get('token') == token:
                state['token'] = None
                _write(state)
    except LockError:
        # Keep the reservation fail-closed; normal stale-owner cleanup applies.
        pass


def current_reservation():
    return getattr(frappe.local, 'bell_manual_reservation', None)


@contextmanager
def _execution_locks():
    acquired = []
    try:
        for name in SCHEDULER_LOCKS:
            result = frappe.db.sql('SELECT GET_LOCK(%s, 0)', (name,))
            if not result or result[0][0] != 1:
                raise BellRequestBlocked('A Bell pull is already in progress.', in_progress=True)
            acquired.append(name)
        yield
    finally:
        for name in reversed(acquired):
            frappe.db.sql('SELECT RELEASE_LOCK(%s)', (name,))


def run_reserved(token, callback):
    previous = current_reservation()
    try:
        with _mutex():
            state = _read()
            if state.get('token') != token:
                return _busy_response()
            # Queued workers need the same verified ownership context as the
            # synchronous decorator when downstream admission checks run.
            frappe.local.bell_manual_reservation = state
        with _execution_locks():
            return callback()
    except LockError:
        return _busy_response()
    except BellRequestBlocked as error:
        return error.response()
    finally:
        frappe.local.bell_manual_reservation = previous
        release(token)


def manual_action(label, *, fleet=False, queued=False):
    def decorate(callback):
        @wraps(callback)
        def wrapped(*args, **kwargs):
            frappe.has_permission(SETTINGS, 'write', throw=True)
            token, response = reserve(label, fleet=fleet, queued=queued)
            if not token:
                response['manual_state'] = button_status()
                return response
            previous = current_reservation()
            frappe.local.bell_manual_reservation = _read()
            keep_queued = False
            try:
                if queued:
                    frappe.db.after_rollback.add(lambda: release(token))
                    result = callback(*args, **kwargs)
                    keep_queued = bool(result and result.get('ok'))
                else:
                    result = run_reserved(token, lambda: callback(*args, **kwargs))
                result['manual_state'] = button_status()
                return result
            finally:
                frappe.local.bell_manual_reservation = previous
                if not keep_queued:
                    release(token)
        return wrapped
    return decorate


@frappe.whitelist()
def get_button_status():
    frappe.has_permission(SETTINGS, 'read', throw=True)
    return button_status()
