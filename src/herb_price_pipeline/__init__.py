"""Auditable herb-price collection and feature engineering package."""

from .code_identity import source_tree_sha256


# Capture this before importing any feature, collector, or database submodule.
# A later disk-tree mismatch means the process is executing already-loaded code
# that no longer corresponds to the source files a manifest would identify.
IMPORTED_SOURCE_TREE_SHA256 = source_tree_sha256()


__all__ = ["IMPORTED_SOURCE_TREE_SHA256"]
