"""Start the local-only edition, or verify generation without publishing a brief."""

import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager

import httpx

from serve_live_api import ROOT, live_engine
from herb_price_pipeline.api import alerts, workspace
from herb_price_pipeline.database.session import create_session_factory

RUNTIME = ROOT / ".codex-tmp/ollama-local"
URL = "http://127.0.0.1:11434"


@contextmanager
def local_model(model):
    process = None
    with httpx.Client(base_url=URL, timeout=httpx.Timeout(45, connect=5), trust_env=False) as client:
        try:
            try:
                catalog = client.get("/api/tags")
            except httpx.ConnectError:
                exe = RUNTIME / "bin/ollama.exe"
                if not exe.is_file():
                    raise SystemExit("未找到便携运行包，请先启动安装了所选模型的 Ollama。")
                home = RUNTIME / "profile"
                home.mkdir(exist_ok=True)
                env = dict(os.environ, OLLAMA_MODELS=str(RUNTIME / "models"),
                           OLLAMA_HOST="127.0.0.1:11434", OLLAMA_NO_CLOUD="1",
                           USERPROFILE=str(home), HOME=str(home), OLLAMA_KEEP_ALIVE="2m")
                with (RUNTIME / "server.log").open("ab") as log:
                    process = subprocess.Popen(
                        [str(exe), "serve"], cwd=RUNTIME, env=env, stdout=log,
                        stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                for _ in range(60):
                    if process.poll() is not None:
                        raise SystemExit("模型服务启动失败，请查看 .codex-tmp/ollama-local/server.log")
                    try:
                        catalog = client.get("/api/tags")
                        break
                    except httpx.ConnectError:
                        time.sleep(0.25)
                else:
                    raise SystemExit("模型服务启动超时")
            catalog.raise_for_status()
            names = {item["name"] for item in catalog.json()["models"]}
            if model not in names and model + ":latest" not in names:
                raise SystemExit(f"当前 Ollama 未安装 {model}，请检查本地模型目录和端口。")
            yield
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def check():
    engine = live_engine(ROOT / "data/live/market.sqlite3")
    try:
        with create_session_factory(engine)() as session:
            day, facts, context = alerts.facts(session, ROOT / "data")
        start = time.monotonic()
        result = alerts.generate(day, facts, context)
        print(result["text"], result["notice"], sep="\n", flush=True)
        print(f"生成耗时 {time.monotonic() - start:.2f} 秒，仅预览，未发布。")
        return 0 if result["mode"] == "local" else 1
    finally:
        engine.dispose()


def serve(port, demo):
    command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/serve_live_api.py"),
               "--port", str(port)]
    if not (ROOT / "web/dist/index.html").is_file():
        raise SystemExit("请在 web 目录执行 npm run build")
    print(f"AI 行情问答 http://127.0.0.1:{port}/assistant", flush=True)
    print(f"单品种分析 http://127.0.0.1:{port}/prices?herb=9&series=47", flush=True)
    print(f"本地工作台 http://127.0.0.1:{port}/workspace", flush=True)
    if not demo:
        return subprocess.call(command, cwd=ROOT)
    temp = ROOT / ".codex-tmp"
    temp.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="brief-demo-", dir=temp) as directory:
        root = Path(directory)
        workspace.initialize(root)
        password = secrets.token_urlsafe(12)
        salt = secrets.token_bytes(16)
        with closing(workspace.connect(root)) as db, db:
            db.execute("INSERT INTO users(name,salt,digest,role) VALUES(?,?,?,?)",
                       ("演示分析员", salt, workspace.derive(password, salt), "analyst"))
        print(f"隔离演示 · 用户名 演示分析员 · 本次密码 {password}", flush=True)
        print("演示发布仅对本次演示库可见。按 Ctrl+C 退出。", flush=True)
        return subprocess.call(command + ["--workspace", directory], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true")
    group.add_argument("--demo", action="store_true")
    parser.add_argument("--port", type=int, default=8012)
    parser.add_argument("--model", default=alerts.configured_model() or "qwen2.5:3b")
    args = parser.parse_args()
    os.environ["HERB_LOCAL_MODEL"] = args.model
    with local_model(args.model):
        return check() if args.check else serve(args.port, args.demo)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except httpx.HTTPError as error:
        sys.exit(f'无法连接本机模型服务，请检查 11434 端口及运行日志。{error}')
    except KeyboardInterrupt:
        pass
