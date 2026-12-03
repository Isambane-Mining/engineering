"""Credential-redacted diagnostics; never serialize frame locals or HTTP objects."""
import base64
import json
import re
import traceback
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import frappe


def _redactor(settings, token):
    secrets = [token, settings.get('username'), settings.get('client_id')]
    credentials = {}
    for field in ('password', 'client_secret'):
        with suppress(Exception):
            credentials[field] = settings.get_password(field, raise_exception=False)
    secrets.extend(credentials.values())
    if settings.get('client_id') and credentials.get('client_secret'):
        basic = f"{settings.client_id}:{credentials['client_secret']}".encode()
        secrets.append(base64.b64encode(basic).decode())
    secrets = {value for value in secrets if isinstance(value, str) and value}
    # Exception messages may contain JSON, or a driver's repr of that JSON.
    # Match escaped representations before inspecting labelled values.
    for _ in range(2):
        secrets |= {encoded for value in list(secrets) for encoded in (
            quote(value, safe=''), json.dumps(value)[1:-1],
            json.dumps(value, ensure_ascii=False)[1:-1], repr(value)[1:-1])}

    def redact(value):
        text = str(value)
        for secret in sorted(secrets, key=len, reverse=True):
            text = text.replace(secret, '[REDACTED]')
        text = re.sub(r'https?://[^\s\'"<>]+', '[REDACTED URL]', text, flags=re.I)
        text = re.sub(r'\b(Bearer|Basic)\s+[^\s\'",;]+', r'\1 [REDACTED]', text, flags=re.I)
        text = re.sub(
            r'''(?ix)(["']?(?:password|client_secret|access_token|refresh_token|authorization|username|client_id)["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s,;&]+)''',
            r'\1[REDACTED]', text,
        )
        return text
    return redact


def _exceptions(error):
    pending, seen = [error], set()
    while pending and len(seen) < 10:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        yield item
        pending.extend(arg for arg in item.args if isinstance(arg, BaseException))
        if item.__cause__:
            pending.append(item.__cause__)
        elif item.__context__ and not item.__suppress_context__:
            pending.append(item.__context__)


def log_failure(error, settings, kind, stage, entries=None, mapping=None, token=None, *, scheduled=False):
    redact = _redactor(settings, token)
    code, stacks = None, []
    for item in _exceptions(error):
        module = type(item).__module__
        if code is None and (module.startswith(('MySQLdb', 'pymysql'))
                             or isinstance(item, (frappe.QueryTimeoutError, frappe.QueryDeadlockError))):
            code = next((arg for arg in item.args if type(arg) is int), None)
        frames = ['Traceback (most recent call last):']
        for frame in traceback.extract_tb(item.__traceback__):
            # Do not include source lines: literals may contain secrets too.
            frames.append(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}')
        frames.append(f'{type(item).__name__}: {redact(item)}')
        stacks.append('\n'.join(frames))
    slots = []
    for row, day, key, scheduled_at in entries or []:
        backup = '|backup=' in key
        slots.append(dict(site=row.site, schedule=row.name, shift=row.shift,
            shift_date=str(day), run_key=key, attempt_type='Backup' if backup else 'Primary',
            scheduled_at_sast=(scheduled_at + timedelta(hours=1) if backup else scheduled_at).isoformat()))
    payload = dict(kind=kind, stage=stage, attempted_at_utc=datetime.now(timezone.utc).isoformat(),
        exception_class=type(error).__name__, database_error_code=code, error=redact(error),
        traceback=redact('\nCaused by / wrapped exception:\n'.join(stacks)), slots=slots,
        attempt_type='Scheduled' if scheduled or entries else 'Manual', asset=mapping.asset if mapping else None)
    # Redact context too, rather than assuming configured site/row labels are safe.
    def clean(value):
        if isinstance(value, str):
            return redact(value)
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        return value
    payload = clean(payload)
    message = json.dumps(payload, default=str)
    # Explicit payload avoids frappe.log_error's automatic contextual traceback
    # and error-capture metadata, which can contain request credentials.
    try:
        frappe.db.savepoint('bell_additional_error_log')
        frappe.get_doc(dict(doctype='Error Log', method='Bell Additional Import Failure',
                            error=message)).insert(ignore_permissions=True)
    except Exception:
        with suppress(Exception):
            frappe.db.rollback(save_point='bell_additional_error_log')
        with suppress(Exception):
            frappe.logger('bell_additional').error('Bell import failure: %s', message)
    return payload
