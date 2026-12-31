"""Bounded, local-only, closed-loop performance study of the actual read-only FastAPI service."""
import argparse
import asyncio
from collections import Counter
import csv
from datetime import datetime
from hashlib import file_digest
import ctypes
import json
import os
from pathlib import Path
import platform
import re
import subprocess
from time import perf_counter as clock

import aiohttp
import psutil

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / ".venv/Scripts/python.exe"
DATABASE = ROOT / "data/live/market.sqlite3"
INPUTS = [DATABASE, ROOT/"config/research_lab.json", ROOT/"data/insights/current.json",
          ROOT/"data/mining/current.json", ROOT/"data/forecasts/current.json"]
SERIES = [(47, 9), (29, 5), (63, 13), (98, 22)]
ROUTES = {
    "herbs": "herbs",
    "dashboard": "dashboard?herb_id={herb}&trend_range=1y",
    "trend": "prices/trend?series_id={sid}&start_date=2026-01-01&end_date=2026-12-26",
    "prices": "prices?series_id={sid}&page=1&page_size=50",
    "weekly": "predictions/{sid}",
    "alerts": "anomalies/report?series_id={sid}",
    "lab": "research/lab",
    "mining": "mining",
    "profile": "profile/{sid}",
    "research": "research",
}
MIB = 1024**2
# (phase, virtual users, warm-up seconds, measurement seconds)
PLAN = [(f"load{n}", n, 6, 35) for n in (10, 20, 50, 100)] + [
    ("soak", 100, 6, 180), ("recovery", 10, 4, 25)]


def now():
    return datetime.now().astimezone().isoformat()


def hashes():
    files = INPUTS + sorted((ROOT/"src/herb_price_pipeline").rglob("*.py")) + [ROOT/"scripts/serve_live_api.py"]
    result = {}
    for path in files:
        with path.open("rb") as f:
            result[path.relative_to(ROOT).as_posix()] = file_digest(f, "sha256").hexdigest()
    return result


def commit_free():
    # MEMORYSTATUSEX: two DWORDs followed by seven DWORDLONGs.
    fields = (ctypes.c_uint64 * 8)()
    fields[0] = ctypes.sizeof(fields)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(fields)):
        raise ctypes.WinError()
    return fields[4] / MIB


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def valid(key, payload, sid, herb):
    if key == "herbs":
        return isinstance(payload, list) and len(payload) == 30
    if key == "dashboard":
        return payload["herb"]["id"] == herb and bool(payload["trend"]["points"])
    if key == "trend":
        return len(payload["points"]) >= 300
    if key == "prices":
        return len(payload["items"]) == 50
    if key == "weekly":
        return bool(payload["points"]) and bool(payload["forecast"]["history"])
    if key == "alerts":
        return payload["series_id"] == sid and payload["evaluated_days"] > 0
    if key == "lab":
        return len(payload["series"]) == 28 and len(payload["comparison"]) >= 202
    if key == "mining":
        return bool(payload["analysis"]["rules"])
    if key == "profile":
        return payload["identity"]["series_id"] == sid and bool(payload["monthly"])
    if key == "research":
        return bool(payload["monthly"]) and len(payload["mapping"]) == 132
    raise KeyError(key)


def usage(proc):
    times = proc.cpu_times()
    return times.user+times.system


async def run_phase(out, base, service, name, users, warm, duration, *, bypass=False):
    folder = out/name
    folder.mkdir()
    client = psutil.Process()
    timeout = aiohttp.ClientTimeout(total=10, ceil_threshold=60)
    connector = aiohttp.TCPConnector(limit=users, limit_per_host=users)
    headers = {"Cache-Control": "no-cache"} if bypass else {}
    async with aiohttp.ClientSession(timeout=timeout, connector=connector, trust_env=False,
                                     headers=headers) as session:
        with (folder/"requests.csv").open("w", newline="", encoding="utf8") as fp, \
            (folder/"resources.csv").open("w", newline="", encoding="utf8") as fm:
            requests, resources = csv.writer(fp), csv.writer(fm)
            requests.writerow("vu,endpoint,sid,start_s,end_s,ms,http,status,bytes".split(","))
            resources.writerow(("second,active,cpu,rss,private,threads,handles,client_cpu,client_rss,"
                                "host_cpu,host_memory,available,lag_ms,commit_free").split(","))
            counts = Counter()
            start = clock() + warm
            deadline = start + duration
            active = 0

            async def monitor():
                previous = clock()
                a, b = usage(service), usage(client)
                psutil.cpu_percent(None)
                low = 0
                for tick in range(1, warm+duration+1):
                    target = start - warm + tick
                    await asyncio.sleep(max(0, target-clock()))
                    current = clock()
                    factor = 100 / (current-previous) / psutil.cpu_count()
                    x, y = usage(service), usage(client)
                    mem, vm = service.memory_info(), psutil.virtual_memory()
                    row = (tick-warm, active, (x-a)*factor, mem.rss/MIB, mem.private/MIB,
                           service.num_threads(), service.num_handles(), (y-b)*factor,
                           client.memory_info().rss/MIB, psutil.cpu_percent(None), vm.percent,
                           vm.available/MIB, (current-target)*1000, commit_free())
                    resources.writerow([round(v, 4) for v in row])
                    previous, a, b = current, x, y
                    low = low+1 if vm.available/MIB < 200 else 0
                    if low >= 3 or row[-1] < 3072 or mem.private/MIB > 1536:
                        raise RuntimeError("Low system memory. Stopping the test.")
                    if tick % 30 == 0:
                        print(name, tick-warm, counts, round(vm.available/MIB), flush=True)
                        fp.flush()
                        fm.flush()

            async def worker(uid):
                i = 0
                nonlocal active
                while clock() < deadline:
                    key = list(ROUTES)[(uid+i) % len(ROUTES)]
                    pair = SERIES[(uid + i//len(ROUTES)) % len(SERIES)]
                    active += 1
                    row = await fetch(session, base, start, key, *pair)
                    active -= 1
                    requests.writerow([uid, *row])
                    if row[2] >= 0:
                        counts[row[6]] += 1
                    i += 1

            async with asyncio.TaskGroup() as group:
                group.create_task(monitor())
                for uid in range(users):
                    group.create_task(worker(uid))
            print(name, "done", counts, flush=True)


async def fetch(session, base, origin, key, sid, herb):
    url = base + ROUTES[key].format(sid=sid, herb=herb)
    before = clock()
    code, size = 0, 0
    try:
        async with session.get(url, allow_redirects=False) as response:
            code = response.status
            content = await response.read()
            size = len(content)
            status = "http_error"
            if code == 200:
                try:
                    status = "ok" if valid(key, json.loads(content), sid, herb) else "schema"
                except (LookupError, ValueError, TypeError):
                    status = "schema"
    except TimeoutError:
        status = "timeout"
    except (aiohttp.ClientError, OSError) as exc:
        status = type(exc).__name__
    after = clock()
    return [key, sid, round(before-origin, 7), round(after-origin, 7),
            round((after-before)*1000, 4), code, status, size]


async def study(out, base, proc, meta):
    async def probe(label, pairs):
        rows = []
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10, ceil_threshold=60)) as session:
            for pair in pairs:
                for key in ROUTES:
                    rows.append(await fetch(session, base, origin, key, *pair))
        write(out/(label+".json"), rows)
        failures = [row for row in rows if row[6] != "ok"]
        print(label, len(rows), "failed", failures[:10], flush=True)
        if failures and label == "before":
            raise ValueError("Probe failed")
    origin = clock()
    await probe("before", SERIES)
    for name, users, warm, duration in meta["plan"]:
        print(now(), name, flush=True)
        meta["phases"][name] = {"start": now(), "pid": proc.pid}
        write(out/"metadata.json", meta)
        await run_phase(out, base, proc, name, users, warm, duration,
                        bypass=meta["cache_check"] == "bypass")
        meta["phases"][name]["drained"] = now()
        await asyncio.sleep(5)
    await probe("after", SERIES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache-check", choices=["normal", "bypass"],
                        help="Only run an isolated 100-user phase, optionally sending Cache-Control: no-cache.")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        brand = winreg.QueryValueEx(key, "ProcessorNameString")[0]
    plan = PLAN if not args.cache_check else [("load100", 100, 6, 35)]
    meta = dict(plan=plan, cache_check=args.cache_check, routes=ROUTES, series=SERIES, start=now(), phases={}, host=platform.platform(),
                cpu=brand, cores=psutil.cpu_count(False), threads=psutil.cpu_count(),
                ram=psutil.virtual_memory().total, python=platform.python_version(),
                psutil=psutil.__version__, aiohttp=aiohttp.__version__, hashes=hashes(),
                server_versions=subprocess.check_output([str(SERVER), "-c",
                    "import importlib.metadata as m, sys;print(sys.version);"
                    "print({k:m.version(k) for k in ['uvicorn','fastapi','sqlalchemy','anyio']})"], text=True))
    write(out/"metadata.json", meta)
    err = out/"server.log"
    with err.open("wb") as log, (out/"access.log").open("wb") as access:
        env = {k:v for k,v in os.environ.items() if not k.startswith("HERB_")}
        child = subprocess.Popen([str(SERVER), "-B", "-X", "utf8", "scripts/serve_live_api.py",
                                  "--port", "0", "--workspace", str(out/"workspace")], cwd=ROOT,
                                 creationflags=subprocess.CREATE_NO_WINDOW, stdout=access, stderr=log, env=env)
        root = psutil.Process(child.pid)
        try:
            import time
            for _ in range(300):
                logs = err.read_text(encoding="utf8", errors="replace")
                pid = re.search(r"Started server process \[(\d+)\]", logs)
                port = re.search(r"running on http://127\.0\.0\.1:(\d+)", logs)
                if port and pid:
                    break
                if child.poll() is not None:
                    raise RuntimeError(logs)
                time.sleep(.1)
            if not port or not pid:
                raise RuntimeError(logs)
            service = psutil.Process(int(pid[1]))
            assert service in [root, *root.children(recursive=True)]
            meta["port"] = int(port[1])
            asyncio.run(study(out, f"http://127.0.0.1:{port[1]}/api/v1/", service, meta))
        finally:
            if child.poll() is None:
                for sub in root.children(recursive=True):
                    if sub.is_running():
                        sub.terminate()
                if root.is_running():
                    root.terminate()
            child.wait(timeout=10)
            meta["end"] = now()
            write(out/"metadata.json", meta)
    meta["inputs_unchanged"] = meta["hashes"] == hashes()
    write(out/"metadata.json", meta)


if __name__ == "__main__":
    main()
