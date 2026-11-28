"""Integration checks against the running broker, consumer and PostgreSQL."""
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
import psycopg
import paho.mqtt.client as mqtt
from store import connect, TOPIC, validate, insert


def sample(**changes):
    return dict(reading_id=str(uuid.uuid4()), workspace_id='studio-01', device_id='device-01',
                measured_at=datetime.now(timezone.utc).isoformat(), illuminance_lux=520,
                temperature_c=22.4, humidity_percent=45, simulated=True, **changes)


def count(rid):
    with connect() as conn:
        return conn.execute('SELECT count(*) FROM telemetry WHERE reading_id=%s', (rid,)).fetchone()[0]


def wait_for(rid):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        if count(rid) == 1:
            return
        time.sleep(.2)
    raise AssertionError('MQTT reading did not reach PostgreSQL')


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
client.tls_set('/app/ca.crt')
client.username_pw_set('device-01', json.loads(Path('/app/clients.json').read_text())['device-01'])
ready = threading.Event()
client.on_connect = lambda c,u,f,r,p: ready.set() if not r.is_failure else None
client.connect(os.environ.get('MQTT_HOST','broker'), 8883)
client.loop_start()
try:
    assert ready.wait(10), 'Device authentication failed'
    good = sample()
    old = sample()
    old['measured_at'] = (datetime.now(timezone.utc)-timedelta(days=1)).isoformat()
    invalid = []
    for change in ({'humidity_percent':101}, {'workspace_id':'other'}, {'temperature_c':float('nan')},
                   {'simulated':'true'}, {'measured_at':'2026-11-28T12:00:00'},
                   {'measured_at':(datetime.now(timezone.utc)-timedelta(days=31)).isoformat()}):
        row = sample(); row.update(change); invalid.append(row)
    for row in [good, good, old, *invalid]:
        result = client.publish(TOPIC, json.dumps(row), qos=1)
        result.wait_for_publish(10)
        assert result.is_published(), 'Broker did not acknowledge publication'
    sentinel = sample()
    result = client.publish(TOPIC, json.dumps(sentinel), qos=1); result.wait_for_publish(10)
    wait_for(sentinel['reading_id'])
    assert count(good['reading_id']) == 1 and count(old['reading_id']) == 1
    assert all(count(row['reading_id']) == 0 for row in invalid)
    print('PASS: MQTT -> PostgreSQL; duplicate suppression; historical reading; invalid payload rejection')
    with connect() as conn:
        rows = conn.execute("SELECT reading_id FROM telemetry WHERE measured_at >= now()-interval '24 hours'").fetchall()
        assert uuid.UUID(good['reading_id']) in {r[0] for r in rows}
    for sql in ('DELETE FROM telemetry WHERE false', 'CREATE TABLE forbidden(id int)'):
        try:
            with connect() as conn:
                conn.execute(sql)
        except psycopg.errors.InsufficientPrivilege:
            pass
        else:
            raise AssertionError('Application role has excessive privileges')
    bad_values = list(validate(TOPIC, json.dumps(sample())))
    bad_values[7] = 101
    try:
        with connect() as conn:
            insert(conn, bad_values)
    except psycopg.errors.CheckViolation:
        pass
    else:
        raise AssertionError('Database accepted invalid humidity')
    print('PASS: history query; restricted application role; SQL measurement constraint')
    print('PERSISTENCE_READING_ID=' + good['reading_id'])
    print('ALL STORAGE CHECKS PASSED')
finally:
    client.disconnect()
    client.loop_stop()
