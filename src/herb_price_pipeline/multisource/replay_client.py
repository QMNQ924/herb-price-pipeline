"""Resume interrupted collections by replaying verified successful responses."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import httpx

from .client import PublicClient
from .storage import checked_path, digest


def _key(url, params, depth):
    return (url, "POST" if params is not None else "GET",
            json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":")), depth)


class ReplayClient(PublicClient):
    def __init__(self, directories, **kwargs):
        self.responses, self.replay_parents = {}, []
        for directory in directories:
            root = Path(directory).resolve()
            original = (root / "manifest.json").read_bytes()
            manifest = json.loads(original)
            if manifest.get("status") == "blocked":
                raise ValueError("blocked collections cannot be resumed through replay")
            for entry in manifest["requests"]:
                content = checked_path(root, entry["raw_path"]).read_bytes()
                if (digest(content) != entry["sha256"]
                        or manifest["artifacts"].get(entry["raw_path"]) != entry["sha256"]):
                    raise ValueError("replayed raw artifact hash mismatch")
                if entry["http_status"] != 200:
                    continue
                fetched = datetime.fromisoformat(entry["fetched_at"])
                if fetched.tzinfo is None:
                    raise ValueError("replayed fetched_at must contain a timezone")
                key = _key(entry["url"], entry.get("params"), entry.get("encode_uri_depth", 0))
                if entry.get("method") != key[1]:
                    raise ValueError("replayed request method differs from parameters")
                self.responses[key] = (content, entry, manifest["run_id"])
            if (root / "manifest.json").read_bytes() != original:
                raise ValueError("replay parent changed during verification")
            self.replay_parents.append(dict(path=str(root), run_id=manifest["run_id"],
                                           manifest_sha256=digest(original)))
        super().__init__(**kwargs)

    def fetch(self, url, params=None, *, encode_depth=0, referer=None):
        cached = self.responses.get(_key(url, params, encode_depth))
        if cached is None:
            return super().fetch(url, params, encode_depth=encode_depth, referer=referer)
        content, entry, run_id = cached
        request = httpx.Request(entry["method"], url)
        return httpx.Response(200, content=content, request=request,
                              extensions=dict(original_fetched_at=entry["fetched_at"],
                                              replayed_from=dict(run_id=run_id, raw_path=entry["raw_path"],
                                                                 sha256=entry["sha256"])))
