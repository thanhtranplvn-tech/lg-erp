"""Single-site WordPress outbox. Disabled until an operator provisions a signing key."""
import hmac
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta

import web_leads

CHECK = '/api/website/check'
LEADS = '/api/website/leads'
MAX_BYTES = 16384
SITE = 'lifegiftvietnam.com'


def clock():
    return datetime.now(web_leads.LOCAL)


def configured():
    value = os.environ.get('LG_CRM_WEBHOOK_SECRET', '')
    return bool(re.fullmatch('[0-9a-f]{64}', value))


def _object(items):
    result = {}
    for key, value in items:
        if key in result or not isinstance(value, str):
            raise ValueError
        result[key] = value
    return result


def _validate(payload, now):
    if set(payload) != set(web_leads.FIELDS) or not re.fullmatch('[1-9][0-9]{0,17}', payload['form_id']):
        raise ValueError
    if not re.fullmatch('[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', payload['event_id']):
        raise ValueError
    if not (payload['phone'].strip() or payload['email'].strip()):
        raise ValueError
    stamp = payload['submitted_at']
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', stamp):
        raise ValueError
    if not now - timedelta(days=8) <= datetime.fromisoformat(stamp.replace('Z', '+00:00')) <= now + timedelta(minutes=5):
        raise ValueError
    for key, value in payload.items():
        path = key in ('page_path', 'landing_path')
        if len(value) > (10000 if key == 'message' else 500 if path else 200):
            raise ValueError
        if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]', value):
            raise ValueError
        if key != 'message' and re.search(r'[\r\n\t]', value):
            raise ValueError
        if path and value and (not value.startswith('/') or re.search(r'//|\.\.|[\\?#@%:\s]', value)):
            raise ValueError
        if key == 'referrer' and value and not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,63}', value):
            raise ValueError


def _single(headers, name):
    values = headers.get_all(name, [])
    return values[0] if len(values) == 1 else ''


def receive(db, request):
    """Return status and minimal acknowledgement. Never echo customer data or log the body."""
    if not configured():
        return 503, {}
    headers = request.headers
    if 'Transfer-Encoding' in headers or 'Content-Encoding' in headers:
        return 400, {}
    length = _single(headers, 'Content-Length')
    if not re.fullmatch('[1-9][0-9]{0,9}', length):
        return 400, {}
    if int(length) > MAX_BYTES:
        return 413, {}
    if _single(headers, 'Content-Type').split(';', 1)[0].strip().lower() != 'application/json':
        return 415, {}
    now = clock()
    stamp = _single(headers, 'X-LifeGift-Time')
    signature = _single(headers, 'X-LifeGift-Signature')
    if (not re.fullmatch('[0-9]{10}', stamp) or abs(int(now.timestamp()) - int(stamp)) > 300
            or not re.fullmatch('[0-9a-f]{64}', signature)):
        return 401, {}
    try:
        raw = request.rfile.read(int(length))
        if len(raw) != int(length):
            return 400, {}
        key = os.environ['LG_CRM_WEBHOOK_SECRET'].encode()
        expected = hmac.digest(key, stamp.encode() + b'.' + raw, 'sha256').hex()
        if not hmac.compare_digest(expected, signature):
            return 401, {}
        payload = json.loads(raw.decode('utf-8'), object_pairs_hook=_object)
        if not isinstance(payload, dict) or payload.get('site') != SITE:
            return 400, {}
        if request.path == CHECK:
            return (200, {'ok': True}) if len(payload) == 1 else (400, {})
        if request.path != LEADS:
            return 404, {}
        _validate(payload, now)
        web_leads.ingest(db, payload, now)
    except (ValueError, OverflowError, RecursionError):
        return 422, {}
    except (OSError, sqlite3.Error):
        return 503, {}
    return 200, {'accepted': True, 'event_id': payload['event_id']}
