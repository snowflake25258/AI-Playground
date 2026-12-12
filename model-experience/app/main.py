"""模型体验 + 教学平台：账号、会话、课程、训练、竞赛。前端在 /static 下。"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import psutil

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db
from .config import settings
from .providers import ark, dashscope, iflytek, oss

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="模型体验 · 教学平台", version="0.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

COOKIE_NAME = "wb_session"
SESSION_TTL = 7 * 24 * 3600
START_TIME = time.time()

db.init_db()


# --------------------------------------------------------------------------- #
# 登录与会话
# --------------------------------------------------------------------------- #
def _sign(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
    sig = hmac.new(
        settings.app_secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"{body}.{sig}"


def _verify(token: str) -> dict | None:
    try:
        body, sig = token.split(".", 1)
    except ValueError:
        return None
    expect = hmac.new(
        settings.app_secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(sig, expect):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(body))
    except Exception:  # noqa: BLE001
        return None
    if float(payload.get("exp", 0)) <= time.time():
        return None
    return payload


def current_user(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(401, "未登录")
    return user


def require_admin(request: Request) -> dict:
    user = current_user(request)
    if user["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user


def require_teacher(request: Request) -> dict:
    user = current_user(request)
    if user["role"] not in ("teacher", "admin"):
        raise HTTPException(403, "需要教师或管理员权限")
    return user


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static/") or path == "/login":
        return await call_next(request)
    if path in ("/api/auth/login", "/api/auth/register"):
        return await call_next(request)

    payload = _verify(request.cookies.get(COOKIE_NAME, ""))
    user = db.get_user(int(payload["uid"])) if payload else None
    if not payload or not user or db.password_version(user["password_hash"]) != payload.get("pv"):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "未登录，请先登录"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    request.state.user = dict(user)
    return await call_next(request)


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=4, max_length=64)
    display_name: str = ""


def _session_response(user: dict) -> Response:
    payload = {
        "uid": user["id"],
        "pv": db.password_version(user["password_hash"]),
        "exp": time.time() + SESSION_TTL,
    }
    resp = JSONResponse(
        {
            "ok": True,
            "user": {
                "id": user["id"],
                "username": user["username"],
                "role": user["role"],
                "display_name": user["display_name"],
            },
        }
    )
    resp.set_cookie(
        COOKIE_NAME,
        _sign(payload),
        max_age=SESSION_TTL,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@app.get("/login")
async def login_page() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "login.html",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/auth/login")
async def auth_login(req: LoginRequest) -> Response:
    user = db.get_user_by_name(req.username.strip())
    if not user or not db.verify_password(req.password, user["password_hash"]):
        raise HTTPException(401, "用户名或密码不对")
    if (user["status"] if "status" in user.keys() else "active") != "active":
        raise HTTPException(403, "账号已停用，请联系管理员")
    db.touch_login(user["id"])
    return _session_response(dict(user))


@app.post("/api/auth/register")
async def auth_register(req: RegisterRequest) -> Response:
    username = req.username.strip()
    if db.get_user_by_name(username):
        raise HTTPException(400, "用户名已存在")
    user_id = db.create_user(username, req.password, "student", req.display_name or username)
    user = db.get_user(user_id)
    return _session_response(dict(user))


@app.post("/api/auth/logout")
async def auth_logout() -> Response:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@app.get("/api/auth/me")
async def auth_me(request: Request) -> dict:
    user = current_user(request)
    return {
        "id": user["id"],
        "username": user["username"],
        "role": user["role"],
        "display_name": user["display_name"],
    }


# --------------------------------------------------------------------------- #
# 管理后台
# --------------------------------------------------------------------------- #
class NewUser(BaseModel):
    username: str
    password: str = Field(min_length=4)
    role: str = "student"
    display_name: str = ""


class UpdateUser(BaseModel):
    role: str | None = None
    password: str | None = None


@app.get("/api/admin/users")
async def admin_users(request: Request) -> list[dict]:
    require_admin(request)
    return [dict(r) for r in db.list_users()]


@app.post("/api/admin/users")
async def admin_create_user(req: NewUser, request: Request) -> dict:
    admin = require_admin(request)
    if req.role not in ("student", "teacher", "admin"):
        raise HTTPException(400, "角色不合法")
    if db.get_user_by_name(req.username.strip()):
        raise HTTPException(400, "用户名已存在")
    user_id = db.create_user(req.username.strip(), req.password, req.role, req.display_name)
    db.add_audit(admin["id"], "create_user", req.username.strip(), f"role={req.role}")
    return {"id": user_id}


@app.patch("/api/admin/users/{user_id}")
async def admin_update_user(user_id: int, req: UpdateUser, request: Request) -> dict:
    admin = require_admin(request)
    if req.role and req.role not in ("student", "teacher", "admin"):
        raise HTTPException(400, "角色不合法")
    db.update_user(user_id, req.role, req.password)
    detail = []
    if req.role:
        detail.append(f"role={req.role}")
    if req.password:
        detail.append("password=reset")
    db.add_audit(admin["id"], "update_user", f"user:{user_id}", ", ".join(detail))
    return {"ok": True}


# --------------------------------------------------------------------------- #
# 管理 · 系统健康监控
# --------------------------------------------------------------------------- #
def _gpu_info() -> dict:
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.total,memory.used",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if result.returncode == 0 and result.stdout.strip():
            gpus = []
            for line in result.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 4:
                    gpus.append(
                        {
                            "name": parts[0],
                            "util": float(parts[1] or 0),
                            "mem_total_mb": float(parts[2] or 0),
                            "mem_used_mb": float(parts[3] or 0),
                        }
                    )
            if gpus:
                return {"available": True, "gpus": gpus}
    except Exception:  # noqa: BLE001
        pass
    return {
        "available": False,
        "gpus": [],
        "note": "未检测到 NVIDIA GPU（或 nvidia-smi 不在 PATH），GPU 指标暂不可用",
    }


@app.get("/api/admin/health")
async def admin_health(request: Request) -> dict:
    require_admin(request)
    disk = shutil.disk_usage(settings.data_dir)
    mem = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=0.15)
    upload_bytes = sum(
        f.stat().st_size for f in settings.upload_dir.rglob("*") if f.is_file()
    )
    return {
        "cpu": {"percent": cpu, "cores": os.cpu_count()},
        "memory": {"total": mem.total, "used": mem.used, "percent": mem.percent},
        "disk": {
            "total": disk.total,
            "used": disk.used,
            "percent": round(disk.used / disk.total * 100, 1),
        },
        "gpu": _gpu_info(),
        "online": db.online_counts(),
        "users": db.role_counts(),
        "db_bytes": db.DB_PATH.stat().st_size if db.DB_PATH.exists() else 0,
        "upload_bytes": upload_bytes,
        "uptime_seconds": int(time.time() - START_TIME),
        "services": settings.status(),
    }


# --------------------------------------------------------------------------- #
# 管理 · 资源分配
# --------------------------------------------------------------------------- #
class QuotaRequest(BaseModel):
    token_quota: int = 100000
    gpu_hours: float = 10
    storage_gb: float = 5
    note: str = ""


@app.get("/api/admin/resources")
async def admin_resources(request: Request) -> dict:
    require_admin(request)
    users = db.admin_user_rows()
    inventory = db.resources_list()
    storage_alloc = round(sum(u["storage_gb"] for u in users), 2)
    gpu_alloc = round(sum(u["gpu_hours"] for u in users), 2)
    for item in inventory:
        name = item["name"].lower()
        if "storage" in name:
            item["allocated"] = storage_alloc
        elif "gpu" in name:
            item["allocated"] = gpu_alloc
        else:
            item["allocated"] = 0.0
        item["available"] = max(0.0, round(item["total"] - item["allocated"], 2))
    return {"users": users, "audit": db.recent_audit(20), "inventory": inventory}


@app.put("/api/admin/resources/{user_id}")
async def admin_set_quota(user_id: int, req: QuotaRequest, request: Request) -> dict:
    admin = require_admin(request)
    if not db.get_user(user_id):
        raise HTTPException(404, "用户不存在")
    db.set_quota(user_id, req.token_quota, req.gpu_hours, req.storage_gb, req.note)
    db.add_audit(
        admin["id"],
        "set_quota",
        f"user:{user_id}",
        f"tokens={req.token_quota}, gpu={req.gpu_hours}h, storage={req.storage_gb}GB",
    )
    return {"ok": True}


@app.get("/api/admin/audit")
async def admin_audit(request: Request) -> list[dict]:
    require_admin(request)
    return db.recent_audit(50)


# --------------------------------------------------------------------------- #
# 会话历史
# --------------------------------------------------------------------------- #
class NewConversation(BaseModel):
    title: str = "新会话"
    model: str = ""


@app.get("/api/conversations")
async def conv_list(request: Request) -> list[dict]:
    user = current_user(request)
    return [dict(r) for r in db.list_conversations(user["id"])]


@app.post("/api/conversations")
async def conv_create(req: NewConversation, request: Request) -> dict:
    user = current_user(request)
    conv_id = db.create_conversation(user["id"], req.title, req.model)
    return {"id": conv_id}


@app.get("/api/conversations/{conv_id}")
async def conv_detail(conv_id: int, request: Request) -> dict:
    user = current_user(request)
    conv = db.get_conversation(conv_id)
    if not conv or conv["user_id"] != user["id"]:
        raise HTTPException(404, "会话不存在")
    return {
        "id": conv["id"],
        "title": conv["title"],
        "model": conv["model"],
        "messages": [dict(m) for m in db.conversation_messages(conv_id)],
    }


@app.delete("/api/conversations/{conv_id}")
async def conv_delete(conv_id: int, request: Request) -> dict:
    user = current_user(request)
    conv = db.get_conversation(conv_id)
    if not conv or conv["user_id"] != user["id"]:
        raise HTTPException(404, "会话不存在")
    db.delete_conversation(conv_id, user["id"])
    return {"ok": True}


# --------------------------------------------------------------------------- #
# 配置与静态
# --------------------------------------------------------------------------- #
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/files", StaticFiles(directory=settings.upload_dir), name="files")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/config")
async def config(request: Request) -> dict:
    user = current_user(request)
    return {
        "status": settings.status(),
        "user": user,
        "models": {
            "text": [
                {"id": f"dashscope:{m['id']}", "label": f"百炼 · {m['label']}"}
                for m in dashscope.TEXT_MODELS
            ]
            + [{"id": f"ark:{m['id']}", "label": m["label"]} for m in ark.models()],
            "vision": dashscope.VISION_MODELS,
            "omni": dashscope.OMNI_MODELS,
        },
        "voices": iflytek.VOICES,
        "hints": {
            "dashscope": "在 .env 填 DASHSCOPE_API_KEY（百炼控制台 → API-KEY）",
            "ark": "在 .env 填 ARK_API_KEY（火山方舟控制台 → API Key）",
            "iflytek": "在 .env 填 IFLYTEK_APPID / IFLYTEK_API_KEY / IFLYTEK_API_SECRET",
            "oss": "在 .env 填 OSS_ENDPOINT / OSS_ACCESS_KEY_ID / OSS_ACCESS_KEY_SECRET / OSS_BUCKET_NAME",
        },
    }


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True, **settings.status()}


# --------------------------------------------------------------------------- #
# 模型调用
# --------------------------------------------------------------------------- #
class TextChat(BaseModel):
    model: str = "qwen-plus"
    system: str = ""
    messages: list[dict] = Field(default_factory=list)
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    conversation_id: int | None = None


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream_chat(
    model: str,
    messages: list[dict],
    params: dict,
    stream_fn=None,
    conv_id: int | None = None,
) -> StreamingResponse:
    fn = stream_fn or dashscope.stream_chat

    async def gen():
        full = ""
        try:
            async for chunk in fn(model, messages, params):
                full += chunk
                yield _sse({"delta": chunk})
            if conv_id:
                db.add_message(conv_id, "assistant", full)
            yield _sse({"done": True})
        except (dashscope.ProviderError, ark.ProviderError) as exc:
            yield _sse({"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"error": f"{type(exc).__name__}: {exc}"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/text/chat")
async def text_chat(req: TextChat, request: Request) -> StreamingResponse:
    user = current_user(request)
    conv_id = req.conversation_id
    if conv_id:
        conv = db.get_conversation(conv_id)
        if not conv or conv["user_id"] != user["id"]:
            raise HTTPException(404, "会话不存在")
        last_user = next(
            (m["content"] for m in reversed(req.messages) if m["role"] == "user"), ""
        )
        if last_user:
            db.add_message(conv_id, "user", last_user)

    messages = list(req.messages)
    if req.system.strip():
        messages = [{"role": "system", "content": req.system.strip()}] + messages
    params = {
        "temperature": req.temperature,
        "top_p": req.top_p,
        "max_tokens": req.max_tokens,
    }

    provider, _, model = req.model.partition(":")
    if not model:
        provider, model = "dashscope", req.model
    fn = ark.stream_chat if provider == "ark" else dashscope.stream_chat
    return await _stream_chat(model, messages, params, fn, conv_id)


def _data_url(data: bytes, mime: str | None) -> str:
    mime = mime or "application/octet-stream"
    return f"data:{mime};base64,{base64.b64encode(data).decode('utf-8')}"


@app.post("/api/vision/chat")
async def vision_chat(
    question: str = Form(...),
    model: str = Form("qwen3-vl-plus"),
    temperature: float | None = Form(None),
    image: UploadFile | None = File(None),
) -> StreamingResponse:
    if image is None:
        raise HTTPException(400, "请上传一张图片")

    raw = await image.read()
    if not raw:
        raise HTTPException(400, "图片为空")
    if len(raw) > 12 * 1024 * 1024:
        raise HTTPException(400, "图片太大，请压缩到 12MB 以内")

    stored = oss.upload_bytes(image.filename or "image.png", raw)
    data_url = _data_url(raw, image.content_type)

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": question},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }
    ]
    params = {"temperature": temperature}

    async def gen():
        yield _sse({"meta": {"storage": stored["storage"], "url": stored["url"]}})
        try:
            async for chunk in dashscope.stream_chat(model, messages, params):
                yield _sse({"delta": chunk})
            yield _sse({"done": True})
        except dashscope.ProviderError as exc:
            yield _sse({"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"error": f"{type(exc).__name__}: {exc}"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/omni/chat")
async def omni_chat(
    text: str = Form(""),
    model: str = Form("qwen3-omni-flash"),
    temperature: float | None = Form(None),
    image: UploadFile | None = File(None),
    audio: UploadFile | None = File(None),
) -> StreamingResponse:
    content: list[dict] = []
    if text.strip():
        content.append({"type": "text", "text": text})
    meta: dict = {}

    if image is not None:
        raw = await image.read()
        if raw:
            stored = oss.upload_bytes(image.filename or "image.png", raw)
            meta["image"] = {"storage": stored["storage"], "url": stored["url"]}
            content.append(
                {"type": "image_url", "image_url": {"url": _data_url(raw, image.content_type)}}
            )

    if audio is not None:
        raw = await audio.read()
        if raw:
            stored = oss.upload_bytes(audio.filename or "audio.wav", raw)
            meta["audio"] = {"storage": stored["storage"], "url": stored["url"]}
            fmt = "wav" if (audio.filename or "").lower().endswith(".wav") else "mp3"
            content.append(
                {"type": "input_audio", "input_audio": {"data": _data_url(raw, audio.content_type), "format": fmt}}
            )

    if not content:
        raise HTTPException(400, "至少给一段文字、一张图或一段音频")

    messages = [{"role": "user", "content": content}]
    params = {"temperature": temperature, "modalities": ["text"]}

    async def gen():
        yield _sse({"meta": meta})
        try:
            async for chunk in dashscope.stream_chat(model, messages, params):
                yield _sse({"delta": chunk})
            yield _sse({"done": True})
        except dashscope.ProviderError as exc:
            yield _sse({"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            yield _sse({"error": f"{type(exc).__name__}: {exc}"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --------------------------------------------------------------------------- #
# 语音
# --------------------------------------------------------------------------- #
class AsrRequest(BaseModel):
    audio: str


@app.post("/api/speech/asr")
async def speech_asr(req: AsrRequest) -> dict:
    try:
        pcm = base64.b64decode(req.audio)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"audio 不是合法的 base64: {exc}") from exc
    if len(pcm) > 16_000 * 2 * 60:
        raise HTTPException(400, "录音超过 60 秒，请分段识别")

    try:
        text = await iflytek.asr_pcm(pcm)
    except iflytek.ProviderError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"text": text}


class TtsRequest(BaseModel):
    text: str
    voice: str = "xiaoyan"
    speed: int = 50
    volume: int = 50
    pitch: int = 50


@app.post("/api/speech/tts")
async def speech_tts(req: TtsRequest) -> Response:
    try:
        audio = await iflytek.tts(req.text, req.voice, req.speed, req.volume, req.pitch)
    except iflytek.ProviderError as exc:
        raise HTTPException(400, str(exc)) from exc
    return Response(content=audio, media_type="audio/mpeg")


# --------------------------------------------------------------------------- #
# 上传
# --------------------------------------------------------------------------- #
@app.post("/api/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "文件为空")
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(400, "文件太大，请压缩到 20MB 以内")
    try:
        return oss.upload_bytes(file.filename or "file.bin", raw)
    except oss.StorageError as exc:
        raise HTTPException(400, str(exc)) from exc


# --------------------------------------------------------------------------- #
# 课程
# --------------------------------------------------------------------------- #
class NewCourse(BaseModel):
    title: str
    description: str = ""
    level: str = "本科"
    category: str = "大模型开发"
    hours: int = 0


class NewLesson(BaseModel):
    title: str
    content: str = ""
    video_url: str = ""


@app.get("/api/courses")
async def courses(
    request: Request,
    level: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> list[dict]:
    return db.list_courses(current_user(request)["id"], level, category, q)


@app.post("/api/courses")
async def course_create(req: NewCourse, request: Request) -> dict:
    user = require_teacher(request)
    course_id = db.create_course(
        req.title.strip(), req.description, user["id"], req.level, req.category, req.hours
    )
    return {"id": course_id}


@app.get("/api/courses/{course_id}")
async def course_detail(course_id: int, request: Request) -> dict:
    user = current_user(request)
    course = db.get_course(course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    lessons = [dict(l) for l in db.course_lessons(course_id)]
    done = db.completed_lessons(user["id"], course_id)
    return {
        "course": dict(course),
        "lessons": lessons,
        "completed": sorted(done),
        "owner": course["owner_id"] == user["id"] or user["role"] == "admin",
    }


@app.post("/api/courses/{course_id}/lessons")
async def lesson_create(course_id: int, req: NewLesson, request: Request) -> dict:
    user = require_teacher(request)
    course = db.get_course(course_id)
    if not course:
        raise HTTPException(404, "课程不存在")
    if user["role"] != "admin" and course["owner_id"] != user["id"]:
        raise HTTPException(403, "只有课程负责人能加课")
    lesson_id = db.add_lesson(course_id, req.title.strip(), req.content, req.video_url)
    return {"id": lesson_id}


@app.post("/api/courses/{course_id}/enroll")
async def course_enroll(course_id: int, request: Request) -> dict:
    user = current_user(request)
    if not db.get_course(course_id):
        raise HTTPException(404, "课程不存在")
    db.enroll(course_id, user["id"])
    return {"ok": True}


@app.post("/api/lessons/{lesson_id}/complete")
async def lesson_complete(lesson_id: int, request: Request) -> dict:
    user = current_user(request)
    db.complete_lesson(lesson_id, user["id"])
    return {"ok": True}


# --------------------------------------------------------------------------- #
# 训练任务
# --------------------------------------------------------------------------- #
class NewJob(BaseModel):
    model: str = "qwen-plus"
    dataset: str = "demo"
    epochs: int = 3
    lr: str = "1e-5"
    batch_size: int = 4


@app.get("/api/training/jobs")
async def job_list(request: Request) -> list[dict]:
    user = current_user(request)
    return [dict(r) for r in db.list_jobs(user["id"], user["role"] == "admin")]


@app.post("/api/training/jobs")
async def job_create(req: NewJob, request: Request) -> dict:
    user = current_user(request)
    job_id = db.create_job(
        user["id"],
        req.model,
        req.dataset,
        {"epochs": req.epochs, "lr": req.lr, "batch_size": req.batch_size},
    )
    return {"id": job_id}


@app.get("/api/training/jobs/{job_id}")
async def job_detail(job_id: int, request: Request) -> dict:
    user = current_user(request)
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "任务不存在")
    if user["role"] != "admin" and job["user_id"] != user["id"]:
        raise HTTPException(403, "无权查看")
    return dict(job)


async def _training_worker() -> None:
    """模拟训练队列：排队 → 运行（进度/日志）→ 完成。"""
    while True:
        await asyncio.sleep(2)
        try:
            for job in db.running_jobs():
                progress = min(100, job["progress"] + 20)
                log = job["logs"] + f"[{job['progress']}%] epoch {progress // 20}/{5} loss={1.0 / (progress + 1):.4f}\n"
                if progress >= 100:
                    db.update_job(
                        job["id"],
                        status="completed",
                        progress=100,
                        logs=log + "[done] 模型已保存到 artifacts/{job_id}/（模拟）\n".replace("{job_id}", str(job["id"])),
                    )
                else:
                    db.update_job(job["id"], progress=progress, logs=log)

            job = db.next_queued_job()
            if job:
                db.update_job(
                    job["id"],
                    status="running",
                    progress=0,
                    logs=f"[start] 模型 {job['model']} / 数据 {job['dataset']}\n",
                )
        except Exception:  # noqa: BLE001
            continue


@app.on_event("startup")
async def _startup() -> None:
    asyncio.create_task(_training_worker())


# --------------------------------------------------------------------------- #
# 竞赛
# --------------------------------------------------------------------------- #
class NewCompetition(BaseModel):
    title: str
    description: str = ""


class NewEntry(BaseModel):
    title: str
    content: str = ""


class EntryScore(BaseModel):
    score: float


@app.get("/api/competitions")
async def comp_list(request: Request) -> list[dict]:
    return db.list_competitions(current_user(request)["id"])


@app.post("/api/competitions")
async def comp_create(req: NewCompetition, request: Request) -> dict:
    user = require_teacher(request)
    comp_id = db.create_competition(req.title.strip(), req.description, user["id"])
    return {"id": comp_id}


@app.get("/api/competitions/{comp_id}")
async def comp_detail(comp_id: int, request: Request) -> dict:
    user = current_user(request)
    comp = db.get_competition(comp_id)
    if not comp:
        raise HTTPException(404, "竞赛不存在")
    is_admin = user["role"] in ("admin", "teacher")
    return {
        "competition": dict(comp),
        "entries": db.list_entries(comp_id, user["id"], is_admin),
        "can_submit": True,
        "can_score": user["role"] in ("admin", "teacher"),
    }


@app.post("/api/competitions/{comp_id}/entries")
async def comp_submit(comp_id: int, req: NewEntry, request: Request) -> dict:
    user = current_user(request)
    if not db.get_competition(comp_id):
        raise HTTPException(404, "竞赛不存在")
    entry_id = db.add_entry(comp_id, user["id"], req.title.strip(), req.content)
    return {"id": entry_id}


@app.post("/api/competitions/entries/{entry_id}/score")
async def comp_score(entry_id: int, req: EntryScore, request: Request) -> dict:
    require_teacher(request)
    db.score_entry(entry_id, req.score)
    return {"ok": True}
