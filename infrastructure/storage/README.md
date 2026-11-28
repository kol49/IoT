# Task #5 — Data Storage infrastructure

**Docker-based PostgreSQL** stores DesignSpace sensor readings from the Task #4 simulator. This is one of the assignment's permitted infrastructure options. The implementation includes a persistent database volume, schema and indexes, credentials outside Git, a restricted application account, an MQTT consumer, integration tests, and backup/restore instructions.

## Architecture

```mermaid
flowchart LR
    D[Task 4 device simulator] -->|MQTT TLS, QoS 1| M[Task 3 Mosquitto]
    M -->|Durable subscription| I[Telemetry consumer]
    I -->|Validated INSERT, transaction| P[(PostgreSQL 17)]
    P --- V[Named Docker volume]
    P -->|pg_dump| B[Local backup file]
```

The consumer acknowledges each QoS 1 message **after the database transaction commits**. Redelivery is deduplicated by `reading_id`. Its persistent MQTT session expires after 24 hours disconnected; broker queue limits still apply. A DB outage causes the consumer to restart without acknowledging the failed write. Invalid payloads are logged without their contents and acknowledged so they do not block the stream.

The database has no published host port and belongs only to an internal Docker network. SQL traffic inside that development network is not TLS-encrypted; MQTT traffic is TLS-encrypted. This is a local development setup, not a production deployment with high availability, off-site backups, or tenant-level authorization. The DB application role can select and insert in the single workspace, but cannot delete, alter schema, or administer users. The consumer currently reuses the existing MQTT `backend` credential, which also has Task #4 command permissions.

## Start

Prerequisites: Docker/Colima, standalone `docker-compose` (or replace it with `docker compose`), OpenSSL, and the Task #3 MQTT credentials. All commands below run from the repository root unless shown otherwise.

```bash
# If Colima is stopped:
colima start
# First-time MQTT setup only, if its secrets/ folder does not exist:
# ./infrastructure/mqtt/setup.sh

docker-compose -f infrastructure/mqtt/compose.yaml up -d --wait broker
./infrastructure/storage/setup.sh     # once; refuses to overwrite credentials

docker-compose -f infrastructure/storage/compose.yaml up -d --build
docker-compose -f infrastructure/storage/compose.yaml ps
docker-compose -f infrastructure/storage/compose.yaml logs --tail 30 ingest
```

Wait for `READY: subscribed to telemetry` in the consumer log. The database should be `healthy`. Database initialization scripts run only when `pg-data` is empty; changing the SQL file does not migrate an existing database. Future schema changes need migrations. Never delete the volume merely to apply a schema edit to valuable data.

Start the friend's simulator:

```bash
docker-compose -f infrastructure/mqtt/compose.yaml --profile tools run --build --rm device --interval 5
```

Stop the simulator with Ctrl+C. Storage and MQTT continue running independently.

## Query and validate

```bash
docker-compose -f infrastructure/storage/compose.yaml --profile tools run --build --rm check

docker-compose -f infrastructure/storage/compose.yaml exec -T db \
  psql -U postgres -d designspace -c \
  "SELECT measured_at, device_id, illuminance_lux, temperature_c, humidity_percent
   FROM telemetry WHERE measured_at >= now() - interval '24 hours'
   ORDER BY measured_at DESC LIMIT 10;"
```

The check publishes synthetic readings through MQTT, verifies committed rows, duplicate suppression, historical timestamps, and rejection of invalid readings. It also checks SQL constraints and denied application permissions. Test rows are marked `simulated=true` and remain in history for inspection; the check does not delete existing data.

## Schema and rules

| Field | PostgreSQL type / rule |
| --- | --- |
| `reading_id` | UUID primary key; duplicate delivery leaves the first record unchanged. |
| `workspace_id`, `device_id` | Fixed to the MVP's `studio-01` and `device-01`; payload must match its authorized MQTT topic. |
| `measured_at` | `timestamptz`; original device timestamp, including replayed readings. |
| `received_at` | `timestamptz`; assigned by PostgreSQL when first committed. |
| `sequence` | Optional nonnegative bigint; compatible with both Task #3 and Task #4 messages. |
| `illuminance_lux` | Finite number between 0 and 65535. |
| `temperature_c` | Finite number between −40 and 125. |
| `humidity_percent` | Finite number between 0 and 100. |
| `simulated` | Required boolean. |

The consumer rejects timestamps without a time zone, more than five minutes into the future, or more than 30 days old. Indexes support per-device history and time-based maintenance. Missing readings are absent rows, not zero values. The table stores measurements only: users, profiles, commands, alerts, and a browser API remain outside this task.

## Retention

The planned retention window is 30 days. Run the maintenance command explicitly:

```bash
./infrastructure/storage/prune.sh
```

This deletes readings whose `measured_at` is older than 30 days. It is **not automatically scheduled** in this development setup; schedule it daily when deploying. The application role cannot perform this deletion. Run it only when the retention policy is intended.

## Persistence, backup and restore

`pg-data` survives container restart, recreation, and `docker-compose down`. `down -v` deletes that volume and its data; use only for an intentional reset.

Create a custom-format dump (ignored by Git):

```bash
./infrastructure/storage/backup.sh
```

Restore into a **new** database for verification, leaving the live database intact:

```bash
cd infrastructure/storage
# Replace the dump filename with the one printed by backup.sh.
docker-compose exec -T db createdb -U postgres designspace_restore_check
docker-compose exec -T db pg_restore -U postgres -d designspace_restore_check \
  --no-owner --no-privileges --exit-on-error < backups/designspace-TIMESTAMP.dump
docker-compose exec -T db psql -U postgres -d designspace_restore_check \
  -c 'SELECT count(*) FROM telemetry;'
```

Use a fresh destination database for each restore attempt. A dump includes the schema and data but not PostgreSQL roles or their passwords. Restoring to a new server requires creating suitable roles and grants separately. Local backups share the Mac's failure domain; copy encrypted backups to a separate location for real operational use.

Credentials are in `secrets/admin-password` and `secrets/app-password` and excluded from Git. Do not rerun setup to rotate passwords on an existing database: initialization variables do not change existing roles. Rotate using `ALTER ROLE` through an administrator session and update the matching secret, then recreate the consumer.

## Reference exercises

The supplied course links were renamed upstream. Reviewed current equivalents:

- [Azure Blob Storage / static website exercise](https://github.com/lsawicki-cdv/course-iot-cloud-computing/tree/main/8-storage-static-website): provision storage and verify stored content.
- [Azure Cosmos DB / NoSQL exercise](https://github.com/lsawicki-cdv/course-iot-cloud-computing/tree/main/9-storage-nosql): provision a database, keep credentials outside code, and write/query records.

PostgreSQL was selected because Docker already runs the project and SQL supports its time-series history queries. No Azure resources or charges are required.

Implementation references: [official PostgreSQL Docker image](https://hub.docker.com/_/postgres), [Psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html).

## Validation evidence

See [VALIDATION.md](VALIDATION.md) for the completed simulator, storage, persistence, permissions, and backup/restore checks and their limits.
