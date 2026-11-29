# Task #6 — Docker web server with REST API

FastAPI + Uvicorn serve the DesignSpace business workflows on top of the existing PostgreSQL telemetry store. The web server is a Docker service. No Azure deployment is needed for this permitted assignment option.

## Start

From the repository root, with Tasks #3 and #5 running:

```bash
./services/api/setup.sh                          # first run only
docker-compose -f services/api/compose.yaml --profile tools run --rm migrate
docker-compose -f services/api/compose.yaml up -d --build --wait api
```

The migration creates profile tables and a dedicated API database role without replacing telemetry. It is safe to rerun. The API role can read telemetry and manage profile tables; it is not a database administrator. Reusing a new password secret on an existing installation requires rerunning this migration and recreating the API.

Open [Swagger UI](http://localhost:8000/docs) or [OpenAPI JSON](http://localhost:8000/openapi.json). The service binds to `127.0.0.1:8000`. Public health checks and API documentation contain no workspace readings; business endpoints require authentication.

The generated account API key is in `services/api/secrets/token`. Since Bonus Task #10 it is only a login credential: exchange it at `POST /api/v1/auth/token` for a short-lived **JWT** and send that JWT as the bearer token (in Swagger: run *Create Token*, then paste `access_token` into **Authorize**). Run `sh security/setup.sh` once before starting the API; it creates the JWT signing key. Do not commit either. Server authentication uses SHA-256 key hashes in `accounts.json`; the raw key is not mounted into the server. See [Task #10](../../security/README.md#3-jwt-for-the-rest-api).

Example from a local terminal:

```bash
API_KEY="$(cat services/api/secrets/token)"
JWT="$(curl --fail -s -H 'Content-Type: application/json' -d "{\"api_key\": \"$API_KEY\"}" \
  http://localhost:8000/api/v1/auth/token | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
curl --fail -H "Authorization: Bearer $JWT" http://localhost:8000/api/v1/workspace
curl --fail -H "Authorization: Bearer $JWT" \
  'http://localhost:8000/api/v1/workspaces/studio-01/devices/device-01/readings?limit=10'
unset API_KEY JWT
```

Port 8000 is plain HTTP on loopback for development and Swagger. Browsers reach the API through the Task #8 dashboard over HTTPS (Task #10). Database communication remains on the internal Docker network, as in Task #5.

## Endpoints

Business routes are prefixed with `/api/v1`. `W` below means `/workspaces/{workspace_id}`.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/workspace` | Authenticated account's provisioned workspace and device. |
| GET | `W/devices/{device_id}` | Latest measurement, online/offline/waiting status, stale flag. |
| GET | `W/devices/{device_id}/readings` | Timestamped history with start/end, limit and offset. |
| GET / POST | `W/profiles` | List or create personal activity profiles. |
| GET / PUT / DELETE | `W/profiles/{profile_id}` | Read, replace or delete a profile. |
| GET / DELETE | `W/active-profile` | Read or clear the selected profile. |
| PUT | `W/active-profile/{profile_id}` | Activate one profile; repeated activation is idempotent. |
| GET | `W/alerts` | Sustained deviation events for the current profile activation. |
| GET | `/health/live`, `/health/ready` (no `/api/v1`) | Process and database/schema health. |

Creation returns `201` with a Location header; deletion returns `204`. Invalid ranges or query parameters return `422`; duplicate profile names return `409`; missing resources or resources outside the caller's workspace return `404`; missing/invalid authentication returns `401`.

Example profile body:

```json
{
  "name": "Sketching",
  "ranges": {
    "illuminance_lux": {"min": 300, "max": 750},
    "temperature_c": {"min": 20, "max": 24},
    "humidity_percent": {"min": 40, "max": 60}
  }
}
```

These are example personal preferences, not universal professional requirements.

## Business rules and scope

- Every business request is authenticated and scoped to the configured account's workspace/device. A caller cannot select another workspace by changing its URL.
- This prototype provisions one account, workspace and device through setup, matching the existing single-workspace MQTT and storage configuration. Public account signup, password login, and device pairing are not implemented; the token represents the provisioned account. Do not treat this as a complete multi-tenant identity system.
- History defaults to the last 24 hours. Timestamps use time zones; each query spans at most 30 days and returns at most 1,000 records per page. Follow `next_offset` for the remainder. Missing readings remain absent rather than being filled with zeroes. The workspace's preferred display time zone is included in its metadata; timestamps are returned as ISO 8601 values.
- A reading is considered fresh if its measurement and receipt timestamps differ by at most 60 seconds. Offline status begins five minutes after the last fresh receipt. Replaying old measurements does not make a device online.
- The latest measurement remains visible while offline with `stale=true`. With no readings, the API reports `waiting` and a null latest reading.
- Profiles require all three measurement ranges, finite numbers, minimum < maximum, and values within the simulated sensor's supported limits. One profile can be active per workspace. Editing an active profile or selecting another profile resets evaluation; repeating the same activation does not reset it.
- Alert calculation uses measurement timestamps in receipt order. Five continuous minutes outside a range create one stable event ID per measurement/deviation. Gaps longer than 60 seconds reset pending timers. Duplicate or older timestamps and stale buffered measurements do not advance timers. A fresh in-range reading resolves an existing event.
- Alerts are calculated when requested from the current activation and retained telemetry. They are not background push notifications or a permanent alert archive; switching profiles clears the current view. Once a confirmed alert exists, a connectivity gap does not fabricate a recovery.
- The API manages server-side preferences. It does not publish profile changes to the Task #4 simulator; the existing cloud console remains the device-configuration tool. Device configuration synchronization and a graphical dashboard are later integration work.

## Verify

```bash
docker-compose -f services/api/compose.yaml --profile tools run --build --rm check
docker-compose -f services/api/compose.yaml exec -T api python -m unittest -v test_logic.py
```

The HTTP check creates and deletes one uniquely named profile and temporarily activates it. If a profile was previously selected, the check restores that selection, starting a new evaluation period. Run this in a development workspace.

The rules tests cover five-minute timing, duplicate suppression, short deviations, gap resets, recovery, stale/out-of-order data, profile activation, and offline status.

```bash
docker-compose -f services/api/compose.yaml logs --tail 50 api
docker-compose -f services/api/compose.yaml down
```

Stopping this project does not stop PostgreSQL or MQTT. Existing telemetry is not deleted.

## Course references

Reviewed the current [App Service exercise](https://github.com/lsawicki-cdv/course-iot-cloud-computing/tree/main/5-paas-web-app) (renamed from `5-paas-app-service`) and [Functions exercise](https://github.com/lsawicki-cdv/course-iot-cloud-computing/tree/main/10-faas-functions). They demonstrate Python HTTP handlers and cloud hosting. This project uses the assignment's Docker option with FastAPI for typed REST validation and generated OpenAPI documentation.

See [FastAPI security documentation](https://fastapi.tiangolo.com/tutorial/security/) for framework authentication support. Runtime validation results are recorded in [VALIDATION.md](VALIDATION.md).
