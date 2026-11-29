# Task #8 — Frontend dashboard

Web dashboard for DesignSpace. It **displays the workspace data** and **sends configuration** (activity profiles and the active profile) through the [Task #6 REST API](../api/README.md). It is the "Web Dashboard" container from the [C4 architecture](../../docs/architecture/README.md) and covers the dashboard use cases in the [business context](../../BUSINESS_CONTEXT.md).

![Dashboard with an active profile and alerts](docs/dashboard-desktop.png)

## What it shows and does

| Feature | Business requirement | API used |
| --- | --- | --- |
| Sign in with the provisioned API key, exchanged for a short-lived JWT (Task #10) | US-08 private workspace data | `POST /api/v1/auth/token`, `GET /api/v1/workspace` |
| Sensor status: online / offline with time of last reading / waiting | UC-05, US-07 | `GET W/devices/{device_id}` |
| Current light (lx), temperature (°C), humidity (%) with timestamps, compared with the active profile (In range / Too low / Too high) | US-02 | same |
| After the sensor goes offline, the last values are marked **Not current** | US-02 (no stale data shown as current) | same (`stale`) |
| 24-hour charts for each measurement; the preferred range is shaded; missing intervals stay **empty gaps**, never zero | UC-04, US-06 | `GET W/devices/{device_id}/readings` (all pages) |
| Create, edit and delete activity profiles, with the same validation as the API (min < max, sensor limits) | UC-02, US-03 | `GET/POST W/profiles`, `PUT/DELETE W/profiles/{id}` |
| Activate or deactivate a profile; exactly one is active | US-04 | `PUT/DELETE W/active-profile` |
| Alerts for five minutes outside the active range: ongoing or resolved, observed value, range and times | UC-03, US-05 | `GET W/alerts` |

`W` = `/api/v1/workspaces/{workspace_id}`. Data refreshes every 15 seconds and the history every minute, matching the polling interval in the C4 architecture. All times are shown in the workspace's time zone (`Europe/Warsaw`). Status is shown with text as well as colour. The layout works on laptop and phone screens.

![Mobile layout](docs/dashboard-mobile.png) ![Offline sensor: last values marked "Not current"](docs/dashboard-offline.png)

## How it fits the project

```mermaid
flowchart LR
    U[Designer's browser] -->|https://localhost:8443| N[Task 8: nginx<br/>static dashboard]
    N -->|/api/* proxied, same origin| A[Task 6: FastAPI]
    A --> P[(Task 5: PostgreSQL)]
    I[Task 5: ingest] --> P
    M[Task 3: Mosquitto] --> I
    D[Task 4: device simulator] --> M
```

- **No changes to Tasks #3–#6.** The dashboard only calls the existing API and uses its response formats exactly.
- nginx serves the files and forwards `/api/*` to the `api` container on the existing `designspace-api_web` Docker network, so the browser talks to one origin: no CORS settings and no extra open ports on the API.
- Plain HTML, CSS and JavaScript with no build step and no npm packages. It runs the same way on macOS and Windows, and nothing has to be installed besides Docker. The C4 diagram proposed React/TypeScript; for this prototype a dependency-free page was simpler to run and review.
- Since Bonus Task #10 the page is served over HTTPS (port 8443; 8080 redirects), and the API key is exchanged for a JWT. Only the JWT is kept in the tab's `sessionStorage`, and it is renewed before it expires; see the [Task #10 README](../../security/README.md). API text is inserted as text, never as HTML, and nginx sends a strict Content-Security-Policy.

Profiles set here are stored and evaluated by the backend, as in Task #6. The API does not yet forward the active profile to the device (see the Task #6 README); the Task #4 cloud console still configures the device's own LED. Synchronising the two is later integration work.

## Run with the real system

Start Tasks #3, #5 and #6 first, as described in their READMEs, and run `sh security/setup.sh` once (Task #10: HTTPS certificate, JWT key). Then, from the repository root:

```bash
docker compose -f services/frontend/compose.yaml up -d --wait
```

(Use `docker-compose` instead of `docker compose` if that is how the earlier tasks were started.)

1. Open **https://localhost:8443**. The certificate comes from the project CA; trust it as described in [Task #10](../../security/README.md#trust-the-project-ca-in-the-browser) or accept the warning once.
2. Paste the API key from `services/api/secrets/token` (on macOS: `pbcopy < services/api/secrets/token`).
3. To see live data, run the Task #4 simulator; a scenario makes alerts appear:

   ```bash
   docker compose -f infrastructure/mqtt/compose.yaml --profile tools run --rm device --scenario dim --interval 30
   ```

   Create and activate a profile such as *Sketching* (light 300–750 lx, 20–24 °C, 40–60 %). After five minutes of low light, a *Light too low* alert appears.

Stop the dashboard with `docker compose -f services/frontend/compose.yaml down`. This does not affect the API, database or broker.

### Manual checklist (real system)

| Check | Expected |
| --- | --- |
| Wrong API key | "This API key was not accepted" |
| Simulator running | Status "Sensor online", readings update every 15 s |
| Simulator stopped for over 5 min | "Sensor offline · last reading … ago", values marked "Not current" |
| Profile with min ≥ max | Form shows an error and nothing is sent |
| Duplicate profile name | "A profile with this name already exists" (API 409) |
| Activate profile + `dim` scenario | After 5 min: "Light too low — Ongoing" |
| Stop the scenario / light back in range | Alert becomes "Resolved" |

## Try it without Docker (mock API)

For development and a backup demo there is an in-memory stand-in for the Task #6 API. It needs Python 3.10+ and PyJWT (`pip install PyJWT`), because it issues and checks JWTs with the same code as the real API (`services/api/app/auth.py`). Its readings come from the Task #4 environment model and its alerts from the Task #6 rule engine (`services/api/app/logic.py`), so the behaviour matches the real system. Everything it shows is labelled as mock or simulated data.

```bash
python services/frontend/dev/mock_api.py           # empty workspace, live readings
python services/frontend/dev/mock_api.py --demo    # example profiles; "Sketching" active for 3 h, with alerts
python services/frontend/dev/mock_api.py --offline # sensor stopped 12 minutes ago
```

Open http://127.0.0.1:8090 and sign in with the API key `demo-token`. The 24-hour history includes a 40-minute simulated outage to show how gaps are drawn (`--no-gap` removes it).

## Tests

`dev/test_ui.py` drives the dashboard in Chromium (Playwright) against a fresh mock and checks the following:
- a wrong API key is rejected;
- the API key is exchanged for a JWT, the raw key and a tampered JWT are rejected by the API, and the key is never stored in the browser;
- the session survives a page reload, and the JWT is renewed automatically before it expires (with a second mock started with `--jwt-ttl 66`);
- status, readings and three charts appear, and the outage gap breaks the line;
- client-side validation works and a duplicate name returns 409;
- create, edit, delete, activate, switch and deactivate all work;
- the mobile layout renders, and sign-out works;
- the browser console shows no errors other than the expected 401 and 409.

```bash
pip install playwright PyJWT && playwright install chromium
python services/frontend/dev/mock_api.py                        # terminal 1
python services/frontend/dev/mock_api.py --port 8091 --jwt-ttl 66   # terminal 2 (renewal check)
python services/frontend/dev/test_ui.py http://127.0.0.1:8090 http://127.0.0.1:8091   # -> ALL UI CHECKS PASSED
```

The screenshots in `docs/` were taken from the mock. They show simulated data, not a real sensor.

## Files

| File | Purpose |
| --- | --- |
| `public/index.html`, `public/styles.css`, `public/app.js` | The dashboard |
| `nginx.conf`, `compose.yaml` | Docker web server and same-origin proxy to the API |
| `dev/mock_api.py` | API stand-in for development and backup demos |
| `dev/test_ui.py` | Browser test |
| `docs/*.png` | Screenshots |
