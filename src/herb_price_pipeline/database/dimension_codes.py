from __future__ import annotations

import hashlib


def generated_dimension_code(prefix: str, name: str) -> str:
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"
