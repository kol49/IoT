"""Cloud-side console for the DesignSpace device (Task #4).

Stands in for the future backend: it connects as the `backend` MQTT account,
sends configuration and commands to the device, and shows what the device sends.

  watch                                   print telemetry, status and events
  profile NAME --light 300 750 --temp 20 24 --humidity 40 60
                                          activate a profile on the device
  clear-profile                           deactivate the profile
  interval SECONDS                        change the reporting interval
  read-now                                ask for an immediate reading
  identify                                blink the device LED

Configuration (profile + interval) is published *retained* on .../config, so a
device that restarts or reconnects receives the current settings immediately.
Commands are one-off and not retained.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from designspace_device import default_secret, topic_base


def connect(args):
    import paho.mqtt.client as mqtt
    password = json.loads(Path(args.creds).read_text())['backend']
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=f'backend-console-{uuid.uuid4().hex[:8]}', protocol=mqtt.MQTTv5)
    client.tls_set(ca_certs=args.ca)
    client.username_pw_set('backend', password)
    ready, result = threading.Event(), []
    client.on_connect = lambda c, u, f, reason, p: (result.append(reason), ready.set())
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()
    if not ready.wait(10) or result[0].is_failure:
        client.loop_stop()
        sys.exit(f'Could not connect to {args.host}:{args.port} as backend: {result[0] if result else "timeout"}')
    return client


def subscribe(client, topics):
    done = threading.Event()
    client.on_subscribe = lambda *a: done.set()
    client.subscribe([(t, 1) for t in topics])
    done.wait(10)


def watch(args):
    client = connect(args)
    base = topic_base(args.workspace_id, '+')

    def on_message(c, u, msg):
        kind = msg.topic.rsplit('/', 1)[-1]
        try:
            data = json.loads(msg.payload)
        except ValueError:
            print(f'{kind:9} (invalid JSON) {msg.payload[:200]!r}', flush=True)
            return
        stamp = datetime.now().strftime('%H:%M:%S')
        if kind == 'telemetry':
            print(f'{stamp} telemetry  {data["device_id"]} #{data.get("sequence")}  '
                  f'{data["illuminance_lux"]} lx  {data["temperature_c"]} °C  {data["humidity_percent"]} %  '
                  f'measured {data["measured_at"]}', flush=True)
        else:
            print(f'{stamp} {kind:10} {json.dumps(data)}', flush=True)

    client.on_message = on_message
    subscribe(client, [f'{base}/telemetry', f'{base}/status', f'{base}/events'])
    print('Watching device messages (Ctrl+C to stop)...', flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        client.disconnect()
        client.loop_stop()


def send_and_wait_for_ack(client, args, topic, payload, retain, match):
    """Publish and wait for the device's acknowledgement on its events topic."""
    base = topic_base(args.workspace_id, args.device_id)
    got = threading.Event()

    def on_message(c, u, msg):
        try:
            event = json.loads(msg.payload)
        except ValueError:
            return
        if match(event):
            print('device replied:', json.dumps(event, indent=2))
            got.set()

    client.on_message = on_message
    subscribe(client, [f'{base}/events'])
    info = client.publish(topic, json.dumps(payload), qos=1, retain=retain)
    info.wait_for_publish(10)
    print(f'sent to {topic}{" (retained)" if retain else ""}:', json.dumps(payload))
    if not got.wait(args.timeout):
        print(f'No reply within {args.timeout} s. Is the device simulator running? '
              + ('It will apply this configuration when it connects.' if retain else ''))
    client.disconnect()
    client.loop_stop()


def current_config(client, topic) -> dict:
    """Read the retained configuration (if any) so one setting can change without losing the others."""
    found, box = threading.Event(), {}

    def on_message(c, u, msg):
        if msg.topic == topic and msg.payload:
            try:
                box['config'] = json.loads(msg.payload)
            except ValueError:
                pass
        found.set()

    client.on_message = on_message
    subscribe(client, [topic])
    found.wait(2)                      # retained messages arrive right after SUBSCRIBE
    client.unsubscribe(topic)
    return box.get('config') or {'config_version': 0, 'interval_s': 30, 'profile': None}


def update_config(args, change):
    client = connect(args)
    topic = f'{topic_base(args.workspace_id, args.device_id)}/config'
    config = current_config(client, topic)
    config = {**config, **change,
              'config_version': int(config.get('config_version', 0)) + 1,
              'issued_at': datetime.now(timezone.utc).isoformat()}
    version = config['config_version']
    send_and_wait_for_ack(client, args, topic, config, retain=True,
                          match=lambda e: e.get('type') == 'config_ack' and e.get('config_version') == version)


def send_command(args, name):
    client = connect(args)
    topic = f'{topic_base(args.workspace_id, args.device_id)}/commands'
    cid = str(uuid.uuid4())
    payload = {'command_id': cid, 'command': name, 'issued_at': datetime.now(timezone.utc).isoformat()}
    send_and_wait_for_ack(client, args, topic, payload, retain=False,
                          match=lambda e: e.get('command_id') == cid)


def main(argv=None):
    p = argparse.ArgumentParser(description='DesignSpace cloud console (acts as the backend account)')
    p.add_argument('--host', default=os.environ.get('MQTT_HOST', 'localhost'))
    p.add_argument('--port', type=int, default=8883)
    p.add_argument('--ca', default=default_secret('ca.crt'))
    p.add_argument('--creds', default=default_secret('clients.json'))
    p.add_argument('--device-id', default='device-01')
    p.add_argument('--workspace-id', default='studio-01')
    p.add_argument('--timeout', type=float, default=10, help='seconds to wait for the device reply')
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('watch')
    prof = sub.add_parser('profile')
    prof.add_argument('name')
    for flag in ('--light', '--temp', '--humidity'):
        prof.add_argument(flag, nargs=2, type=float, metavar=('MIN', 'MAX'), required=True)
    sub.add_parser('clear-profile')
    iv = sub.add_parser('interval')
    iv.add_argument('seconds', type=int)
    sub.add_parser('read-now')
    sub.add_parser('identify')
    args = p.parse_args(argv)

    if args.action == 'watch':
        watch(args)
    elif args.action == 'profile':
        update_config(args, {'profile': {'name': args.name, 'ranges': {
            'illuminance_lux': dict(zip(('min', 'max'), args.light)),
            'temperature_c': dict(zip(('min', 'max'), args.temp)),
            'humidity_percent': dict(zip(('min', 'max'), args.humidity)),
        }}})
    elif args.action == 'clear-profile':
        update_config(args, {'profile': None})
    elif args.action == 'interval':
        update_config(args, {'interval_s': args.seconds})
    else:
        send_command(args, args.action.replace('-', '_'))


if __name__ == '__main__':
    main()
