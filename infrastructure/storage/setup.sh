#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -e secrets ]; then
  echo 'secrets/ already exists; credentials were not overwritten.' >&2
  exit 1
fi
umask 077
mkdir secrets
openssl rand -hex 32 > secrets/admin-password
openssl rand -hex 32 > secrets/app-password
# Postgres initializes as an unprivileged UID; directory stays host-private.
chmod 644 secrets/admin-password secrets/app-password
printf '%s\n' 'Generated local database passwords in ignored secrets/.'
