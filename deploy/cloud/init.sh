#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$root"
if [ "$(id -u)" != 0 ]; then echo 'Run with sudo sh deploy/cloud/init.sh'; exit 1; fi
for dir in public; do
  if [ -L "$dir" ]; then echo "Refusing symlink: $dir"; exit 1; fi
done
umask 077
python3 -I maintenance.py init "$@"
if [ ! -f .env ]; then cp .env.example .env; chmod 600 .env; fi
# The capability-restricted gateway needs ordinary read access to these public
# bind mounts. Keep this separate from the private state and key permissions.
chmod 644 Caddyfile
mkdir -p public
chmod 755 public
find public -maxdepth 1 -type f \( -name '*.apk' -o -name '*.sha256' -o -name 'README*' \) -exec chmod 644 {} +
echo 'Prepared private state. Edit deploy/cloud/.env with the real domain.'
echo 'Then: docker compose --env-file deploy/cloud/.env -f deploy/cloud/compose.yml up -d --build'
echo 'Create your account: docker compose --env-file deploy/cloud/.env -f deploy/cloud/compose.yml exec app python -m backend.cloud_admin'
