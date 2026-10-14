#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
backup_dir="$repo_root/backups/mysql"
env_file="$repo_root/.env"

if [[ $# -ne 1 ]]; then
  echo "Usage: CONFIRM_RESTORE=<database> $0 backups/mysql/<file>.sql.gz" >&2
  exit 2
fi
if [[ ! -f "$env_file" ]]; then
  echo "Missing deployment environment file: $env_file" >&2
  exit 1
fi

database="$(sed -n 's/^MYSQL_DATABASE=//p' "$env_file" | tail -n 1 | tr -d '\r')"
database="${database%\"}"
database="${database#\"}"
database="${database%\'}"
database="${database#\'}"
if [[ -z "$database" ]]; then
  echo "MYSQL_DATABASE is missing from .env" >&2
  exit 1
fi
if [[ "${CONFIRM_RESTORE:-}" != "$database" ]]; then
  echo "Restore refused. Set CONFIRM_RESTORE to the configured database name." >&2
  exit 2
fi

case "$1" in
  /*) requested_file="$1" ;;
  *) requested_file="$repo_root/$1" ;;
esac
if [[ "$requested_file" != *.sql.gz || ! -f "$requested_file" ]]; then
  echo "Restore input must be an existing .sql.gz file" >&2
  exit 2
fi

backup_root="$(realpath "$backup_dir")"
backup_file="$(realpath "$requested_file")"
case "$backup_file" in
  "$backup_root"/*.sql.gz) ;;
  *)
    echo "Restore input must be inside $backup_dir" >&2
    exit 2
    ;;
esac

gzip -t "$backup_file"
cd "$repo_root"
gzip -dc "$backup_file" | docker compose exec -T mysql sh -c \
  'exec mysql --binary-mode=1 -u"$MYSQL_USER" -p"$MYSQL_PASSWORD" "$MYSQL_DATABASE"'
echo "Restore completed for database: $database"
