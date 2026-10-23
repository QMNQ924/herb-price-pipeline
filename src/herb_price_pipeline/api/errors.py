from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict


class PublicError(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: dict[str, Any]


class PublicErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: PublicError


@dataclass
class ApiError(Exception):
    status_code: int
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def error_payload(error: ApiError) -> PublicErrorEnvelope:
    return PublicErrorEnvelope(
        error=PublicError(
            code=error.code,
            message=error.message,
            details=error.details,
        )
    )
