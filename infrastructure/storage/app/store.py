import json
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import UUID
import psycopg

TOPIC = 'designspace/workspaces/studio-01/devices/device-01/telemetry'


def connect():
    return psycopg.connect(password=Path('/run/secrets/app_password').read_text().strip(),
                           connect_timeout=5)


def validate(topic, raw):
    if topic != TOPIC:
        raise ValueError('unregistered topic')
    item = json.loads(raw)
    if not isinstance(item, dict):
        raise ValueError('expected object')
    if item.get('device_id') != 'device-01' or item.get('workspace_id') != 'studio-01':
        raise ValueError('payload identity does not match authorized topic')
    if not isinstance(item.get('reading_id'), str) or not isinstance(item.get('measured_at'), str):
        raise ValueError('reading_id and measured_at must be strings')
    rid = UUID(item['reading_id'])
    measured = datetime.fromisoformat(item['measured_at'].replace('Z', '+00:00'))
    if measured.tzinfo is None:
        raise ValueError('timestamp must include time zone')
    now = datetime.now(timezone.utc)
    if measured > now + timedelta(minutes=5) or measured < now - timedelta(days=30):
        raise ValueError('timestamp outside retention/clock-skew window')
    values = []
    for field, low, high in [('illuminance_lux', 0, 65535), ('temperature_c', -40, 125),
                             ('humidity_percent', 0, 100)]:
        value = item[field]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError('invalid measurement')
        values.append(value)
    seq = item.get('sequence')
    if seq is not None and (type(seq) is not int or not 0 <= seq <= 9223372036854775807):
        raise ValueError('invalid sequence')
    if type(item.get('simulated')) is not bool:
        raise ValueError('simulated must be boolean')
    return (rid, 'studio-01', 'device-01', measured, seq, *values, item['simulated'])


def insert(conn, values):
    return conn.execute('''INSERT INTO telemetry
        (reading_id, workspace_id, device_id, measured_at, sequence,
         illuminance_lux, temperature_c, humidity_percent, simulated)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (reading_id) DO NOTHING''', values).rowcount
