# Task #6 validation — 2026-11-28

Executed against the existing local Colima/Docker PostgreSQL installation from Task #5.

| Check | Result |
| --- | --- |
| Migration on existing database | Passed; existing telemetry preserved. |
| Migration applied a second time | Passed without table recreation or data deletion. |
| Docker API readiness | Healthy; host request to localhost:8000 returned `{"status":"ready"}`. |
| Missing bearer token | HTTP 401. |
| Foreign workspace and device paths | HTTP 404. |
| Latest status and bounded historical readings | Passed. |
| Invalid dates, pagination, and measurement ranges | HTTP 422. |
| Profile create/read/update/delete | Passed, including 201 and 204 responses. |
| Duplicate profile name | HTTP 409. |
| Repeated activation | Idempotent; activation timestamp unchanged. |
| Alert endpoint | Returns current activation's event list. |
| Domain rules | All seven unit tests passed inside Docker. |
| OpenAPI | Exported from the running server to `openapi.json`. |

HTTP integration result:

```text
PASS: health, auth, workspace isolation, device status, bounded history
PASS: profile CRUD, validation, unique names, activation, alerts
ALL API CHECKS PASSED
```

Rule tests cover sustained five-minute deviations, short deviations, gap resets, recovery and subsequent alerts, stale/out-of-order readings, activation resets, and the five-minute offline boundary. Timing tests use deterministic synthetic timestamps rather than a five-minute wall-clock wait.

The API was left running. It is a local development service with provisioned bearer-token authentication; no production HTTPS, account signup, device pairing, multi-customer load test, or background notification delivery is claimed. Profile CRUD and alerts use PostgreSQL; graphical dashboard and MQTT profile synchronization remain later work.
