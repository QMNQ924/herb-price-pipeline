"""Local accounts and annotations live outside the immutable quote store."""

import hashlib
import json
import secrets
import sqlite3
import time
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .dependencies import get_db_session
from .live_reads import bypass_cache
from .quality import catalog, quality
from . import alerts
from .research import public_research, profile
from .series_analysis import router as analysis_router
from .assistant import router as assistant_router

BASE = "/api/v1/workspace"
COOKIE = "herb_session"
TTL = 8 * 3600
router = APIRouter(prefix=BASE)
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt BLOB NOT NULL, digest BLOB NOT NULL,
 role TEXT NOT NULL DEFAULT 'reader' CHECK(role IN ('reader','analyst','data','admin')),
 enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(
 token TEXT PRIMARY KEY, owner INTEGER REFERENCES users(id), expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY, actor TEXT, action TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS dictionary(
 code TEXT PRIMARY KEY, category TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
 id INTEGER PRIMARY KEY, state TEXT, started INTEGER, finished INTEGER);
CREATE TABLE IF NOT EXISTS watch(
 owner INTEGER REFERENCES users(id), code TEXT, threshold REAL, PRIMARY KEY(owner,code));
CREATE TABLE IF NOT EXISTS reviews(
 event TEXT PRIMARY KEY, status TEXT, note TEXT, actor INTEGER REFERENCES users(id));
CREATE TABLE IF NOT EXISTS feedback(
 event TEXT, owner INTEGER REFERENCES users(id), note TEXT, PRIMARY KEY(event,owner));
CREATE TABLE IF NOT EXISTS brief_drafts(
 owner INTEGER PRIMARY KEY REFERENCES users(id), draft_id TEXT UNIQUE NOT NULL,
 facts TEXT NOT NULL, mode TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS briefs(
 id INTEGER PRIMARY KEY, day TEXT, mode TEXT, text TEXT);
"""


def connect(root):
    db = sqlite3.connect(root / "operations.sqlite3", timeout=10, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize(root):
    root.mkdir(parents=True, exist_ok=True)
    with closing(connect(root)) as db:
        db.executescript(SCHEMA)


def audit(db, actor, action):
    db.execute("INSERT INTO audit(actor,action) VALUES (?,?)", (actor, action))


def grant_admin(root, name):
    initialize(root)
    with closing(connect(root)) as db, db:
        user = db.execute(
            'UPDATE users SET role="admin" WHERE name=? AND enabled=1 RETURNING id', (name,)
        ).fetchone()
        if not user:
            raise ValueError("请先注册该账号，并确认账号已启用")
        db.execute("DELETE FROM sessions WHERE owner=?", (user["id"],))
        audit(db, "本机授权", "设置系统管理员 · " + name)


def operations(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if request.method != "GET" and request.headers.get("X-Herb-Client") != "web":
        raise HTTPException(403, "请通过工作台提交")
    with closing(connect(request.app.state.workspace)) as db, db:
        yield db


def fingerprint(request):
    return hashlib.sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()


def current(request: Request, db=Depends(operations)):
    row = db.execute(
        """SELECT u.id,name,role FROM sessions s JOIN users u ON u.id=s.owner
                      WHERE token=? AND expires>? AND enabled=1""",
        (fingerprint(request), time.time()),
    ).fetchone()
    if not row:
        raise HTTPException(401, "请登录工作台")
    return dict(row)


def only(role):
    def check(user=Depends(current)):
        if user["role"] != role:
            raise HTTPException(403, "当前角色没有操作权限")
        return user

    return check


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=32, pattern=r"^[\p{L}\p{N}_.-]+$")
    password: str = Field(min_length=10, max_length=128)


def sign_in(db, request, response, uid, name):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires<=? OR token=?", (time.time(), fingerprint(request)))
    db.execute(
        "INSERT INTO sessions VALUES(?,?,?)",
        (hashlib.sha256(token.encode()).hexdigest(), uid, int(time.time()) + TTL),
    )
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="strict",
        max_age=TTL,
        path=BASE,
        secure=request.url.scheme == "https",
    )
    audit(db, name, "登录")
    return {"ok": True}


@router.post("/register")
def register(body: Credentials, request: Request, response: Response, db=Depends(operations)):
    salt = secrets.token_bytes(16)
    try:
        uid = db.execute(
            "INSERT INTO users(name,salt,digest) VALUES(?,?,?)",
            (body.name, salt, derive(body.password, salt)),
        ).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "用户名已被使用")
    audit(db, body.name, "注册")
    return sign_in(db, request, response, uid, body.name)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db=Depends(operations)):
    row = db.execute("SELECT * FROM users WHERE name=?", (body.name,)).fetchone()
    digest = derive(body.password, row["salt"] if row else bytes(16))
    if not row or not row["enabled"] or not secrets.compare_digest(row["digest"], digest):
        raise HTTPException(401, "账号或密码有误，或账号已停用")
    return sign_in(db, request, response, row["id"], row["name"])


@router.post("/logout")
def logout(request: Request, response: Response, db=Depends(operations)):
    db.execute("DELETE FROM sessions WHERE token=?", (fingerprint(request),))
    response.delete_cookie(COOKIE, path=BASE)
    return {"ok": True}


class Role(BaseModel):
    role: Literal["reader", "admin", "analyst", "data"]
    enabled: bool


class Password(BaseModel):
    old: str = Field(max_length=128)
    new: str = Field(min_length=10, max_length=128)


@router.post("/password")
def password(body: Password, user=Depends(current), db=Depends(operations)):
    row = db.execute("SELECT salt,digest FROM users WHERE id=?", (user["id"],)).fetchone()
    if not secrets.compare_digest(derive(body.old, row["salt"]), row["digest"]):
        raise HTTPException(400, "原密码错误")
    salt = secrets.token_bytes(16)
    db.execute("UPDATE users SET salt=?,digest=? WHERE id=?", (salt, derive(body.new, salt), user["id"]))
    db.execute("DELETE FROM sessions WHERE owner=?", (user["id"],))
    audit(db, user["name"], "修改密码")
    return {"ok": True}


@router.post("/users/{uid}")
def set_role(uid: int, body: Role, user=Depends(only("admin")), db=Depends(operations)):
    if uid == user["id"]:
        raise HTTPException(409, "不能修改自己的角色或状态")
    if not db.execute(
        "UPDATE users SET role=?,enabled=? WHERE id=?", (body.role, body.enabled, uid)
    ).rowcount:
        raise HTTPException(404, "账号不存在")
    db.execute("DELETE FROM sessions WHERE owner=?", (uid,))
    audit(db, user["name"], f"账号 {uid} · {body.role} · {'启用' if body.enabled else '停用'}")
    return {"ok": True}


class Entry(BaseModel):
    series_id: int
    category: str = Field(min_length=1, max_length=40)
    note: str = Field(max_length=300)


def series(session, sid):
    row = next((s for s in catalog(session) if s["series_id"] == sid), None)
    if not row:
        raise HTTPException(404, "未找到公开品规")
    return row


@router.post("/dictionary")
def annotate(
    body: Entry, user=Depends(only("data")), db=Depends(operations), session=Depends(get_db_session)
):
    item = series(session, body.series_id)
    db.execute(
        "INSERT OR REPLACE INTO dictionary VALUES(?,?,?)", (item["code"], body.category, body.note)
    )
    audit(db, user["name"], "更新品规分类与备注 · " + item["code"])
    return {"ok": True}


def pipeline_status(root):
    try:
        run = json.loads((root.parent / "daily_market/pipeline_latest.json").read_text(encoding="utf-8"))
        collection = run["collection"]
        return {
            k: collection.get(k)
            for k in (
                "day",
                "status",
                "completed_series",
                "inserted_observations",
                "revised_observations",
                "finished_at",
            )
        }
    except (KeyError, ValueError, OSError, TypeError):
        return None


def run_collection(root, job):
    project = root.parent.parent
    state = "失败"
    try:
        with (root / f"job-{job}.log").open("w", encoding="utf-8") as stream:
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "scripts/run_daily_update.py"],
                cwd=project,
                stdout=stream,
                stderr=subprocess.STDOUT,
                timeout=7200,
            )
            if result.returncode == 0:
                state = "完成"
    finally:
        with closing(connect(root)) as db, db:
            db.execute("UPDATE jobs SET state=?,finished=? WHERE id=?", (state, int(time.time()), job))


@router.post("/collect")
def collect(
    request: Request, tasks: BackgroundTasks, user=Depends(only("data")), db=Depends(operations)
):
    root = request.app.state.workspace
    if not request.app.state.allow_collection:
        raise HTTPException(409, "仅默认本地行情库可执行每日更新")
    now = int(time.time())
    db.execute("BEGIN IMMEDIATE")
    db.execute("UPDATE jobs SET state='中断' WHERE state='运行中' AND started<?", (now - 7260,))
    if db.execute("SELECT id FROM jobs WHERE state='运行中'").fetchone():
        raise HTTPException(409, "已有任务运行中")
    job = db.execute("INSERT INTO jobs(state,started) VALUES('运行中',?)", (now,)).lastrowid
    audit(db, user["name"], f"执行每日更新 · {job}")
    db.commit()
    tasks.add_task(run_collection, root, job)
    return {"job": job}


class Watch(BaseModel):
    series_id: int
    threshold: float | None = Field(ge=5, le=100)


@router.post("/watch")
def watch(body: Watch, user=Depends(current), db=Depends(operations), session=Depends(get_db_session)):
    code = series(session, body.series_id)["code"]
    if body.threshold is None:
        db.execute("DELETE FROM watch WHERE owner=? AND code=?", (user["id"], code))
    else:
        db.execute("INSERT OR REPLACE INTO watch VALUES(?,?,?)", (user["id"], code, body.threshold))
    return {"ok": True}


class Feedback(BaseModel):
    event: str = Field(pattern="^[0-9a-f]{64}$")
    note: str = Field(min_length=1, max_length=300)


class Review(Feedback):
    status: Literal["confirmed", "false_positive", "processing", "ignored"]


@router.post("/review")
def review(
    body: Review, user=Depends(only("analyst")), db=Depends(operations), session=Depends(get_db_session)
):
    alerts.validate(session, body.event)
    db.execute(
        "INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)",
        (body.event, body.status, body.note, user["id"]),
    )
    audit(db, user["name"], f"异动复核 · {body.event[:12]} · {body.status}")
    return {"ok": True}


@router.post("/feedback")
def feedback(
    body: Feedback, user=Depends(current), db=Depends(operations), session=Depends(get_db_session)
):
    alerts.validate(session, body.event)
    db.execute("INSERT OR REPLACE INTO feedback VALUES(?,?,?)", (body.event, user["id"], body.note))
    return {"ok": True}


class PublishBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str = Field(min_length=1, max_length=64)


@router.post("/brief/preview")
def preview_brief(
    request: Request,
    user=Depends(only("analyst")),
    db=Depends(operations),
    session=Depends(get_db_session),
):
    day, facts, context = alerts.facts(session, request.app.state.data_root)
    result = alerts.generate(day, facts, context)
    draft_id = secrets.token_hex(16)
    db.execute(
        "INSERT OR REPLACE INTO brief_drafts(owner,draft_id,facts,mode,text) VALUES(?,?,?,?,?)",
        (user["id"], draft_id, facts, result["mode"], result["text"]),
    )
    return dict(result, draft_id=draft_id)


@router.post("/brief")
def brief(
    request: Request,
    body: PublishBrief | None = None,
    user=Depends(only("analyst")),
    db=Depends(operations),
    session=Depends(get_db_session),
):
    day, facts, _ = alerts.facts(session, request.app.state.data_root)
    if body:
        draft = db.execute(
            "DELETE FROM brief_drafts WHERE owner=? AND draft_id=? AND facts=? RETURNING mode,text",
            (user["id"], body.draft_id, facts),
        ).fetchone()
        if not draft:
            raise HTTPException(409, "草稿已失效或行情有更新，请重新生成预览")
        result = dict(day=day, **dict(draft))
    elif alerts.configured_model():
        raise HTTPException(409, "请先生成预览并核对内容")
    else:
        # Preserve the original template-only API for offline clients.
        result = dict(day=day, mode="template", text=facts)
    db.execute("INSERT INTO briefs(day,mode,text) VALUES(:day,:mode,:text)", result)
    audit(db, user["name"], "发布简报 · " + result["mode"])
    return result


@router.get("", response_model=dict)
def dashboard(
    request: Request, user=Depends(current), db=Depends(operations), session=Depends(get_db_session)
):
    shared = getattr(request.app.state, "public_alerts", None)
    if shared is None or bypass_cache(request.headers):
        mapping, public_events = alerts.public_snapshot(session)
    else:
        mapping, public_events = shared.read("catalog", lambda: alerts.public_snapshot(session))
    result = {"user": user, "catalog": mapping}
    result.update(alerts.inbox(db, user, public_events))
    latest = db.execute("SELECT * FROM briefs ORDER BY id DESC LIMIT 1").fetchone()
    result["brief"] = dict(latest) if latest else None
    if user["role"] == "admin":
        result["users"] = [
            dict(r) for r in db.execute("SELECT id,name,role,enabled FROM users ORDER BY id")
        ]
        result["audit"] = [dict(r) for r in db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 100")]
    if user["role"] == "data":
        result["jobs"] = [dict(r) for r in db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 10")]
        result["allow_collection"] = request.app.state.allow_collection
        result["quality"] = quality(session)
        result["pipeline"] = pipeline_status(request.app.state.workspace)
        result["dictionary"] = [dict(r) for r in db.execute("SELECT * FROM dictionary ORDER BY code")]
    return result


def install(app, root: Path, *, allow_collection=False, data_root=None):
    initialize(root)
    app.state.workspace = root
    app.state.data_root = data_root or root.parent
    app.state.allow_collection = allow_collection
    app.add_api_route("/api/v1/research", public_research, methods=["GET"])
    app.add_api_route("/api/v1/profile/{series_id}", profile, methods=["GET"])
    app.include_router(analysis_router)
    app.include_router(assistant_router)
    app.include_router(router)
