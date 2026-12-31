#!/bin/sh
# Creates ./secrets and .env once. Existing values are never overwritten.
set -eu
cd "$(dirname "$0")/.."
mkdir -p secrets
random() { head -c 32 /dev/urandom | base64 | tr '+/' '-_'; }
[ -f secrets/db_password ] || random | tr -d '=\n' > secrets/db_password
[ -f secrets/app_key ] || random | tr -d '\n' > secrets/app_key
chmod 700 secrets
chmod 644 secrets/db_password secrets/app_key   # read by non-root container users; the directory is private
[ -f .env ] || cp .env.example .env
echo "Gotowe. Zrób kopię zapasową secrets/app_key."
