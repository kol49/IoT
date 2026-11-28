#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p backups
file="backups/designspace-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker-compose exec -T db pg_dump -U postgres -d designspace -Fc > "$file.tmp"
mv "$file.tmp" "$file"
printf '%s\n' "$file"
