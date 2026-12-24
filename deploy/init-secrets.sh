#!/usr/bin/env bash
# Fills the generated secrets in deploy/.env.production (only the ones that
# are still empty, so re-running never rotates a live secret). Run on the
# server, from deploy/, after copying env.production.example.
set -euo pipefail
cd "$(dirname "$0")"
ENV_FILE=.env.production
[[ -f $ENV_FILE ]] || { echo "Create $ENV_FILE first: cp env.production.example $ENV_FILE" >&2; exit 1; }
umask 077
chmod 600 "$ENV_FILE"

get() { grep -E "^$1=" "$ENV_FILE" | head -1 | cut -d= -f2-; }
set_if_empty() {
  local key=$1 value=$2
  if [[ -z "$(get "$key")" ]]; then
    # Values are [A-Za-z0-9_-] only, safe for sed.
    sed -i "s|^$key=.*|$key=$value|" "$ENV_FILE"
    echo "generated $key"
  fi
}
rand_hex() { openssl rand -hex "$1"; }

set_if_empty DJANGO_SECRET_KEY "$(openssl rand -base64 60 | tr -dc 'A-Za-z0-9' | head -c 64)"
set_if_empty POSTGRES_PASSWORD "$(rand_hex 24)"
set_if_empty REDIS_PASSWORD "$(rand_hex 24)"
if [[ -z "$(get DJANGO_ADMIN_URL)" ]]; then
  set_if_empty DJANGO_ADMIN_URL "ops-$(rand_hex 8)/"
fi

if [[ -z "$(get VAPID_PRIVATE_KEY)" ]]; then
  keys=$(docker run --rm python:3.12-slim-bookworm sh -c 'pip install -q cryptography >/dev/null 2>&1 && python -c "
import base64
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
b = lambda x: base64.urlsafe_b64encode(x).rstrip(b\"=\").decode()
k = ec.generate_private_key(ec.SECP256R1())
print(b(k.private_numbers().private_value.to_bytes(32, \"big\")))
print(b(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)))
"')
  set_if_empty VAPID_PRIVATE_KEY "$(sed -n 1p <<<"$keys")"
  set_if_empty VAPID_PUBLIC_KEY "$(sed -n 2p <<<"$keys")"
fi

echo
echo "Admin will be at: https://$(get API_HOST)/$(get DJANGO_ADMIN_URL)"
missing=$(grep -E '^(ACME_EMAIL|STRIPE_SECRET_KEY|STRIPE_PUBLISHABLE_KEY|TWILIO_ACCOUNT_SID|TWILIO_AUTH_TOKEN|TWILIO_VERIFY_SERVICE_SID)=$' "$ENV_FILE" | cut -d= -f1 || true)
if [[ -n $missing ]]; then
  echo "Still empty (fill by hand before deploying):"; echo "$missing" | sed 's/^/  /'
fi
