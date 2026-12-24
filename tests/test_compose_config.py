import re
from pathlib import Path

import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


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

    assert environment["MYSQL_DATABASE"] == "${MYSQL_DATABASE:?MYSQL_DATABASE is required}"
    assert environment["MYSQL_USER"] == "${MYSQL_USER:?MYSQL_USER is required}"
    assert environment["MYSQL_PASSWORD"] == "${MYSQL_PASSWORD:?MYSQL_PASSWORD is required}"
    assert environment["MYSQL_ROOT_PASSWORD"] == (
        "${MYSQL_ROOT_PASSWORD:?MYSQL_ROOT_PASSWORD is required}"
    )


def test_python_services_use_the_same_required_database_configuration() -> None:
    document = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))

    for service_name in ("app", "api"):
        environment = document["services"][service_name]["environment"]
        assert environment["MYSQL_DATABASE"] == (
            "${MYSQL_DATABASE:?MYSQL_DATABASE is required}"
        )
        assert environment["MYSQL_USER"] == "${MYSQL_USER:?MYSQL_USER is required}"
        assert environment["MYSQL_PASSWORD"] == (
            "${MYSQL_PASSWORD:?MYSQL_PASSWORD is required}"
        )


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
    assert "FROM python:3.13.7-slim-bookworm" in dockerfile


def test_api_service_is_private_healthy_and_waits_for_mysql() -> None:
    document = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    service = document["services"]["api"]

    assert service["build"]["context"] == "."
    assert service["image"] == "herb-price-api:0.1.0"
    assert "ports" not in service
    assert service["depends_on"]["mysql"]["condition"] == "service_healthy"
    assert service["restart"] == "unless-stopped"
    assert service["environment"]["WEB_CONCURRENCY"] == "${UVICORN_WORKERS:-2}"
    assert service["command"] == [
        "uvicorn",
        "herb_price_pipeline.api.app:app",
        "--host",
        "0.0.0.0",
        "--port",
        "8000",
    ]
    healthcheck = " ".join(service["healthcheck"]["test"])
    assert "/api/v1/health" in healthcheck


def test_nginx_is_the_only_public_http_entrypoint_and_waits_for_api() -> None:
    document = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    services = document["services"]
    service = services["nginx"]

    assert service["build"] == {"context": ".", "dockerfile": "web/Dockerfile"}
    assert service["image"] == "herb-price-web:0.1.0"
    assert service["ports"] == ["${HTTP_PORT:-80}:80"]
    assert service["depends_on"]["api"]["condition"] == "service_healthy"
    assert service["restart"] == "unless-stopped"
    assert "ports" not in services["api"]
    assert "ports" not in services["app"]
    assert services["mysql"]["ports"] == ["127.0.0.1:3306:3306"]


def test_runtime_images_use_exact_version_tags() -> None:
    api_dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    web_dockerfile = (ROOT / "web" / "Dockerfile").read_text(encoding="utf-8")

    assert api_dockerfile.splitlines()[0] == "FROM python:3.13.7-slim-bookworm"
    assert "FROM node:22.20.0-alpine3.22 AS build" in web_dockerfile
    assert "FROM nginx:1.29.2-alpine3.22 AS runtime" in web_dockerfile
    assert "RUN npm ci" in web_dockerfile
    assert "COPY --from=build /app/dist /usr/share/nginx/html" in web_dockerfile
    assert (
        "COPY deploy/nginx/default.conf /etc/nginx/conf.d/default.conf"
        in web_dockerfile
    )
    assert not re.search(
        r"FROM\s+\S+:(?:latest|[0-9]+|[0-9]+\.[0-9]+)(?:\s|$)",
        web_dockerfile,
    )
    assert "USER app" in api_dockerfile


def test_python_image_uses_locked_dependencies_with_mysql_rsa_support() -> None:
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    lock_path = ROOT / "requirements.lock"

    assert '"PyMySQL[rsa]>=1.1,<2"' in project
    assert lock_path.is_file()
    lock_lines = [
        line.strip()
        for line in lock_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    requirements = [Requirement(line) for line in lock_lines]
    assert requirements
    assert all(
        len(requirement.specifier) == 1
        and next(iter(requirement.specifier)).operator == "=="
        for requirement in requirements
    )
    locked = {
        canonicalize_name(requirement.name): requirement
        for requirement in requirements
    }
    assert set(locked) == {
        "alembic",
        "annotated-doc",
        "annotated-types",
        "anyio",
        "certifi",
        "cffi",
        "click",
        "colorama",
        "cryptography",
        "fastapi",
        "greenlet",
        "h11",
        "httpcore",
        "httptools",
        "httpx",
        "idna",
        "mako",
        "markupsafe",
        "pycparser",
        "pydantic",
        "pydantic-core",
        "pymysql",
        "python-dotenv",
        "pyyaml",
        "setuptools",
        "sniffio",
        "sqlalchemy",
        "starlette",
        "typing-extensions",
        "typing-inspection",
        "uvicorn",
        "uvloop",
        "watchfiles",
        "websockets",
        "xlsxwriter",
    }
    assert str(locked["setuptools"].specifier) == "==80.9.0"
    assert str(locked["xlsxwriter"].specifier) == "==3.2.9"

    colorama_marker = locked["colorama"].marker
    uvloop_marker = locked["uvloop"].marker
    assert colorama_marker is not None
    assert colorama_marker.evaluate({"sys_platform": "win32"})
    assert not colorama_marker.evaluate({"sys_platform": "linux"})
    assert uvloop_marker is not None
    assert uvloop_marker.evaluate(
        {
            "sys_platform": "linux",
            "platform_python_implementation": "CPython",
        }
    )
    assert not uvloop_marker.evaluate(
        {
            "sys_platform": "win32",
            "platform_python_implementation": "CPython",
        }
    )
    assert not uvloop_marker.evaluate(
        {
            "sys_platform": "linux",
            "platform_python_implementation": "PyPy",
        }
    )

    assert "COPY requirements.lock ./" in dockerfile
    dependency_install = (
        "RUN python -m pip install --no-cache-dir -r requirements.lock"
    )
    project_install = (
        "RUN python -m pip install --no-cache-dir --no-deps "
        "--no-build-isolation ."
    )
    assert dependency_install in dockerfile
    assert (
        dockerfile.index(dependency_install)
        < dockerfile.index("COPY src ./src")
        < dockerfile.index(project_install)
    )


def test_docker_context_excludes_all_secret_environment_variants() -> None:
    ignore_lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()

    assert ".env*" in ignore_lines
    assert "!.env.example" in ignore_lines
    assert ".codex-tmp" in ignore_lines


def test_nginx_preserves_api_uri_and_supports_spa_routes() -> None:
    configuration = (ROOT / "deploy" / "nginx" / "default.conf").read_text(
        encoding="utf-8"
    )

    assert "location /api/" in configuration
    assert "proxy_pass http://api:8000;" in configuration
    assert "proxy_pass http://api:8000/;" not in configuration
    assert "proxy_set_header Host $host;" in configuration
    assert (
        "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;"
        in configuration
    )
    assert "try_files $uri $uri/ /index.html;" in configuration


def test_nginx_applies_public_cache_compression_and_rate_limits() -> None:
    configuration = (ROOT / "deploy" / "nginx" / "default.conf").read_text(
        encoding="utf-8"
    )

    assert "gzip on;" in configuration
    assert (
        "limit_req_zone $binary_remote_addr zone=api_limit:10m rate=10r/s;"
        in configuration
    )
    assert "limit_req zone=api_limit burst=20 nodelay;" in configuration
    assert "limit_req_status 429;" in configuration
    assert "add_header Cache-Control \"no-store\" always;" in configuration
    assert "proxy_no_cache 1;" in configuration
    assert "expires 1y;" in configuration
    assert 'add_header Cache-Control "public, immutable";' in configuration
    assert "location = /index.html" in configuration
    assert (
        'add_header Cache-Control "no-store, no-cache, must-revalidate" always;'
        in configuration
    )


def test_example_environment_exposes_http_port_and_worker_override() -> None:
    environment = (ROOT / ".env.example").read_text(encoding="utf-8")

    assert "HTTP_PORT=80" in environment.splitlines()
    assert "UVICORN_WORKERS=2" in environment.splitlines()
