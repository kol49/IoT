#!/bin/sh
# Task #10 — create the extra credentials for mTLS, HTTPS and JWT.
# Run once after infrastructure/mqtt/setup.sh (Task #3) and services/api/setup.sh (Task #6).
# Safe to rerun: files that already exist are kept, so running services are not disturbed.
set -eu
cd "$(dirname "$0")/.."

MQTT=infrastructure/mqtt/secrets
WEB=services/frontend/secrets/tls
API=services/api/secrets
DAYS=365

for f in "$MQTT/ca.crt" "$MQTT/ca.key"; do
  [ -f "$f" ] || { echo "Missing $f - run infrastructure/mqtt/setup.sh first (Task #3)." >&2; exit 1; }
done
[ -d "$API" ] || { echo "Missing $API - run services/api/setup.sh first (Task #6)." >&2; exit 1; }
command -v openssl >/dev/null || { echo 'OpenSSL is required.' >&2; exit 1; }

umask 077
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# issue NAME SUBJECT_CN EXTENSIONS KEY_OUT CERT_OUT
# EC P-256 key and a certificate signed by the project development CA from Task #3.
issue() {
  printf '%s\n' "$3" > "$TMP/$1.ext"
  openssl ecparam -name prime256v1 -genkey -noout -out "$TMP/$1.key" 2>/dev/null
  openssl req -new -key "$TMP/$1.key" -subj "/CN=$2/O=DesignSpace" -out "$TMP/$1.csr" 2>/dev/null
  openssl x509 -req -in "$TMP/$1.csr" -CA "$MQTT/ca.crt" -CAkey "$MQTT/ca.key" \
    -set_serial "0x$(openssl rand -hex 16)" -days "$DAYS" -sha256 \
    -extfile "$TMP/$1.ext" -out "$TMP/$1.crt" 2>/dev/null
  openssl verify -CAfile "$MQTT/ca.crt" "$TMP/$1.crt" >/dev/null
  mv "$TMP/$1.key" "$4"
  mv "$TMP/$1.crt" "$5"
  # The enclosing secrets/ directories stay private (0700); containers read these files.
  chmod 644 "$4" "$5"
}

# 1. mTLS: X.509 client certificate for device-01. Its CN becomes the MQTT username on port 8884.
if [ -f "$MQTT/device-01.crt" ]; then
  echo "kept    $MQTT/device-01.crt"
else
  issue device-01 device-01 \
'basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=clientAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer' "$MQTT/device-01.key" "$MQTT/device-01.crt"
  echo "created $MQTT/device-01.crt (mTLS client certificate, CN=device-01)"
fi

# 2. HTTPS: server certificate for the dashboard on https://localhost:8443.
mkdir -p "$WEB"
chmod 700 services/frontend/secrets "$WEB"
if [ -f "$WEB/server.crt" ]; then
  echo "kept    $WEB/server.crt"
else
  issue web localhost \
'basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer' "$WEB/server.key" "$WEB/server.crt"
  echo "created $WEB/server.crt (HTTPS certificate for localhost)"
fi

# 3. JWT: 256-bit random HMAC key that signs API access tokens. Never leaves the server.
if [ -f "$API/jwt-signing-key" ]; then
  echo "kept    $API/jwt-signing-key"
else
  openssl rand -hex 32 > "$API/jwt-signing-key"
  chmod 644 "$API/jwt-signing-key"
  echo "created $API/jwt-signing-key (JWT signing key)"
fi

printf '%s\n' "Done. Trust $MQTT/ca.crt in your browser to open https://localhost:8443 without a warning."
