BEGIN;
SELECT pg_advisory_xact_lock(6001);
SELECT 'CREATE ROLE designspace_api LOGIN' WHERE NOT EXISTS
  (SELECT FROM pg_roles WHERE rolname='designspace_api') \gexec
ALTER ROLE designspace_api PASSWORD :'api_password';
CREATE TABLE IF NOT EXISTS api_profiles (
 id uuid PRIMARY KEY,
 workspace_id text NOT NULL,
 name text NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 40),
 ranges jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (workspace_id, name)
);
CREATE TABLE IF NOT EXISTS api_active_profile (
 workspace_id text PRIMARY KEY,
 profile_id uuid REFERENCES api_profiles(id) ON DELETE CASCADE,
 activated_at timestamptz NOT NULL DEFAULT now()
);
GRANT USAGE ON SCHEMA public TO designspace_api;
GRANT SELECT ON telemetry TO designspace_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON api_profiles, api_active_profile TO designspace_api;
COMMIT;
