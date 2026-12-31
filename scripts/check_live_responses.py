"""Verify public API payloads for a frozen read-only snapshot without opening a socket."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeat", type=int, default=0,
                        help="Also verify repeated public reads and a temporary reader's workspace")
    args = parser.parse_args()
    root = args.source.resolve()
    sys.path.insert(0, str(root/"scripts"))
    import serve_live_api as service

    results = {}
    for key in list(os.environ):
        if key.startswith("HERB_"):
            del os.environ[key]

    def verify(app, **options):
        with TestClient(app, raise_server_exceptions=True) as c:
            def sample(path, expected=200):
                url = "/api/v1/"+path
                start = perf_counter()
                first = c.get(url)
                elapsed = (perf_counter()-start)*1000
                body = first.json()
                if first.status_code != expected:
                    raise ValueError((url, first.status_code, str(body)[:140]))
                canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, allow_nan=False)
                results[url] = {"status": expected, "sha256": sha256(canonical.encode()).hexdigest(),
                                "ms": round(elapsed, 4)}
                return body

            herbs = sample("herbs")
            publication = sample("research")
            for h in herbs:
                sample(f"dashboard?herb_id={h['id']}&trend_range=1y")
            for herb in (9,5,13,22):
                for window in ("1m","3m","all"):
                    sample(f"dashboard?herb_id={herb}&trend_range={window}")
            for period in ("7d","30d"):
                sample(f"rankings?period={period}")
            for item in publication["mapping"]:
                sample(f"profile/{item['series_id']}")
            sample("profile/99999999",404)
            sample("dashboard?herb_id=99999999",404)
            sample("dashboard?herb_id=9&trend_range=bad",422)
            if args.repeat:
                for sid in (47, 29, 63, 98):
                    for route in ("prices", "prices/summary", "prices/trend", "anomalies", "anomalies/report"):
                        sample(f"{route}?series_id={sid}")
                    sample(f"predictions/{sid}")
                for route in ("mining", "research/lab", "predictions/status", "herbs/9/filters"):
                    sample(route)

                def repeat(path):
                    sample(path)
                    url = "/api/v1/" + path
                    timings = []
                    for index in range(args.repeat + 1):
                        headers = {"Cache-Control": "no-cache"} if index == args.repeat else {}
                        start = perf_counter()
                        response = c.get(url, headers=headers)
                        elapsed = (perf_counter() - start) * 1000
                        canonical = json.dumps(response.json(), ensure_ascii=False, sort_keys=True, allow_nan=False)
                        if response.status_code != 200 or sha256(canonical.encode()).hexdigest() != results[url]["sha256"]:
                            raise ValueError(f"Response differs on repeat {index} of {url}")
                        timings.append(round(elapsed, 4))
                    results[url].update(bypass_ms=timings.pop(), repeated_ms=timings, median_ms=median(timings))
                    print(path, results[url], flush=True)

                repeat("predictions/status")
                # Registration writes only to the new, isolated benchmark workspace.
                c.post("/api/v1/workspace/register", headers={"X-Herb-Client": "web"},
                       json={"name": "压测读者", "password": secrets.token_urlsafe(20)}).raise_for_status()
                repeat("workspace")

    workspace = args.output.resolve().parent/("workspace_"+args.output.stem)
    if args.repeat < 0 or (args.repeat and (workspace.exists() or args.output.exists())):
        parser.error("--repeat needs a non-negative count and new output and workspace paths")
    with patch.object(service.uvicorn, "run", verify), patch.object(
        sys, "argv", ["serve_live_api.py", "--workspace", str(workspace)]
    ):
        service.main()
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    print(root.name, len(results), "checks completed", flush=True)


if __name__ == "__main__":
    main()
