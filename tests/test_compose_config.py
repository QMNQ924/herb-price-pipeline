from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_mysql_compose_service_is_pinned_private_and_persistent() -> None:
    document = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    service = document["services"]["mysql"]

    assert service["image"] == "mysql:8.4.11"
    assert service["ports"] == ["127.0.0.1:3306:3306"]
    assert all("0.0.0.0" not in value for value in service["ports"])
    assert service["restart"] == "unless-stopped"
    assert service["healthcheck"]["test"]
    assert "mysql_data:/var/lib/mysql" in service["volumes"]
    assert document["volumes"]["mysql_data"] is None


def test_compose_references_environment_for_all_passwords() -> None:
    document = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    environment = document["services"]["mysql"]["environment"]

    assert environment["MYSQL_DATABASE"] == "${MYSQL_DATABASE}"
    assert environment["MYSQL_USER"] == "${MYSQL_USER}"
    assert environment["MYSQL_PASSWORD"] == "${MYSQL_PASSWORD}"
    assert environment["MYSQL_ROOT_PASSWORD"] == "${MYSQL_ROOT_PASSWORD}"


def test_mysql_configuration_limits_memory_and_connections() -> None:
    configuration = (ROOT / "deploy" / "mysql" / "my.cnf").read_text(
        encoding="utf-8"
    )

    assert "innodb_buffer_pool_size=384M" in configuration
    assert "max_connections=50" in configuration
    assert "character-set-server=utf8mb4" in configuration
    assert "slow_query_log=ON" in configuration


def test_database_tooling_runs_in_a_non_public_python_container() -> None:
    document = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    service = document["services"]["app"]
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert service["build"]["context"] == "."
    assert service["profiles"] == ["tools"]
    assert "ports" not in service
    assert "./data:/app/data:ro" in service["volumes"]
    assert service["depends_on"]["mysql"]["condition"] == "service_healthy"
    assert "FROM python:3.13-slim" in dockerfile
