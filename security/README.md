# Bonus Task #10 — Security

DesignSpace uses all three industry-standard techniques from the assignment:

| Requirement | Where | What it protects |
| --- | --- | --- |
| **TLS with MQTTS and HTTPS** | Broker listeners 8883/8884 (Task #3); dashboard on **https://localhost:8443** (Task #8) | Encrypts sensor data, commands, API keys, JWTs and dashboard data in transit; clients verify the server certificate |
| **mTLS with MQTTS** | Broker listener **8884**; device simulator (Task #4) | The device proves its identity with an X.509 client certificate instead of a password; only certificates signed by the project CA are accepted |
| **JWT authentication in the REST API** | `POST /api/v1/auth/token` and all `/api/v1` business routes (Task #6); dashboard sign-in (Task #8) | Business requests carry a short-lived, signed token instead of the long-lived account key |

```mermaid
flowchart LR
    D[Task 4 device<br/>X.509 cert CN=device-01] -->|MQTTS + mTLS :8884| M[Task 3 Mosquitto<br/>CA-verified, ACL]
    I[Task 5 ingest] -->|MQTTS + password :8883| M
    B[Browser] -->|HTTPS :8443<br/>API key once, then JWT| N[Task 8 nginx<br/>TLS termination]
    N -->|/api, Bearer JWT| A[Task 6 FastAPI<br/>verifies HS256 JWT]
    A --> P[(Task 5 PostgreSQL)]
```

## 1. TLS: MQTTS and HTTPS

**MQTTS** already existed in Task #3. The broker accepts only TLS (version 1.2 or later), anonymous access is disabled, plain MQTT on 1883 is closed, and clients verify the broker certificate against the project CA with host name checking. Task #10 keeps the same rules on the new mTLS listener.

**HTTPS** is new. The Task #8 nginx container now serves the dashboard on **8443** with:
- TLS 1.2/1.3;
- a server certificate for `localhost` / `127.0.0.1` (EC P-256, `serverAuth`, signed by the project CA);
- session tickets disabled.

Port 8080 only redirects to HTTPS (and answers the container health check). TLS ends at nginx; the request to the API then continues on the internal Docker network, as before. The Content-Security-Policy and other headers from Task #8 are unchanged, and API responses are sent with `Cache-Control: no-store`.

## 2. mTLS: device certificates on MQTTS

The broker has a second listener, **8884**, configured in `infrastructure/mqtt/config/mosquitto.conf`:

```
listener 8884
cafile /mosquitto/secrets/ca.crt
require_certificate true
use_identity_as_username true
```

- `require_certificate true`: a client without a certificate signed by the project CA is rejected during the TLS handshake.
- `use_identity_as_username true`: the certificate's **CN becomes the MQTT username**, so the existing ACL from Tasks #3 and #4 applies unchanged. `device-01` can still publish only its own telemetry, status and events, and read only its own config and commands. No password is sent or checked on this listener.
- `security/setup.sh` issues the device certificate: EC P-256 key, `CN=device-01`, `extendedKeyUsage=clientAuth`, valid for one year, signed by the Task #3 CA.
- The Task #4 simulator connects with `--auth mtls` (port 8884, `tls_set(ca_certs, certfile, keyfile)`). The Compose `device` service uses this by default. `--auth password` (port 8883) is still available.
- Server-side services (Task #5 ingestion, the cloud console) stay on 8883 with their own passwords: they run next to the broker, not in the field.

The private CA key stays in the ignored `infrastructure/mqtt/secrets/` folder. A leaked device certificate is revoked in this prototype by issuing a new CA and certificates (rerun the setups). A production system would add a certificate revocation list or short-lived certificates.

## 3. JWT for the REST API

Sign-in flow:

```
POST /api/v1/auth/token   {"api_key": "<services/api/secrets/token>"}
-> {"access_token": "<JWT>", "token_type": "bearer", "expires_in": 900}

GET /api/v1/workspace     Authorization: Bearer <JWT>
```

- **Algorithm:** HS256 (HMAC-SHA256) with a 256-bit random key in `services/api/secrets/jwt-signing-key`. The key never leaves the server and is not in Git.
- **Claims:**
  - `iss=designspace-api`, `aud=designspace-dashboard`;
  - `sub` = the account, plus `wid` (workspace) and `did` (device);
  - `iat`, `nbf`, `exp` (15 minutes; `JWT_TTL_MINUTES`);
  - a unique `jti`.
- **Verification** uses [PyJWT](https://pyjwt.readthedocs.io/), as in course exercise 17. The API:
  - accepts only HS256, which blocks `alg: none` and algorithm switching;
  - checks the signature, issuer, audience, expiry and not-before (30 s clock leeway);
  - requires all the claims above;
  - checks that the account, workspace and device still exist.

  Failures return `401` with `WWW-Authenticate: Bearer error="invalid_token"`.
- **The API key is now only a login credential.** Business routes reject it (401). It is stored only as a SHA-256 hash in `accounts.json` and compared in constant time.
- **Dashboard:** the API key typed at sign-in is exchanged for a JWT. Only the JWT is stored (in `sessionStorage`, for this tab); the key stays in memory to renew the JWT one minute before it expires. After a page reload the stored JWT is used until it expires; then the user signs in again.
- Workspace isolation from Task #6 is unchanged: the JWT's account decides which workspace and device are accessible, whatever the URL says.

## Set up

Run once after the existing setups of Tasks #3 and #6, from the repository root:

```bash
./infrastructure/mqtt/setup.sh     # Task #3 (only if not done before)
./services/api/setup.sh            # Task #6 (only if not done before)
sh security/setup.sh               # Task #10
```

The script uses OpenSSL and the Task #3 development CA, and creates:

| File (all ignored by Git) | Purpose |
| --- | --- |
| `infrastructure/mqtt/secrets/device-01.crt`, `device-01.key` | mTLS client certificate of device-01 |
| `services/frontend/secrets/tls/server.crt`, `server.key` | HTTPS certificate of the dashboard |
| `services/api/secrets/jwt-signing-key` | JWT signing key |

It is safe to rerun: existing files are kept.

Restart the changed services so they load the new configuration:

```bash
docker compose -f infrastructure/mqtt/compose.yaml up -d --wait broker
docker compose -f services/api/compose.yaml up -d --build --wait api
docker compose -f services/frontend/compose.yaml up -d --wait
docker compose -f infrastructure/mqtt/compose.yaml --profile tools run --build --rm device
```

Open **https://localhost:8443** and sign in with the API key from `services/api/secrets/token`.

### Trust the project CA in the browser

The certificate is signed by the project's own development CA, so the browser warns until you trust it. Either continue past the warning once, or import `infrastructure/mqtt/secrets/ca.crt`:

- **macOS:** `security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db infrastructure/mqtt/secrets/ca.crt`, or double-click it and set *Always Trust* in Keychain Access.
- **Windows:** `certutil -user -addstore Root ca.crt` (in the folder with the file), or double-click it → *Install Certificate* → *Current User* → *Trusted Root Certification Authorities*.

Remove it again when you are done with the project. A public deployment would use a certificate from a public CA, such as Let's Encrypt, for its real domain.

## Verify

```bash
# Tasks #3/#10: TLS, passwords, ACLs and mTLS (no certificate rejected, device-01 certificate accepted,
# ACL applied to the certificate identity)
docker compose -f infrastructure/mqtt/compose.yaml --profile tools run --build --rm client test

# Tasks #6/#10: JWT issued; wrong API key, raw API key, unsigned (alg none) and tampered tokens rejected
docker compose -f services/api/compose.yaml --profile tools run --build --rm check

# HTTPS: certificate trusted with the project CA, HTTP redirects to HTTPS
curl --cacert infrastructure/mqtt/secrets/ca.crt -I https://localhost:8443/
curl -I http://localhost:8080/

# JWT unit tests (expiry, leeway, wrong key, tampering, alg none/HS512, wrong issuer/audience,
# missing claims, removed account)
docker compose -f services/api/compose.yaml exec -T api python -m unittest -v test_auth.py
```

The dashboard's browser test (`services/frontend/dev/test_ui.py`) also covers the JWT sign-in, the rejection of the raw API key and tampered tokens, that the key is never stored, the session after reload, automatic renewal and expiry. See the [Task #8 README](../services/frontend/README.md#tests).

## Changes by task

| Task | Change |
| --- | --- |
| #3 MQTT | mTLS listener 8884, port published on localhost; integration test checks mTLS |
| #4 Device | `--auth mtls` with `--client-cert`/`--client-key`; Compose `device` uses mTLS |
| #6 API | `auth.py` (PyJWT), `POST /api/v1/auth/token`, JWT-only business routes, `test_auth.py`, integration check, `openapi.json` |
| #8 Dashboard | HTTPS on 8443 with redirect from 8080; API key → JWT sign-in with renewal; mock API issues JWTs |
| #9 Terraform | First boot runs `security/setup.sh`; tunnel to 8443; command to fetch the CA certificate |

## Limits

- One development CA signs the broker, device and dashboard certificates. Production would use separate CAs (or a managed PKI), certificate revocation and automatic renewal.
- HS256 suits a single API that both issues and verifies tokens. If other services had to verify tokens, an asymmetric algorithm (RS256/EdDSA) with a published public key would be better.
- JWTs cannot be revoked before they expire; the 15-minute lifetime limits the impact. Signing out removes the token from the browser.
- TLS ends at nginx. Traffic between containers stays on internal Docker networks without TLS, as documented in Task #5.

## References

- Course exercises [16-iot-certificates](https://github.com/lsawicki-cdv/course-iot-cloud-computing/tree/main/16-iot-certificates) (X.509, chain of trust) and [17-jwt-rest-api](https://github.com/lsawicki-cdv/course-iot-cloud-computing/tree/main/17-jwt-rest-api) (PyJWT, HS256)
- [Mosquitto configuration: require_certificate, use_identity_as_username](https://mosquitto.org/man/mosquitto-conf-5.html)
- [RFC 7519 — JSON Web Token](https://www.rfc-editor.org/rfc/rfc7519), [jwt.io](https://www.jwt.io/)
- [nginx HTTPS configuration](https://nginx.org/en/docs/http/configuring_https_servers.html)
