#!/bin/sh
set -eu
app_password=$(cat /run/secrets/app_password)
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=app_password="$app_password" <<'SQL'
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE USER designspace_app PASSWORD :'app_password';
CREATE TABLE telemetry (
    reading_id uuid PRIMARY KEY,
    workspace_id text NOT NULL CHECK (workspace_id = 'studio-01'),
    device_id text NOT NULL CHECK (device_id = 'device-01'),
    measured_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    sequence bigint CHECK (sequence >= 0),
    illuminance_lux double precision NOT NULL CHECK (illuminance_lux BETWEEN 0 AND 65535),
    temperature_c double precision NOT NULL CHECK (temperature_c BETWEEN -40 AND 125),
    humidity_percent double precision NOT NULL CHECK (humidity_percent BETWEEN 0 AND 100),
    simulated boolean NOT NULL,
    CHECK (measured_at <= received_at + interval '5 minutes')
);
CREATE INDEX telemetry_device_time ON telemetry (workspace_id, device_id, measured_at DESC);
CREATE INDEX telemetry_retention_time ON telemetry (measured_at);
GRANT CONNECT ON DATABASE designspace TO designspace_app;
GRANT USAGE ON SCHEMA public TO designspace_app;
GRANT SELECT, INSERT ON telemetry TO designspace_app;
SQL
