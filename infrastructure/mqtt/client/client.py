"""DesignSpace MQTT 5 simulator and integration checks (TLS + topic ACLs)."""
import json
import os
import ssl
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
import paho.mqtt.client as mqtt

HOST = os.environ.get('MQTT_HOST', 'localhost')
TOPIC = 'designspace/workspaces/studio-01/devices/device-01/telemetry'
CREDS = json.loads(Path('/app/clients.json').read_text())


def connect(user=None, password=None, accepted=True):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f'designspace-{uuid.uuid4().hex[:12]}', protocol=mqtt.MQTTv5)
    client.tls_set(ca_certs='/app/ca.crt')
    if user:
        client.username_pw_set(user, CREDS[user] if password is None else password)
    ready = threading.Event()
    codes = []
    def on_connect(c, userdata, flags, reason, properties):
        codes.append(reason)
        ready.set()
    client.on_connect = on_connect
    client.connect(HOST, 8883, keepalive=30)
    client.loop_start()
    if not ready.wait(10):
        client.loop_stop()
        raise AssertionError('Timed out waiting for CONNACK')
    if codes[0].is_failure == accepted:
        close(client)
        raise AssertionError(f'Unexpected connection result: {codes[0]}')
    return client


def connect_cert(certfile=None, keyfile=None):
    """Task #10: connect to the mTLS listener (8884). Returns the client, or None if rejected."""
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f'designspace-{uuid.uuid4().hex[:12]}', protocol=mqtt.MQTTv5)
    client.tls_set(ca_certs='/app/ca.crt', certfile=certfile, keyfile=keyfile)
    ready = threading.Event()
    codes = []
    client.on_connect = lambda c, u, f, reason, p: (codes.append(reason), ready.set())
    try:
        client.connect(HOST, 8884, keepalive=30)
    except (ssl.SSLError, OSError):
        return None                      # TLS handshake refused (TLS 1.2)
    client.loop_start()
    if ready.wait(5) and not codes[0].is_failure:
        return client
    client.loop_stop()                   # TLS 1.3 reports a missing certificate after the handshake
    return None


def close(client):
    client.disconnect()
    client.loop_stop()


def sample():
    return json.dumps({'reading_id': str(uuid.uuid4()), 'device_id': 'device-01',
        'workspace_id': 'studio-01', 'measured_at': datetime.now(timezone.utc).isoformat(),
        'illuminance_lux': 520.0, 'temperature_c': 22.4, 'humidity_percent': 45.0,
        'simulated': True})


def publish(client, topic, payload, allowed=True):
    done = threading.Event()
    reasons = []
    def on_publish(c, userdata, mid, reason, properties):
        reasons.append(reason)
        done.set()
    client.on_publish = on_publish
    client.publish(topic, payload, qos=1, retain=False)
    assert done.wait(10), 'Missing PUBACK'
    assert reasons[0].is_failure != allowed, f'Unexpected PUBACK: {reasons[0]}'


def test():
    clients = []
    try:
        for user, password in ((None, None), ('device-01', 'incorrect-password')):
            c = connect(user, password, accepted=False)
            close(c)
        print('PASS: anonymous and invalid-password connections rejected')
        backend = connect('backend'); clients.append(backend)
        device = connect('device-01'); clients.append(device)
        subscribed = threading.Event()
        received = threading.Event()
        messages = []
        def on_subscribe(c, userdata, mid, reasons, properties):
            if all(not r.is_failure for r in reasons):
                subscribed.set()
        backend.on_subscribe = on_subscribe
        def on_message(c, userdata, msg):
            messages.append(msg.payload.decode())
            received.set()
        backend.on_message = on_message
        backend.subscribe(TOPIC, qos=1)
        assert subscribed.wait(10), 'Subscription not acknowledged'
        payload = sample()
        publish(device, TOPIC, payload)
        assert received.wait(10) and payload in messages, 'Telemetry did not reach backend'
        print('PASS: authenticated TLS QoS 1 telemetry round-trip')
        publish(device, TOPIC.replace('device-01', 'device-02'), payload, allowed=False)
        publish(backend, TOPIC, payload, allowed=False)
        print('PASS: cross-device and backend publishing rejected by ACL')
        # Mosquitto may accept a SUBSCRIBE filter yet suppress unauthorized delivery.
        # Prove denial by delivery, not by SUBACK alone.
        leaked = threading.Event()
        device.on_message = lambda *args: leaked.set()
        device_subscribed = threading.Event()
        device.on_subscribe = lambda *args: device_subscribed.set()
        device.subscribe(TOPIC, qos=1)
        assert device_subscribed.wait(10), 'Missing device SUBACK'
        publish(device, TOPIC, sample())
        assert not leaked.wait(2), 'Write-only device received telemetry'
        print('PASS: write-only device cannot read telemetry')
        # Task #4 downlink: backend -> device commands, device -> backend events.
        base = TOPIC.rsplit('/', 1)[0]
        commands, events = f'{base}/commands', f'{base}/events'
        got_command, got_event = threading.Event(), threading.Event()
        device.on_message = lambda c, u, m: m.topic == commands and got_command.set()
        backend.on_message = lambda c, u, m: m.topic == events and got_event.set()
        for client, topic in ((device, commands), (backend, events)):
            ok = threading.Event()
            client.on_subscribe = lambda c, u, mid, reasons, p, ok=ok: \
                all(not r.is_failure for r in reasons) and ok.set()
            client.subscribe(topic, qos=1)
            assert ok.wait(10), f'Subscription to {topic} not acknowledged'
        publish(backend, commands, json.dumps({'command_id': str(uuid.uuid4()), 'command': 'read_now',
                                               'issued_at': datetime.now(timezone.utc).isoformat()}))
        assert got_command.wait(10), 'Command did not reach device'
        publish(device, events, json.dumps({'type': 'command_ack', 'status': 'accepted'}))
        assert got_event.wait(10), 'Device event did not reach backend'
        print('PASS: backend command reaches device and device acknowledgement reaches backend')
        publish(device, commands, sample(), allowed=False)
        publish(device, f'{base}/config', sample(), allowed=False)
        print('PASS: device cannot publish its own commands or configuration')
        # Task #10: mutual TLS. The device certificate (CN=device-01) replaces the password.
        assert connect_cert() is None, 'mTLS listener accepted a client without a certificate'
        device_mtls = connect_cert('/app/device-01.crt', '/app/device-01.key')
        assert device_mtls, 'mTLS listener rejected the device-01 certificate'
        clients.append(device_mtls)
        received.clear()
        messages.clear()
        backend.on_message = lambda c, u, m: m.topic == TOPIC and (messages.append(m.payload.decode()), received.set())
        payload = sample()
        publish(device_mtls, TOPIC, payload)
        assert received.wait(10) and payload in messages, 'mTLS telemetry did not reach backend'
        publish(device_mtls, TOPIC.replace('device-01', 'device-02'), sample(), allowed=False)
        print('PASS: mTLS - no certificate rejected; device-01 certificate publishes telemetry, '
              'ACL applied to certificate identity')
        print('ALL MQTT CHECKS PASSED')
    finally:
        for client in clients:
            close(client)


def simulate():
    client = connect('device-01')
    try:
        while True:
            payload = sample()
            publish(client, TOPIC, payload)
            print(payload)
            time.sleep(30)
    finally:
        close(client)


def listen():
    client = connect('backend')
    client.on_message = lambda c, u, m: print(m.topic, m.payload.decode())
    client.subscribe([(f'designspace/workspaces/studio-01/devices/+/{kind}', 1)
                      for kind in ('telemetry', 'status', 'events')])
    try:
        while True:
            time.sleep(1)
    finally:
        close(client)


if __name__ == '__main__':
    try:
        {'test': test, 'simulate': simulate, 'listen': listen}[sys.argv[1] if len(sys.argv)>1 else 'test']()
    except KeyboardInterrupt:
        pass
