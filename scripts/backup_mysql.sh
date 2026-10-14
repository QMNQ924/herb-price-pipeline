#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
backup_dir="$repo_root/backups/mysql"

cd "$repo_root"
mkdir -p "$backup_dir"
umask 077

database="$(docker compose exec -T mysql printenv MYSQL_DATABASE | tr -d '\r')"
if [[ -z "$database" ]]; then
  echo "MYSQL_DATABASE is not available inside the mysql container" >&2
  exit 1
fi

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_file="$backup_dir/${database}_${timestamp}.sql.gz"
temporary_file="$backup_dir/.${database}_${timestamp}.sql.gz.tmp"
trap 'rm -f "$temporary_file"' EXIT

docker compose exec -T mysql sh -c \
  'exec mysqldump --single-transaction --routines --events --no-tablespaces --default-character-set=utf8mb4 -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"' \
  | gzip -9 > "$temporary_file"

if [[ ! -s "$temporary_file" ]]; then
  echo "Backup output is empty" >&2
  exit 1
fi
gzip -t "$temporary_file"
mv "$temporary_file" "$backup_file"
trap - EXIT

find "$backup_dir" -type f -name '*.sql.gz' -mtime +6 -delete
echo "Backup created: $backup_file"
