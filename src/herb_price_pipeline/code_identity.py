"""Stable source-tree identity captured before package submodules are imported."""

from __future__ import annotations

import hashlib
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parent


def source_tree_sha256(package_root: Path = PACKAGE_ROOT) -> str:
    """Hash every Python source path and content in a package tree deterministically."""

    root = Path(package_root).resolve()
    digest = hashlib.sha256()
    paths = sorted(
        root.rglob("*.py"),
        key=lambda path: path.relative_to(root).as_posix(),
    )
    if not paths:
        raise ValueError("package source tree contains no Python files")
    for path in paths:
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        content_hash = hashlib.sha256(path.read_bytes()).digest()
        digest.update(content_hash)
    return digest.hexdigest()
