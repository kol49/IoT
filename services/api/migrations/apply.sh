#!/bin/sh
set -eu
export PGPASSWORD="$(cat /run/secrets/admin_password)"
api_password=$(cat /run/secrets/api_password)
psql -v ON_ERROR_STOP=1 -v api_password="$api_password" -f /migrations/001-api.sql
