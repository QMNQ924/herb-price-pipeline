FROM python:3.13.7-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.lock ./
COPY pyproject.toml README.md ./
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
COPY config ./config

RUN python -m pip install --no-cache-dir -c requirements.lock "setuptools==80.9.0" \
    && python -m pip install --no-cache-dir --no-build-isolation -c requirements.lock .

RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app

USER app

CMD ["herb-db", "verify"]
