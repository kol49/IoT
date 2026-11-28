#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -e secrets ]; then
  echo 'secrets/ already exists; refusing to overwrite API credentials.' >&2
  exit 1
fi
umask 077
mkdir secrets
python3 - <<'PY'
import hashlib, json, secrets
from pathlib import Path
p=Path('secrets')
token=secrets.token_urlsafe(48)
(p/'token').write_text(token)
(p/'db-password').write_text(secrets.token_hex(32))
(p/'accounts.json').write_text(json.dumps([{'token_sha256':hashlib.sha256(token.encode()).hexdigest(),
 'account_id':'designer-01','workspace_id':'studio-01','device_id':'device-01',
 'workspace_name':'DesignSpace studio','timezone':'Europe/Warsaw'}]))
PY
printf '%s\n' 'Created private API token, token hash configuration, and DB password.'
