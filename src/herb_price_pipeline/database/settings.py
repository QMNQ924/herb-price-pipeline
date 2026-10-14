from __future__ import annotations

import os
import re
from dataclasses import dataclass

from sqlalchemy import URL


_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")


class SettingsError(ValueError):
    """Raised when database environment variables are invalid."""


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    database: str
    user: str
    password: str

    @classmethod
    def from_env(cls) -> DatabaseSettings:
        values = {
            name: os.getenv(name, "").strip()
            for name in (
                "MYSQL_HOST",
                "MYSQL_PORT",
                "MYSQL_DATABASE",
                "MYSQL_USER",
                "MYSQL_PASSWORD",
            )
        }
        for name, value in values.items():
            if not value:
                raise SettingsError(f"{name} is required")

        for name in ("MYSQL_DATABASE", "MYSQL_USER"):
            if not _IDENTIFIER_PATTERN.fullmatch(values[name]):
                raise SettingsError(f"{name} must contain only letters, digits, or underscores")

        if values["MYSQL_USER"].lower() == "root":
            raise SettingsError("root cannot be used as the application database user")

        try:
            port = int(values["MYSQL_PORT"])
        except ValueError as exc:
            raise SettingsError("MYSQL_PORT must be an integer") from exc
        if not 1 <= port <= 65535:
            raise SettingsError("MYSQL_PORT must be between 1 and 65535")

        return cls(
            host=values["MYSQL_HOST"],
            port=port,
            database=values["MYSQL_DATABASE"],
            user=values["MYSQL_USER"],
            password=values["MYSQL_PASSWORD"],
        )

    @property
    def url(self) -> URL:
        return URL.create(
            "mysql+pymysql",
            username=self.user,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
            query={"charset": "utf8mb4"},
        )
