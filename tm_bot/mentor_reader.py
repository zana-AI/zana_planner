"""Standalone, single-club read API. Never mount in the privileged webapp."""
import hashlib
import hmac
import json
import logging
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import text

from db.postgres_db import get_db_session

PREFIX = "/api/mentor/v1"
ROOT = Path("/archive")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
audit = logging.getLogger("uvicorn.error")
SENSITIVE = re.compile(
    r"password|passwd|passcode|login|secret|token|otp|api.?key|bearer|رمز|پسورد|گذرواژه|"
    r"کاربری|کد\s*(تایید|تأیید|ورود)|ورود|تلفن|موبایل|https?://|@\w|"
    r"(?:\d[\s().+-]*){5}|(?=[a-z0-9._!@#$%&*-]*[a-z])(?=[a-z0-9._!@#$%&*-]*\d)"
    r"[a-z0-9._!@#$%&*-]{6,}|[a-z0-9_-]{20,}", re.I
)


def clean(value):
    return "[redacted]" if value and SENSITIVE.search(value) else value


@app.middleware("http")
async def gate(request: Request, call_next):
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    auth = request.headers.getlist("authorization")
    digest = os.environ.get("READER_DIGEST", "")
    if (len(auth) != 1 or not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", auth[0])
            or not hmac.compare_digest(hashlib.sha256(auth[0][7:].encode()).hexdigest(), digest)):
        status = 401
    elif request.method != "GET":
        status = 405
    elif request.headers.get("origin") or request.query_params:
        status = 400
    else:
        try:
            response = await call_next(request)
        except Exception as exc:
            audit.error("mentor_reader failure=%s", type(exc).__name__)
            status = 503
        else:
            response.headers.update(headers)
            route = getattr(request.scope.get("route"), "path", "unknown")
            audit.info("mentor_reader route=%s status=%s", route, response.status_code)
            return response
    audit.warning("mentor_reader status=%d", status)
    return JSONResponse({"error": "request unavailable"}, status, headers=headers)


def scope(session):
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    grant = session.execute(text("SELECT * FROM mentor_reader.access")).mappings().one_or_none()
    if not grant or grant["club_id"] != os.environ["READER_CLUB"]:
        raise HTTPException(403)
    return grant


def _open(path):
    # Both files are one direct child of a fixed, read-only mount. Check the actual fd.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("invalid file")
        return f.read() if info.st_size <= 65536 else None


def media_index(grant):
    chat = grant["chat_id"]
    for manifest in ROOT.glob("*.metadata.json"):
        match = re.fullmatch(re.escape(chat) + r"_(\d+)_(\d+)\.metadata\.json", manifest.name)
        if not match:
            continue
        try:
            obj = json.loads(_open(manifest))
            mid = int(match[1])
            if (str(obj["chat_id"]) != chat or obj["message_id"] != mid
                    or mid in grant["hidden_messages"]):
                continue
            stem = manifest.name.removesuffix(".metadata.json")
            filename = obj["local_file"]
            if not re.fullmatch(re.escape(stem) + r"\.[A-Za-z0-9]{1,10}", filename):
                continue
            path = ROOT / filename
            size = obj.get("file_size")
            at = datetime.fromisoformat(obj.get("edit_date") or obj["date"])
            if at.tzinfo is None:
                continue
            kind = obj["kind"]
            if kind not in {"photo","voice","document","video","video_note","audio","animation","sticker"}:
                continue
            mime = obj.get("mime_type")
            if mime not in {"image/jpeg","image/png","image/webp","application/pdf",
                            "audio/ogg","audio/mpeg","video/mp4","video/webm"}:
                mime = "application/octet-stream"
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    continue
                ready = info.st_size > 0 and (size is None or size == info.st_size)
            except FileNotFoundError:
                ready = False
            ident = hashlib.sha256(stem.encode()).hexdigest()[:32]
            yield {"kind": kind, "message_id": mid, "at": at, "media_id": ident,
                   "caption": clean(obj.get("caption")), "mime": mime,
                   "available": ready, "bytes": info.st_size if ready else None}, path
        except (KeyError, OSError, TypeError, ValueError, AttributeError):
            audit.warning("mentor_reader invalid manifest")


def feed(request, include_messages=True, include_media=True):
    # Cursor is a timestamp plus a unique tie breaker, never a path or SQL fragment.
    cursor = request.headers.get("x-after", "")
    after, _, tie = cursor.partition("|")
    try:
        start = datetime.fromisoformat(after) if after else datetime.min.replace(tzinfo=timezone.utc)
        if not start.tzinfo or (tie and not re.fullmatch(r"[am][0-9a-f]{1,32}", tie)):
            raise ValueError
    except ValueError:
        raise HTTPException(400)
    events = []
    with get_db_session() as session:
        grant = scope(session)
        if include_messages:
            rows = session.execute(text("""
                SELECT *, 'm'||lpad(id::text,10,'0') AS key
                FROM mentor_reader.messages
                WHERE (at, 'm'||lpad(id::text,10,'0')) > (:start, :tie)
                ORDER BY at, key LIMIT 101
            """), dict(start=start, tie=tie)).mappings()
            for row in rows:
                events.append((row["at"], row["key"], {
                    "kind": "message", "message_id": row["message_id"], "at": row["at"],
                    "sender": row["sender"], "body": clean(row["body"])}))
        if include_media:
            for item, _ in media_index(grant):
                key = "a" + item["media_id"]
                if (item["at"], key) > (start, tie):
                    events.append((item["at"], key, item))
    events.sort(key=lambda e: e[:2])
    page = events[:100]
    if page:
        cursor = page[-1][0].isoformat() + "|" + page[-1][1]
    return {"items": [e[2] for e in page], "has_more": len(events) > 100, "cursor": cursor}


@app.get(PREFIX + "/messages")
def messages(request: Request):
    return feed(request, include_media=False)


@app.get(PREFIX + "/media")
def media(request: Request):
    return feed(request, include_messages=False)


@app.get(PREFIX + "/timeline")
@app.get(PREFIX + "/updates")
def timeline(request: Request):
    return feed(request)


def chunks(file):
    with file:
        while block := file.read(65536):
            yield block


@app.get(PREFIX + "/media/{media_id}")
def download(media_id: str):
    if not re.fullmatch("[0-9a-f]{32}", media_id):
        raise HTTPException(404)
    with get_db_session() as session:
        for item, path in media_index(scope(session)):
            if item["media_id"] != media_id or not item["available"]:
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                break
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != item["bytes"]:
                os.close(fd)
                break
            return StreamingResponse(chunks(os.fdopen(fd, "rb")), media_type=item["mime"],
                                     headers={"Content-Disposition": "attachment",
                                              "Content-Length": str(info.st_size)})
    raise HTTPException(404)


@app.get(PREFIX + "/plan")
def plan():
    with get_db_session() as session:
        grant = scope(session)
        result = {"title": clean(grant["title"]), "timezone": grant["timezone"]}
        for view, order in (("books", "id"), ("sessions", "planned_start"),
                            ("exams", "exam_date"), ("study_log", "at")):
            rows = session.execute(text(f"SELECT * FROM mentor_reader.{view} ORDER BY {order}")).mappings()
            result[view] = [{k: clean(v) if k in {"notes", "title"} else v
                             for k, v in row.items()} for row in rows]
        return result
