# Task #5 validation — 2026-11-28

## Friend's changes pulled and checked

Fast-forwarded local `main` from `5d25363` to `a731c16` (Task #4 device simulator and MQTT commands). Existing untracked screenshot folders were preserved and excluded from this task's commit.

- All 16 device unit tests passed in the simulator container.
- Updated MQTT integration checks passed, including command delivery, acknowledgements, and device ACL restrictions.
- The Task #4 simulator was then run against the new storage service: three readings with non-null sequence numbers were stored and queried successfully.

This was a compatibility and runtime check for storage integration, not an exhaustive audit of every simulator failure mode.

## Storage runtime checks

Environment: Apple Silicon Mac, Colima/Docker, PostgreSQL **17.12** from `postgres:17-alpine`, Python 3.12, Psycopg 3.3.9, Paho MQTT 2.1.0.

| Check | Observed result |
| --- | --- |
| Compose configuration and initialization | Passed; PostgreSQL healthy, consumer subscribed. |
| MQTT → validated SQL INSERT | Passed. |
| Duplicate UUID delivered twice | Exactly one stored row. |
| One-day-old reading | Stored with its original measurement time. |
| Humidity >100, wrong workspace, NaN, non-boolean simulated flag, naive timestamp, >30-day-old timestamp | Rejected; no rows inserted. |
| 24-hour history query | Returned the current valid test reading. |
| Application DELETE and CREATE TABLE | Denied. |
| Direct SQL humidity violation | Rejected by the database CHECK constraint. |
| Database container recreation, keeping the volume | Original test reading still present. |
| Task #4 simulator | Three sequential simulated readings stored. |
| Custom-format backup and isolated restore | Six rows in both source and restored database. |
| Secret and backup paths | Excluded by Git ignore rules. |

Integration output:

```text
PASS: MQTT -> PostgreSQL; duplicate suppression; historical reading; invalid payload rejection
PASS: history query; restricted application role; SQL measurement constraint
ALL STORAGE CHECKS PASSED
```

The broker, database, and consumer were left running. The short-lived simulator used for validation was stopped and removed. The restored verification database is named `designspace_restore_task5_20261128`; the live database was not replaced.

## Limits

No cloud deployment, production load test, real sensor hardware, or multi-user isolation test was performed. Retention is an explicit maintenance command and is not scheduled automatically. Database-outage redelivery is implemented using commit-before-ack and a persistent MQTT session, but a prolonged outage and queue exhaustion were not exercised. A backup on the same Mac is not an off-site backup.
