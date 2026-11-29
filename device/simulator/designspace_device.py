"""DesignSpace desk sensor — MQTT device simulator (Task #4).

Behaves like the planned ESP32 firmware, but runs on a laptop:

SENDS (device -> cloud)
  .../devices/<id>/telemetry  one reading every interval (QoS 1, not retained)
  .../devices/<id>/status     "online" on connect, "offline" as Last Will (retained)
  .../devices/<id>/events     acknowledgements for configuration and commands

RECEIVES (cloud -> device)
  .../devices/<id>/config     desired state, retained: active profile + reporting interval
  .../devices/<id>/commands   one-off commands: read_now, identify

The device shows the active profile on a simulated status LED (green = all in
range, amber = something out of range, off = no profile). Alerts are still the
backend's job; the LED is only local feedback at the desk.

Every reading is labeled "simulated": true, as the business context requires.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
import uuid
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from environment import HUMIDITY_RANGE, LUX_RANGE, SCENARIOS, TEMP_RANGE, WorkspaceEnvironment

FIRMWARE_VERSION = 'sim-1.0.0'
MEASUREMENTS = {
    # name in payload: (label, unit, physically valid range for profile limits)
    'illuminance_lux': ('light', 'lx', LUX_RANGE),
    'temperature_c': ('temp', '°C', TEMP_RANGE),
    'humidity_percent': ('humidity', '%', HUMIDITY_RANGE),
}
MIN_INTERVAL_S, MAX_INTERVAL_S = 5, 3600
COMMAND_MAX_AGE = timedelta(minutes=5)
BUFFER_LIMIT = 240          # 2 hours of readings at the default 30 s interval


def topic_base(workspace_id: str, device_id: str) -> str:
    return f'designspace/workspaces/{workspace_id}/devices/{device_id}'


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


class ValidationError(ValueError):
    pass


def validate_profile(profile) -> dict | None:
    """Validate a profile from the cloud. ``None`` means 'no active profile'."""
    if profile is None:
        return None
    if not isinstance(profile, dict):
        raise ValidationError('profile must be an object or null')
    name = profile.get('name')
    if not isinstance(name, str) or not name.strip() or len(name) > 40:
        raise ValidationError('profile.name must be 1-40 characters')
    ranges = profile.get('ranges')
    if not isinstance(ranges, dict):
        raise ValidationError('profile.ranges is required')
    clean = {}
    for key, (label, _unit, (lo, hi)) in MEASUREMENTS.items():
        r = ranges.get(key)
        if not isinstance(r, dict):
            raise ValidationError(f'range for {key} is required')
        mn, mx = r.get('min'), r.get('max')
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (mn, mx)):
            raise ValidationError(f'{key} min and max must be numbers')
        if not (lo <= mn < mx <= hi):
            raise ValidationError(f'{key} needs {lo:g} <= min < max <= {hi:g}')
        clean[key] = {'min': float(mn), 'max': float(mx)}
    extra = set(ranges) - set(MEASUREMENTS)
    if extra:
        raise ValidationError(f'unknown measurement(s): {", ".join(sorted(extra))}')
    return {'name': name.strip(), 'ranges': clean}


class DeviceLogic:
    """Everything the device decides, independent of the MQTT library (unit-testable)."""

    def __init__(self, device_id: str, workspace_id: str, interval_s: int = 30):
        self.device_id = device_id
        self.workspace_id = workspace_id
        self.interval_s = interval_s
        self.profile: dict | None = None
        self.config_version = 0
        self.sequence = 0
        self.seen_commands: OrderedDict[str, None] = OrderedDict()
        self.lock = threading.RLock()

    # -- telemetry ----------------------------------------------------------
    def make_reading(self, values, measured_at: datetime) -> dict:
        with self.lock:
            self.sequence += 1
            return {
                'reading_id': str(uuid.uuid4()),
                'device_id': self.device_id,
                'workspace_id': self.workspace_id,
                'measured_at': measured_at.astimezone(timezone.utc).isoformat(),
                'sequence': self.sequence,
                'illuminance_lux': values.illuminance_lux,
                'temperature_c': values.temperature_c,
                'humidity_percent': values.humidity_percent,
                'simulated': True,
            }

    def evaluate(self, reading: dict) -> tuple[str, dict[str, str]]:
        """Compare a reading with the active profile -> (LED colour, status per measurement)."""
        with self.lock:
            profile = self.profile
        if profile is None:
            return 'off', {}
        states = {}
        for key, r in profile['ranges'].items():
            value = reading[key]
            states[key] = 'LOW' if value < r['min'] else 'HIGH' if value > r['max'] else 'ok'
        return ('green' if all(s == 'ok' for s in states.values()) else 'amber'), states

    # -- cloud -> device ----------------------------------------------------
    def _ack(self, kind: str, ref: dict, status: str, reason: str | None = None) -> dict:
        event = {'type': kind, 'device_id': self.device_id, 'status': status,
                 'acked_at': utc_now().isoformat(), **ref}
        if reason:
            event['reason'] = reason
        return event

    def apply_config(self, raw: bytes) -> dict:
        """Apply desired state from the retained config topic. Returns an event to publish."""
        try:
            msg = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return self._ack('config_ack', {}, 'rejected', 'payload is not valid JSON')
        if not isinstance(msg, dict):
            return self._ack('config_ack', {}, 'rejected', 'payload must be a JSON object')
        version = msg.get('config_version')
        ref = {'config_version': version}
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            return self._ack('config_ack', ref, 'rejected', 'config_version must be a positive integer')
        with self.lock:
            if version <= self.config_version:
                return self._ack('config_ack', ref, 'ignored', f'already at version {self.config_version}')
            try:
                interval = msg.get('interval_s', self.interval_s)
                if not isinstance(interval, int) or isinstance(interval, bool) \
                        or not MIN_INTERVAL_S <= interval <= MAX_INTERVAL_S:
                    raise ValidationError(f'interval_s must be an integer {MIN_INTERVAL_S}-{MAX_INTERVAL_S}')
                profile = validate_profile(msg.get('profile'))
            except ValidationError as exc:
                return self._ack('config_ack', ref, 'rejected', str(exc))
            self.config_version, self.interval_s, self.profile = version, interval, profile
        applied = {'interval_s': interval, 'profile': profile['name'] if profile else None}
        return self._ack('config_ack', {**ref, 'applied': applied}, 'applied')

    def accept_command(self, raw: bytes, now: datetime | None = None) -> tuple[dict, str | None]:
        """Validate a one-off command. Returns (event to publish, action to run or None)."""
        now = now or utc_now()
        try:
            msg = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return self._ack('command_ack', {}, 'rejected', 'payload is not valid JSON'), None
        if not isinstance(msg, dict):
            return self._ack('command_ack', {}, 'rejected', 'payload must be a JSON object'), None
        cid, name = msg.get('command_id'), msg.get('command')
        ref = {'command_id': cid, 'command': name}
        if not isinstance(cid, str) or not cid:
            return self._ack('command_ack', ref, 'rejected', 'command_id is required'), None
        with self.lock:
            # QoS 1 is at-least-once: the same command may arrive twice.
            if cid in self.seen_commands:
                return self._ack('command_ack', ref, 'duplicate', 'already handled'), None
            self.seen_commands[cid] = None
            while len(self.seen_commands) > 200:
                self.seen_commands.popitem(last=False)
        issued = parse_time(msg.get('issued_at'))
        if issued is None:
            return self._ack('command_ack', ref, 'rejected', 'issued_at must be an ISO 8601 time with zone'), None
        if now - issued > COMMAND_MAX_AGE:
            return self._ack('command_ack', ref, 'rejected', 'command expired'), None
        if name not in ('read_now', 'identify'):
            return self._ack('command_ack', ref, 'rejected', f'unknown command {name!r}'), None
        return self._ack('command_ack', ref, 'accepted'), name


class SimulatedDevice:
    """Runs DeviceLogic against a real MQTT broker using paho-mqtt."""

    def __init__(self, args):
        import paho.mqtt.client as mqtt
        from paho.mqtt.packettypes import PacketTypes
        from paho.mqtt.reasoncodes import ReasonCode
        self.mqtt, self.PacketTypes, self.ReasonCode = mqtt, PacketTypes, ReasonCode

        self.args = args
        self.logic = DeviceLogic(args.device_id, args.workspace_id, args.interval)
        self.env = WorkspaceEnvironment(args.scenario, args.seed)
        base = topic_base(args.workspace_id, args.device_id)
        self.t_telemetry, self.t_status, self.t_events = f'{base}/telemetry', f'{base}/status', f'{base}/events'
        self.t_config, self.t_commands = f'{base}/config', f'{base}/commands'
        self.buffer: deque[str] = deque(maxlen=BUFFER_LIMIT)
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.connected = threading.Event()
        self.simulated_outage = False

        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f'{args.device_id}-sim',
                        protocol=mqtt.MQTTv5)
        if args.auth == 'mtls':
            # Task #10: mutual TLS - the X.509 client certificate is the device identity (its CN is
            # the MQTT username for the ACL); no password is sent.
            c.tls_set(ca_certs=args.ca, certfile=args.client_cert, keyfile=args.client_key)
        else:
            c.tls_set(ca_certs=args.ca)
            c.username_pw_set(args.device_id, json.loads(Path(args.creds).read_text())[args.device_id])
        # Last Will: the broker marks the device offline if it vanishes without saying goodbye.
        c.will_set(self.t_status, self.status_payload('offline', timestamp=False), qos=1, retain=True)
        c.reconnect_delay_set(min_delay=1, max_delay=30)
        c.on_connect, c.on_disconnect, c.on_message = self.on_connect, self.on_disconnect, self.on_message
        self.client = c

    def status_payload(self, state: str, timestamp: bool = True) -> str:
        status = {'state': state, 'device_id': self.args.device_id, 'firmware': FIRMWARE_VERSION,
                  'simulated': True, 'interval_s': self.logic.interval_s}
        if timestamp:   # the Last Will is registered in advance, so it carries no time
            status['at'] = utc_now().isoformat()
        return json.dumps(status)

    # -- MQTT callbacks (network thread) -------------------------------------
    def on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            log(f'connection refused: {reason}')
            return
        how = 'mutual TLS (client certificate)' if self.args.auth == 'mtls' else 'TLS + password'
        log(f'connected to {self.args.host}:{self.args.port} over {how} as {self.args.device_id}')
        client.subscribe([(self.t_config, 1), (self.t_commands, 1)])
        client.publish(self.t_status, self.status_payload('online'), qos=1, retain=True)
        self.connected.set()
        self.flush_buffer()

    def on_disconnect(self, client, userdata, flags, reason, properties):
        self.connected.clear()
        if not self.stop.is_set():
            log(f'disconnected ({reason}); readings will be buffered until the connection returns')

    def on_message(self, client, userdata, msg):
        if msg.topic == self.t_config:
            event = self.logic.apply_config(msg.payload)
            self.publish_event(event)
            if event['status'] == 'applied':
                a = event['applied']
                log(f'<- config v{event["config_version"]} applied: profile={a["profile"]!r}, '
                    f'interval={a["interval_s"]}s')
                self.wake.set()          # restart the interval timer with the new value
            else:
                log(f'<- config {event["status"]}: {event.get("reason")}')
        elif msg.topic == self.t_commands:
            event, action = self.logic.accept_command(msg.payload)
            self.publish_event(event)
            log(f'<- command {event.get("command")!r} {event["status"]}'
                + (f': {event["reason"]}' if 'reason' in event else ''))
            if action == 'read_now':
                self.read_now = True
                self.wake.set()
            elif action == 'identify':
                threading.Thread(target=self.blink, daemon=True).start()

    # -- helpers ----------------------------------------------------------------
    def publish_event(self, event: dict):
        if self.connected.is_set():
            self.client.publish(self.t_events, json.dumps(event), qos=1, retain=False)

    def blink(self):
        for i in range(5):
            log(f'LED identify blink {i + 1}/5 ' + ('*' if i % 2 == 0 else ' '))
            time.sleep(0.5)

    def flush_buffer(self):
        if self.buffer:
            log(f'sending {len(self.buffer)} buffered reading(s) recorded while offline')
        while self.buffer and self.connected.is_set():
            self.client.publish(self.t_telemetry, self.buffer.popleft(), qos=1, retain=False)

    def send_reading(self):
        now = datetime.now().astimezone()
        reading = self.logic.make_reading(self.env.read(now), now)
        payload = json.dumps(reading)
        self.handle_outage_scenario(now)
        if self.connected.is_set():
            self.client.publish(self.t_telemetry, payload, qos=1, retain=False)
            sent = 'sent'
        else:
            self.buffer.append(payload)
            sent = f'buffered ({len(self.buffer)})'
        led, states = self.logic.evaluate(reading)
        detail = ''
        if states:
            detail = ' | ' + self.logic.profile['name'] + ': ' + ', '.join(
                f'{MEASUREMENTS[k][0]} {v}' for k, v in states.items())
        log(f'#{reading["sequence"]:<4} {reading["illuminance_lux"]:7.1f} lx  '
            f'{reading["temperature_c"]:5.2f} °C  {reading["humidity_percent"]:5.1f} %  '
            f'LED {led:<5} {sent}{detail}')

    def handle_outage_scenario(self, now):
        down = self.env.network_down(now)
        if down and not self.simulated_outage:
            self.simulated_outage = True
            log('SCENARIO: Wi-Fi lost (simulated). Broker will publish the Last Will "offline".')
            # MQTT 5 reason 0x04 asks the broker to publish the Will, like a real connection loss.
            rc = self.ReasonCode(self.PacketTypes.DISCONNECT, 'Disconnect with will message')
            self.connected.clear()
            self.client.disconnect(reasoncode=rc)
            self.client.loop_stop()          # an intentional disconnect ends paho's network loop
        elif not down and self.simulated_outage:
            self.simulated_outage = False
            log('SCENARIO: Wi-Fi restored, reconnecting')
            self.client.connect_async(self.args.host, self.args.port, keepalive=30)
            self.client.loop_start()

    # -- main loop ------------------------------------------------------------------
    def run(self):
        self.read_now = False
        log(f'DesignSpace simulated sensor {self.args.device_id} (workspace {self.args.workspace_id}), '
            f'scenario "{self.args.scenario}": {SCENARIOS[self.args.scenario]}')
        self.client.connect_async(self.args.host, self.args.port, keepalive=30)
        self.client.loop_start()
        if not self.connected.wait(15):
            log('still not connected after 15 s - check that the broker is running; retrying in background')
        try:
            while not self.stop.is_set():
                self.send_reading()
                self.read_now = False
                deadline = time.monotonic() + self.logic.interval_s
                while not self.stop.is_set() and not self.read_now:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self.wake.wait(remaining)
                    self.wake.clear()
                    if not self.read_now:   # interval changed: restart the timer with the new value
                        deadline = min(deadline, time.monotonic() + self.logic.interval_s)
        finally:
            self.stop.set()
            if self.connected.is_set():
                info = self.client.publish(self.t_status, self.status_payload('offline'), qos=1, retain=True)
                info.wait_for_publish(5)
            self.client.disconnect()
            self.client.loop_stop()
            log('stopped')


def log(message: str):
    print(f'{datetime.now().strftime("%H:%M:%S")}  {message}', flush=True)


def default_secret(name: str) -> str:
    """/app/<name> inside Docker, otherwise the Task #3 secrets/ folder in this repo."""
    in_container = Path('/app') / name
    if in_container.exists():
        return str(in_container)
    return str(Path(__file__).resolve().parents[2] / 'infrastructure' / 'mqtt' / 'secrets' / name)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description='DesignSpace MQTT device simulator (Task #4)')
    p.add_argument('--host', default=os.environ.get('MQTT_HOST', 'localhost'))
    p.add_argument('--auth', choices=['password', 'mtls'], default=os.environ.get('MQTT_AUTH', 'password'),
                   help='password: TLS + username/password on port 8883; mtls: client certificate on port 8884 (Task #10)')
    p.add_argument('--port', type=int, default=int(os.environ['MQTT_PORT']) if os.environ.get('MQTT_PORT') else None,
                   help='default 8883 for password, 8884 for mtls')
    p.add_argument('--ca', default=os.environ.get('MQTT_CA', default_secret('ca.crt')))
    p.add_argument('--creds', default=os.environ.get('MQTT_CREDS', default_secret('clients.json')))
    p.add_argument('--client-cert', default=os.environ.get('MQTT_CLIENT_CERT', default_secret('device-01.crt')))
    p.add_argument('--client-key', default=os.environ.get('MQTT_CLIENT_KEY', default_secret('device-01.key')))
    p.add_argument('--device-id', default='device-01')
    p.add_argument('--workspace-id', default='studio-01')
    p.add_argument('--interval', type=int, default=30,
                   help=f'seconds between readings ({MIN_INTERVAL_S}-{MAX_INTERVAL_S}); the cloud can change it')
    p.add_argument('--scenario', choices=sorted(SCENARIOS), default=os.environ.get('SCENARIO', 'normal'))
    p.add_argument('--seed', type=int, help='random seed for repeatable demos')
    args = p.parse_args(argv)
    if not MIN_INTERVAL_S <= args.interval <= MAX_INTERVAL_S:
        p.error(f'--interval must be {MIN_INTERVAL_S}-{MAX_INTERVAL_S}')
    if args.port is None:
        args.port = 8884 if args.auth == 'mtls' else 8883
    for path in (args.ca, args.creds) if args.auth == 'password' else (args.ca,):
        if not Path(path).exists():
            p.error(f'{path} not found - run infrastructure/mqtt/setup.sh first (Task #3)')
    if args.auth == 'mtls':
        for path in (args.client_cert, args.client_key):
            if not Path(path).is_file():
                p.error(f'{path} not found - run security/setup.sh first (Task #10)')
    return args


def main(argv=None):
    device = SimulatedDevice(parse_args(argv))
    signal.signal(signal.SIGTERM, lambda *_: device.stop.set() or device.wake.set())
    try:
        device.run()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    sys.exit(main())
