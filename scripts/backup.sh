#!/bin/sh
# Nightly database backup on the server, kept for 14 days.
# crontab -e:  30 3 * * * /path/to/sewasetu-assistant/scripts/backup.sh
set -e
cd "$(dirname "$0")/.."
mkdir -p backups
docker compose exec -T db pg_dump -U sewasetu sewasetu | gzip > "backups/sewasetu-$(date +%Y%m%d-%H%M).sql.gz"
find backups -name 'sewasetu-*.sql.gz' -mtime +14 -delete
