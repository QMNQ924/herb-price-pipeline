from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_backup_script_creates_compressed_consistent_dump_with_retention() -> None:
    script = (ROOT / "scripts" / "backup_mysql.sh").read_text(encoding="utf-8")

    assert "set -euo pipefail" in script
    assert "backups/mysql" in script
    assert "mysqldump" in script
    assert "--single-transaction" in script
    assert "--routines" in script
    assert "--events" in script
    assert "gzip" in script
    assert "-mtime +6" in script
    assert "docker compose exec -T mysql" in script


def test_restore_script_requires_explicit_database_confirmation() -> None:
    script = (ROOT / "scripts" / "restore_mysql.sh").read_text(encoding="utf-8")

    assert "set -euo pipefail" in script
    assert "CONFIRM_RESTORE" in script
    assert '"${CONFIRM_RESTORE:-}" != "$database"' in script
    assert "*.sql.gz" in script
    assert "gzip -t" in script
    assert "gzip -dc" in script
    assert "docker compose exec -T mysql" in script
    assert "mysql" in script


def test_shell_scripts_are_forced_to_lf_for_linux_deployments() -> None:
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")

    assert "*.sh text eol=lf" in attributes.splitlines()
