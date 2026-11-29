"""Offline demo/test server for the Task #8 dashboard — no Docker, database or MQTT needed.

Serves services/frontend/public and a stand-in for the Task #6 REST API with the same
routes and response shapes. Readings come from the Task #4 environment model
(device/simulator/environment.py) and alerts from the Task #6 rule engine
(services/api/app/logic.py), so the numbers behave like the real system.

    pip install PyJWT                                   # once (JWT, Task #10)
    python services/frontend/dev/mock_api.py            # http://127.0.0.1:8090, API key: demo-token

Everything is in memory and clearly simulated. Use the real stack for the actual demo.
"""
from __future__ import annotations

import argparse
import json
import math
import secrets
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[3]
PUBLIC = REPO / 'services' / 'frontend' / 'public'
sys.path[:0] = [str(REPO / 'device' / 'simulator'), str(REPO / 'services' / 'api' / 'app')]
from environment import WorkspaceEnvironment  # noqa: E402  (Task #4)
from logic import alerts as evaluate_alerts, fresh, status  # noqa: E402  (Task #6)
try:
    from auth import AuthError, issue_token, verify_token  # noqa: E402  (Task #10, needs PyJWT)
except ImportError as exc:  # pragma: no cover
    sys.exit(f'{exc}. Install PyJWT first: pip install PyJWT')

WORKSPACE = {'account_id': 'designer-01', 'workspace_id': 'studio-01', 'device_id': 'device-01',
             'workspace_name': 'DesignSpace studio (mock data)', 'timezone': 'Europe/Warsaw'}
BOUNDS = {'illuminance_lux': (0, 65535), 'temperature_c': (-40, 125), 'humidity_percent': (0, 100)}
INTERVAL = timedelta(seconds=30)


class Store:
    def __init__(self, seed: int, gap: bool, offline: bool, demo: bool = False):
        self.lock = threading.RLock()
        self.env = WorkspaceEnvironment('normal', seed)
        self.rows: list[dict] = []
        self.profiles: dict[str, dict] = {}
        self.active: dict | None = None
        self.offline = offline
        now = datetime.now(timezone.utc)
        self.next_at = now - timedelta(hours=24)
        self.gap = (now - timedelta(hours=7), now - timedelta(hours=6, minutes=20)) if gap else None
        self.generate(now)
        if demo:
            # Example preferences (not standards). "Sketching" was activated 3 hours ago, so the
            # Task #6 rules have real history to evaluate and the alert list is not empty.
            for name, ranges, started in (
                    ('Sketching', ((300, 750), (20, 24), (40, 60)), now - timedelta(hours=3)),
                    ('Digital design', ((150, 400), (20, 23), (35, 55)), None)):
                pid = str(uuid.uuid4())
                self.profiles[pid] = {'id': pid, 'workspace_id': 'studio-01', 'name': name,
                                      'ranges': {k: {'min': float(lo), 'max': float(hi)}
                                                 for k, (lo, hi) in zip(BOUNDS, ranges)},
                                      'created_at': now - timedelta(days=1), 'updated_at': now - timedelta(days=1)}
                if started:
                    self.active = {'workspace_id': 'studio-01', 'profile_id': pid, 'activated_at': started}

    def generate(self, until: datetime):
        """Append 30-second readings up to ``until`` (skipping a simulated outage)."""
        if self.offline:
            until = min(until, datetime.now(timezone.utc) - timedelta(minutes=12))
        while self.next_at <= until:
            t = self.next_at
            self.next_at += INTERVAL
            if self.gap and self.gap[0] <= t < self.gap[1]:
                continue
            r = self.env.read(t.astimezone())
            self.rows.append({'reading_id': str(uuid.uuid4()), 'workspace_id': 'studio-01',
                              'device_id': 'device-01', 'measured_at': t, 'received_at': t + timedelta(seconds=1),
                              'sequence': len(self.rows) + 1, 'illuminance_lux': r.illuminance_lux,
                              'temperature_c': r.temperature_c, 'humidity_percent': r.humidity_percent,
                              'simulated': True})


def jsonable(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [jsonable(v) for v in value]
    return value


def validation_error(msg, loc=('body',)):
    return HTTPStatus.UNPROCESSABLE_ENTITY, {'detail': [{'loc': list(loc), 'msg': msg, 'type': 'value_error'}]}


def check_profile(body):
    if not isinstance(body, dict) or set(body) != {'name', 'ranges'}:
        return validation_error('Expected exactly "name" and "ranges"')
    name = body['name'].strip() if isinstance(body['name'], str) else ''
    if not 1 <= len(name) <= 40:
        return validation_error('String should have 1-40 characters', ('body', 'name'))
    ranges = body['ranges']
    if not isinstance(ranges, dict) or set(ranges) != set(BOUNDS):
        return validation_error('All three measurement ranges are required', ('body', 'ranges'))
    clean = {}
    for key, (low, high) in BOUNDS.items():
        r = ranges[key]
        if not isinstance(r, dict) or set(r) != {'min', 'max'} or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in r.values()):
            return validation_error('min and max must be finite numbers', ('body', 'ranges', key))
        if not low <= r['min'] < r['max'] <= high:
            return validation_error(f'Value error, {key} must be within {low}..{high}', ('body', 'ranges'))
        clean[key] = {'min': float(r['min']), 'max': float(r['max'])}
    return None, {'name': name, 'ranges': clean}


class Handler(SimpleHTTPRequestHandler):
    store: Store
    token: str              # the account API key accepted by /api/v1/auth/token
    jwt_key: bytes
    jwt_ttl: timedelta

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def log_message(self, fmt, *args):  # keep the console readable
        if not self.path.startswith('/api/'):
            return
        sys.stderr.write(f'{self.command} {self.path.split("?")[0]} -> {args[1] if len(args) > 1 else ""}\n')

    # -- plumbing ------------------------------------------------------------
    def send_json(self, code, payload=None):
        body = b'' if code == HTTPStatus.NO_CONTENT else json.dumps(jsonable(payload)).encode()
        self.send_response(code)
        if body:
            self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        length = int(self.headers.get('Content-Length') or 0)
        try:
            return json.loads(self.rfile.read(length) or b'null')
        except ValueError:
            return None

    def authorized(self):
        """Accept only JWTs issued by /api/v1/auth/token, like the real API (Task #10)."""
        header = self.headers.get('Authorization') or ''
        if header.lower().startswith('bearer '):
            try:
                verify_token(header[7:], self.jwt_key, [WORKSPACE])
                return True
            except AuthError as exc:
                self.send_json(HTTPStatus.UNAUTHORIZED, {'detail': str(exc)})
                return False
        self.send_json(HTTPStatus.UNAUTHORIZED, {'detail': 'Valid bearer token required'})
        return False

    def issue(self):
        body = self.body()
        if not isinstance(body, dict) or set(body) != {'api_key'} or not isinstance(body['api_key'], str):
            return self.send_json(*validation_error('Expected exactly "api_key"'))
        if body['api_key'] != self.token:
            return self.send_json(HTTPStatus.UNAUTHORIZED, {'detail': 'Invalid API key'})
        token, expires_in = issue_token(WORKSPACE, self.jwt_key, self.jwt_ttl)
        return self.send_json(HTTPStatus.OK, {'access_token': token, 'token_type': 'bearer', 'expires_in': expires_in})

    def route(self, method):
        url = urlparse(self.path)
        parts = [p for p in url.path.split('/') if p]
        if url.path == '/health/ready':
            return self.send_json(HTTPStatus.OK, {'status': 'ready'})
        if parts[:2] != ['api', 'v1']:
            return SimpleHTTPRequestHandler.do_GET(self) if method == 'GET' else \
                self.send_json(HTTPStatus.NOT_FOUND, {'detail': 'Not Found'})
        if parts[2:] == ['auth', 'token'] and method == 'POST':
            return self.issue()
        if not self.authorized():
            return
        s = self.store
        with s.lock:
            s.generate(datetime.now(timezone.utc))
            p = parts[2:]
            if p == ['workspace'] and method == 'GET':
                return self.send_json(HTTPStatus.OK, WORKSPACE)
            if len(p) < 2 or p[0] != 'workspaces' or p[1] != 'studio-01':
                return self.send_json(HTTPStatus.NOT_FOUND, {'detail': 'Workspace not found'})
            p = p[2:]
            if p[:1] == ['devices']:
                if len(p) < 2 or p[1] != 'device-01':
                    return self.send_json(HTTPStatus.NOT_FOUND, {'detail': 'Device not found'})
                if len(p) == 2 and method == 'GET':
                    return self.device_status()
                if p[2:] == ['readings'] and method == 'GET':
                    return self.readings(parse_qs(url.query))
            if p == ['profiles']:
                if method == 'GET':
                    return self.send_json(HTTPStatus.OK, sorted(s.profiles.values(), key=lambda x: x['created_at']))
                if method == 'POST':
                    return self.save_profile(None)
            if len(p) == 2 and p[0] == 'profiles':
                prof = s.profiles.get(p[1])
                if not prof:
                    return self.send_json(HTTPStatus.NOT_FOUND, {'detail': 'Profile not found'})
                if method == 'GET':
                    return self.send_json(HTTPStatus.OK, prof)
                if method == 'PUT':
                    return self.save_profile(prof)
                if method == 'DELETE':
                    del s.profiles[prof['id']]
                    if s.active and s.active['profile_id'] == prof['id']:
                        s.active = None
                    return self.send_json(HTTPStatus.NO_CONTENT)
            if p == ['active-profile']:
                if method == 'GET':
                    return self.send_json(HTTPStatus.OK, s.active)
                if method == 'DELETE':
                    s.active = None
                    return self.send_json(HTTPStatus.NO_CONTENT)
            if len(p) == 2 and p[0] == 'active-profile' and method == 'PUT':
                if p[1] not in s.profiles:
                    return self.send_json(HTTPStatus.NOT_FOUND, {'detail': 'Profile not found'})
                if not s.active or s.active['profile_id'] != p[1]:
                    s.active = {'workspace_id': 'studio-01', 'profile_id': p[1],
                                'activated_at': datetime.now(timezone.utc)}
                return self.send_json(HTTPStatus.OK, s.active)
            if p == ['alerts'] and method == 'GET':
                return self.alerts()
        return self.send_json(HTTPStatus.METHOD_NOT_ALLOWED, {'detail': 'Method Not Allowed'})

    # -- endpoints (same shapes as services/api/app/main.py) ------------------
    def device_status(self):
        rows = self.store.rows
        latest = max(rows, key=lambda r: r['measured_at']) if rows else None
        fresh_rows = [r['received_at'] for r in rows if fresh(r)]
        last = max(fresh_rows) if fresh_rows else None
        current = status(latest, last, datetime.now(timezone.utc))
        self.send_json(HTTPStatus.OK, {'device_id': 'device-01', 'status': current, 'stale': current != 'online',
                                       'last_fresh_received_at': last, 'latest_reading': latest})

    def readings(self, q):
        try:
            end = datetime.fromisoformat(q['end'][0]) if 'end' in q else datetime.now(timezone.utc)
            start = datetime.fromisoformat(q['start'][0]) if 'start' in q else end - timedelta(hours=24)
            limit, offset = int(q.get('limit', ['100'])[0]), int(q.get('offset', ['0'])[0])
        except ValueError:
            return self.send_json(*validation_error('Invalid query parameter', ('query',)))
        if not 1 <= limit <= 1000 or offset < 0:
            return self.send_json(*validation_error('Invalid limit/offset', ('query',)))
        if not start.tzinfo or not end.tzinfo or start >= end or end - start > timedelta(days=30):
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY,
                                  {'detail': 'Use timezone-aware start < end and a range of at most 30 days'})
        items = [r for r in self.store.rows if start <= r['measured_at'] < end]
        page = items[offset:offset + limit + 1]
        more = len(page) > limit
        self.send_json(HTTPStatus.OK, {'items': page[:limit], 'start': start, 'end': end, 'limit': limit,
                                       'offset': offset, 'next_offset': offset + limit if more else None})

    def save_profile(self, existing):
        err, body = check_profile(self.body())
        if err:
            return self.send_json(err, body)
        s = self.store
        if any(p['name'] == body['name'] and (not existing or p['id'] != existing['id']) for p in s.profiles.values()):
            return self.send_json(HTTPStatus.CONFLICT, {'detail': 'Profile name already exists'})
        now = datetime.now(timezone.utc)
        if existing:
            existing.update(body, updated_at=now)
            if s.active and s.active['profile_id'] == existing['id']:
                s.active['activated_at'] = now          # editing the active profile restarts evaluation
            return self.send_json(HTTPStatus.OK, existing)
        pid = str(uuid.uuid4())
        s.profiles[pid] = {'id': pid, 'workspace_id': 'studio-01', **body, 'created_at': now, 'updated_at': now}
        return self.send_json(HTTPStatus.CREATED, s.profiles[pid])

    def alerts(self):
        s = self.store
        if not s.active:
            return self.send_json(HTTPStatus.OK, {'items': [], 'scope': 'current profile activation'})
        profile = s.profiles[s.active['profile_id']]
        rows = sorted((r for r in s.rows if r['received_at'] >= s.active['activated_at']),
                      key=lambda r: (r['received_at'], r['reading_id']))
        self.send_json(HTTPStatus.OK, {'items': evaluate_alerts(rows, profile, s.active['activated_at']),
                                       'scope': 'current profile activation (mock)'})

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def do_PUT(self):
        self.route('PUT')

    def do_DELETE(self):
        self.route('DELETE')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--port', type=int, default=8090)
    ap.add_argument('--token', default='demo-token', help='account API key exchanged for JWTs')
    ap.add_argument('--jwt-ttl', type=int, default=900, help='JWT lifetime in seconds (the real API uses 15 minutes)')
    ap.add_argument('--seed', type=int, default=4)
    ap.add_argument('--no-gap', action='store_true', help='do not simulate a 40-minute outage in the history')
    ap.add_argument('--offline', action='store_true', help='stop readings 12 minutes ago (offline status demo)')
    ap.add_argument('--demo', action='store_true', help='preload example profiles, one active for 3 hours')
    args = ap.parse_args(argv)
    Handler.store = Store(args.seed, not args.no_gap, args.offline, args.demo)
    Handler.token = args.token
    Handler.jwt_key = secrets.token_hex(32).encode()     # new signing key per run
    Handler.jwt_ttl = timedelta(seconds=args.jwt_ttl)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Mock DesignSpace API + dashboard: http://127.0.0.1:{args.port}  (API key: {args.token})', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
