#!/bin/sh
# Explicit maintenance operation: delete telemetry outside the 30-day window.
set -eu
cd "$(dirname "$0")"
docker-compose exec -T db psql -U postgres -d designspace -v ON_ERROR_STOP=1 \
  -c "DELETE FROM telemetry WHERE measured_at < now() - interval '30 days';"
