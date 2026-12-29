#!/usr/bin/env python3
"""PostBot v2.0.0 - allgemeines Telegram-Post-Tool mit mobiler Web-UI.

Laeuft lokal (z. B. in Termux). Keine vorbelegten Kanaele oder Posts:
Die App startet leer, der Nutzer traegt eigene Kanaele/Gruppen und Posts ein.
Auto-Posten geht nur dort, wo der Bot Mitglied/Admin mit Post-Recht ist.
Gruppen ohne Bot-Recht erscheinen in der manuellen Tagesliste ("Heute").

Start:
    bash setup.sh        # erzeugt .env mit Passwort + Zufalls-Secret
    bash start.sh bg
    Browser: http://127.0.0.1:8000
"""
import asyncio
import html
import hmac
import json
import math
import os
import re
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager, closing
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import httpx
import uvicorn
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.date import DateTrigger
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.sessions import SessionMiddleware

VERSION = "2.0.0"
BASE = Path(__file__).resolve().parent


# ============================================================ .env sicher lesen
def load_env_file(path: Path) -> dict:
    """Liest .env ohne Shell-Auswertung. Werte duerfen JSON-quoted sein,
    damit Sonderzeichen (Leerzeichen, $, ", #) im Passwort nichts zerbrechen."""
    values = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if val.startswith('"'):
            try:
                val = json.loads(val)
            except (ValueError, TypeError):
                val = val.strip('"')
        elif val.startswith("'") and val.endswith("'") and len(val) >= 2:
            val = val[1:-1]
        values[key] = val
    return values


_ENV = load_env_file(BASE / ".env")


def cfg(name, default=""):
    return os.environ.get(name, _ENV.get(name, default))


DATA = Path(os.environ.get("POSTBOT_DATA_DIR") or (BASE / "data"))
DATA.mkdir(parents=True, exist_ok=True)
UPLOADS = DATA / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "postbot.db"
KEY_PATH = DATA / "secret.key"
HOST = cfg("HOST", "127.0.0.1")
PORT = int(cfg("PORT", "8000") or "8000")
ADMIN_PASSWORD = cfg("ADMIN_PASSWORD", "")
SESSION_SECRET = cfg("SESSION_SECRET", "")
LOG_KEEP = 1000
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_SECONDS = 600


def validate_config():
    if len(ADMIN_PASSWORD) < 8:
        raise SystemExit("ADMIN_PASSWORD fehlt oder ist zu kurz (mind. 8 Zeichen). "
                         "Bitte setup.sh ausfuehren oder .env pruefen.")
    if len(SESSION_SECRET) < 32 or SESSION_SECRET in ("bitte-aendern", "change-me"):
        raise SystemExit("SESSION_SECRET fehlt, ist zu kurz (mind. 32 Zeichen) oder ein "
                         "Standardwert. Bitte setup.sh ausfuehren oder .env pruefen.")


# ============================================================ Sicherheit
def _fernet() -> Fernet:
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
        os.chmod(KEY_PATH, 0o600)
    return Fernet(KEY_PATH.read_bytes())


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(text: str) -> str:
    try:
        return _fernet().decrypt(text.encode()).decode() if text else ""
    except InvalidToken:
        return ""


def check_admin_password(pw: str) -> bool:
    return bool(ADMIN_PASSWORD) and hmac.compare_digest(pw.encode(), ADMIN_PASSWORD.encode())


_login_fails = {}  # ip -> (anzahl, gesperrt_bis_timestamp)


def login_locked(ip: str) -> int:
    """Restliche Sperrsekunden, 0 = nicht gesperrt."""
    fails, until = _login_fails.get(ip, (0, 0))
    if until and until <= time.time():
        _login_fails.pop(ip, None)
        return 0
    if until > time.time():
        return int(until - time.time()) + 1
    return 0


def login_failed(ip: str):
    if login_locked(ip):
        return
    fails, _ = _login_fails.get(ip, (0, 0))
    fails += 1
    until = time.time() + LOGIN_LOCK_SECONDS if fails >= LOGIN_MAX_FAILS else 0
    _login_fails[ip] = (fails, until)


def login_succeeded(ip: str):
    _login_fails.pop(ip, None)


# ============================================================ Datenbank
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT, handle TEXT UNIQUE NOT NULL, chat_id TEXT,
    title TEXT, type TEXT, subscribers INTEGER DEFAULT 0, active INTEGER DEFAULT 1,
    can_post INTEGER DEFAULT 0, mode TEXT DEFAULT 'manuell',
    daily_limit INTEGER DEFAULT 1, cooldown_hours REAL DEFAULT 0, note TEXT DEFAULT '',
    last_test TEXT, last_error TEXT, last_post_at TEXT);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, text TEXT NOT NULL,
    media_path TEXT, buttons_json TEXT DEFAULT '[]', created TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL, repeat_count INTEGER,
    interval_min INTEGER, sent INTEGER DEFAULT 0, status TEXT DEFAULT 'aktiv',
    next_run TEXT, created TEXT, fails INTEGER DEFAULT 0, last_error TEXT);
CREATE TABLE IF NOT EXISTS schedule_channels (
    schedule_id INTEGER, channel_id INTEGER, PRIMARY KEY (schedule_id, channel_id));
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, channel_id INTEGER, channel TEXT,
    post TEXT, ok INTEGER, message TEXT, message_id INTEGER);
CREATE TABLE IF NOT EXISTS manual_done (
    id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id INTEGER NOT NULL,
    post_id INTEGER, done_at TEXT NOT NULL);
"""

# Spalten, die aelteren Datenbanken (v1) fehlen koennen
_MIGRATIONS = {
    "channels": {"mode": "TEXT DEFAULT 'manuell'", "daily_limit": "INTEGER DEFAULT 1",
                 "cooldown_hours": "REAL DEFAULT 0", "note": "TEXT DEFAULT ''",
                 "last_post_at": "TEXT"},
    "posts": {"updated": "TEXT"},
    "schedules": {"fails": "INTEGER DEFAULT 0", "last_error": "TEXT"},
    "logs": {"channel_id": "INTEGER", "message_id": "INTEGER"},
}


def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def q(sql, args=(), one=False, commit=False):
    with closing(conn()) as c:
        with c:
            cur = c.execute(sql, args)
            if commit:
                return cur.lastrowid
            rows = [dict(r) for r in cur.fetchall()]
    return (rows[0] if rows else None) if one else rows


def now_dt() -> datetime:
    return datetime.now()


def fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def now() -> str:
    return fmt(now_dt())


def parse_dt(s):
    if not s:
        return None
    try:
        return datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def init_db():
    with closing(conn()) as c:
        with c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            for table, cols in _MIGRATIONS.items():
                have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
                for name, decl in cols.items():
                    if name not in have:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    for k, v in {"auto_posting": "1", "rate_limit": "1", "notify_errors": "0"}.items():
        q("INSERT OR IGNORE INTO settings VALUES (?,?)", (k, v), commit=True)


def get_setting(key):
    r = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return r["value"] if r else None


def set_setting(key, value):
    q("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, value), commit=True)


def log(channel, post, ok, message="", channel_id=None, message_id=None):
    q("INSERT INTO logs (ts,channel_id,channel,post,ok,message,message_id) VALUES (?,?,?,?,?,?,?)",
      (now(), channel_id, channel, post, int(ok), message, message_id), commit=True)
    q("DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT ?)",
      (LOG_KEEP,), commit=True)


# ============================================================ Limits / Cooldown
def sent_today(channel_id, at=None) -> int:
    day = (at or now_dt()).strftime("%Y-%m-%d")
    r = q("SELECT COUNT(*) n FROM logs WHERE channel_id=? AND ok=1 AND substr(ts,1,10)=?",
          (channel_id, day), one=True)
    return r["n"] if r else 0


def manual_done_today(channel_id, at=None) -> int:
    day = (at or now_dt()).strftime("%Y-%m-%d")
    r = q("SELECT COUNT(*) n FROM manual_done WHERE channel_id=? AND substr(done_at,1,10)=?",
          (channel_id, day), one=True)
    return r["n"] if r else 0


def last_success_at(channel_id):
    r = q("SELECT MAX(ts) ts FROM logs WHERE channel_id=? AND ok=1", (channel_id,), one=True)
    return parse_dt(r["ts"]) if r else None


def last_manual_at(channel_id):
    r = q("SELECT MAX(done_at) ts FROM manual_done WHERE channel_id=?", (channel_id,), one=True)
    return parse_dt(r["ts"]) if r else None


def limit_block(channel, at=None, manual=False):
    """None = darf senden. Sonst (grund, frei_ab_datetime_oder_None)."""
    at = at or now_dt()
    limit = channel.get("daily_limit")
    limit = 1 if limit is None else int(limit)
    if limit > 0:
        count = manual_done_today(channel["id"], at) + sent_today(channel["id"], at)
        if count >= limit:
            frei = datetime(at.year, at.month, at.day) + timedelta(days=1)
            return (f"Tageslimit erreicht ({count}/{limit})", frei)
    cooldown = float(channel.get("cooldown_hours") or 0)
    if cooldown > 0:
        last = last_manual_at(channel["id"]) if manual else last_success_at(channel["id"])
        if last:
            frei = last + timedelta(hours=cooldown)
            if at < frei:
                return (f"Cooldown laeuft bis {fmt(frei)}", frei)
    return None


# ============================================================ Telegram
class TelegramError(Exception):
    def __init__(self, msg, retry_after=0):
        super().__init__(msg)
        self.retry_after = retry_after


async def tg(token, method, data=None, files=None, retries=3):
    url = f"https://api.telegram.org/bot{token}/{method}"
    for attempt in range(max(1, retries)):
        if files:
            for f in files.values():
                if hasattr(f, "seek"):
                    f.seek(0)
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.post(url, data=data, files=files)
            js = r.json()
        except httpx.HTTPError as e:
            err = TelegramError(f"Netzwerkfehler: {e}")
            if attempt < retries - 1:
                await asyncio.sleep(2 ** attempt)
                continue
            raise err from e
        except ValueError:
            err = TelegramError("Ungueltige Antwort von Telegram", 2 ** attempt)
            if attempt < retries - 1:
                await asyncio.sleep(min(60, err.retry_after))
                continue
            raise err
        if js.get("ok"):
            return js["result"]
        retry = (js.get("parameters") or {}).get("retry_after", 0)
        err = TelegramError(js.get("description", "Unbekannter Fehler"), retry)
        if attempt < retries - 1 and (retry or r.status_code >= 500):
            await asyncio.sleep(min(60, max(1, retry) if retry else 2 ** attempt))
            continue
        raise err


async def get_me(token):
    return await tg(token, "getMe")


def normalize_handle(raw: str) -> str:
    """@name, name, t.me/name oder numerische Chat-ID (-100...) zulassen."""
    h = (raw or "").strip()
    h = re.sub(r"^https?://(?:www\.)?(?:t\.me|telegram\.me)/", "", h)
    h = re.sub(r"^(?:www\.)?(?:t\.me|telegram\.me)/", "", h)
    h = h.split("/")[0].split("?")[0].strip()
    if re.fullmatch(r"-?\d+|\+\w+", h):
        return h
    h = h.lower()
    return h if h.startswith("@") else "@" + h


_MEDIA_FLAGS = ("can_send_photos", "can_send_videos", "can_send_documents",
                "can_send_audios", "can_send_video_notes", "can_send_voice_notes",
                "can_send_other_messages", "can_send_polls")


def _media_blocked(perms):
    if perms.get("can_send_media_messages") is False:
        return True
    granular = [k for k in _MEDIA_FLAGS if k in perms]
    return bool(granular) and not any(perms.get(k) for k in granular)


def evaluate_rights(chat, member):
    """Echte Rechtepruefung. Rueckgabe: (can_post, status, grund).
    status: 'bereit' | 'manuell'"""
    status = member.get("status")
    ctype = chat.get("type")
    if status in ("left", "kicked", None):
        return False, "manuell", "Bot ist kein Mitglied"
    notes = []
    slow = chat.get("slow_mode_delay") or 0
    if slow:
        notes.append(f"Slow-Mode {slow} Sek.")
    perms = chat.get("permissions") or {}
    if ctype == "supergroup" and perms.get("can_add_web_page_previews") is False:
        notes.append("Links/Vorschauen gesperrt")
    note = "; ".join(notes)
    if ctype == "channel":
        if status == "creator" or (status == "administrator" and member.get("can_post_messages")):
            return True, "bereit", note
        return False, "manuell", "Kein Post-Recht im Kanal (Bot muss Admin mit 'Nachrichten posten' sein)"
    # Gruppe / Supergruppe / privat
    if status in ("creator", "administrator"):
        return True, "bereit", note
    if status == "restricted":
        if member.get("can_send_messages") is False:
            return False, "manuell", "Bot ist eingeschraenkt: darf keine Nachrichten senden"
        if _media_blocked(member):
            notes.append("Medien gesperrt, nur Text")
        return True, "bereit", "; ".join(notes)
    # normales Mitglied: Gruppen-Standardrechte gelten
    if perms.get("can_send_messages") is False:
        return False, "manuell", "Mitglieder duerfen in dieser Gruppe nicht schreiben"
    if _media_blocked(perms):
        notes.append("Medien gesperrt, nur Text")
    return True, "bereit", "; ".join(notes)


async def check_channel(token, handle):
    chat = await tg(token, "getChat", {"chat_id": handle})
    me = await get_me(token)
    member = await tg(token, "getChatMember", {"chat_id": chat["id"], "user_id": me["id"]})
    try:
        count = await tg(token, "getChatMemberCount", {"chat_id": chat["id"]})
    except TelegramError:
        count = 0
    can_post, status, reason = evaluate_rights(chat, member)
    return {"chat_id": str(chat["id"]), "title": chat.get("title") or handle,
            "type": chat.get("type"), "subscribers": count,
            "can_post": bool(can_post), "status": status, "reason": reason,
            "member_status": member.get("status")}


_UPLOAD_NAME = re.compile(r"^[0-9a-f]{32}\.(jpg|jpeg|png|webp|gif)$")


def resolve_media(media):
    """Nur http(s)-URLs oder Uploads direkt unter DATA/uploads zulassen."""
    if not media:
        return None
    if media.startswith(("http://", "https://")):
        return media if urlparse(media).netloc else None
    if not media.startswith("uploads/"):
        return None
    name = media[len("uploads/"):]
    if "/" in name or "\\" in name or not _UPLOAD_NAME.fullmatch(name):
        return None
    p = (UPLOADS / name).resolve()
    if UPLOADS.resolve() not in p.parents or not p.is_file():
        return None
    return str(p)


async def send_post(token, chat_id, post, retries=3):
    buttons = json.loads(post.get("buttons_json") or "[]")
    markup = ""
    if buttons:
        markup = json.dumps({"inline_keyboard": [[{"text": b["text"], "url": b["url"]}]
                                                   for b in buttons]})
    media = resolve_media(post.get("media_path"))
    data = {"chat_id": chat_id}
    if markup:
        data["reply_markup"] = markup
    if media:
        data["caption"] = (post.get("text") or "")[:1024]
        if str(media).startswith(("http://", "https://")):
            data["photo"] = media
            return await tg(token, "sendPhoto", data, retries=retries)
        with open(media, "rb") as f:
            return await tg(token, "sendPhoto", data, files={"photo": f}, retries=retries)
    data["text"] = post["text"]
    return await tg(token, "sendMessage", data, retries=retries)


async def notify_admin(text):
    chat = get_setting("admin_chat_id")
    token = decrypt(get_setting("bot_token") or "")
    if get_setting("notify_errors") == "1" and chat and token:
        try:
            await tg(token, "sendMessage", {"chat_id": chat, "text": f"PostBot: {text}"})
        except TelegramError:
            pass


# ============================================================ Scheduler
sched = AsyncIOScheduler()
schedule_lock = asyncio.Lock()
FAIL_LIMIT = 3


def job_id(sid):
    return f"schedule-{sid}"


def schedule_job(sid, when: datetime):
    """Einmal-Job zum Zeitpunkt `when`. Ohne laufenden Scheduler nur DB-Stand."""
    if not sched.running:
        return
    sched.add_job(run_schedule, DateTrigger(run_date=when), args=[sid],
                  id=job_id(sid), replace_existing=True, max_instances=1, coalesce=True,
                  misfire_grace_time=None)


def remove_job(sid):
    if sched.running and sched.get_job(job_id(sid)):
        sched.remove_job(job_id(sid))


def skip_missed(next_run: datetime, interval_min: int, at=None) -> datetime:
    """Verpasste Termine ueberspringen statt nachholen: naechster Termin in Zukunft."""
    at = at or now_dt()
    step = timedelta(minutes=max(1, int(interval_min)))
    if next_run > at:
        return next_run
    return next_run + step * (math.floor((at - next_run) / step) + 1)


async def run_schedule(sid):
    async with schedule_lock:
        try:
            return await _run_schedule(sid)
        except Exception as e:
            q("UPDATE schedules SET status='pausiert', next_run=NULL, last_error=? WHERE id=?",
              (f"Interner Fehler: {e}", sid), commit=True)
            remove_job(sid)
            log("-", f"Schedule {sid}", False, f"Interner Fehler: {e}")
            return 0


async def _run_schedule(sid):
    s = q("SELECT * FROM schedules WHERE id=?", (sid,), one=True)
    if not s or s["status"] != "aktiv":
        return 0
    if get_setting("auto_posting") != "1":
        return 0
    interval = max(1, int(s["interval_min"] or 20))
    post = q("SELECT * FROM posts WHERE id=?", (s["post_id"],), one=True)
    token = decrypt(get_setting("bot_token") or "")
    chans = q("""SELECT c.* FROM channels c JOIN schedule_channels sc ON sc.channel_id=c.id
                 WHERE sc.schedule_id=? AND c.active=1 AND c.mode='auto' AND c.can_post=1""",
              (sid,))
    successes = 0
    blocked_until = None
    telegram_fails = 0
    fatal = ""
    if not post:
        fatal = "Post fehlt"
        log("-", f"Schedule {sid}", False, fatal)
    elif not token:
        fatal = "Bot-Token fehlt oder ist unlesbar"
        log("-", post["title"], False, fatal)
    elif not chans:
        fatal = "Keine aktiven Auto-Kanaele im Plan"
        log("-", post["title"], False, fatal)
    else:
        delay = 3.0 if get_setting("rate_limit") == "1" else 1.0
        for ch in chans:
            block = limit_block(ch)
            if block:
                log(ch["handle"], post["title"], False, f"Uebersprungen: {block[0]}",
                    channel_id=ch["id"])
                if block[1] and (blocked_until is None or block[1] < blocked_until):
                    blocked_until = block[1]
                continue
            try:
                result = await send_post(token, ch["chat_id"] or ch["handle"], post)
                mid = result.get("message_id") if isinstance(result, dict) else None
                log(ch["handle"], post["title"], True, "", channel_id=ch["id"], message_id=mid)
                q("UPDATE channels SET last_post_at=? WHERE id=?", (now(), ch["id"]), commit=True)
                successes += 1
            except TelegramError as e:
                telegram_fails += 1
                log(ch["handle"], post["title"], False, str(e), channel_id=ch["id"])
                await notify_admin(f"Fehler bei {ch['handle']}: {e}")
            await asyncio.sleep(delay)
    # Gesendet zaehlt nur bei Erfolg: Fehlrunde erhoeht den Zaehler nicht.
    sent = int(s["sent"] or 0) + (1 if successes > 0 else 0)
    # Limit/Cooldown-Skips sind keine Fehlrunden: Plan wartet bis frei_ab.
    if successes > 0:
        fails = 0
    elif telegram_fails or fatal:
        fails = int(s["fails"] or 0) + 1
    else:
        fails = int(s["fails"] or 0)
    reason = fatal or (f"{fails} Runde" + ("" if fails == 1 else "n") +
                       " ohne Erfolg (Limit/Cooldown oder Telegram-Fehler)" if fails else None)
    if fatal or fails >= FAIL_LIMIT:
        q("UPDATE schedules SET sent=?, fails=?, status='pausiert', next_run=NULL, last_error=? WHERE id=?",
          (sent, fails, reason, sid), commit=True)
        remove_job(sid)
    elif successes > 0 and sent >= int(s["repeat_count"] or 1):
        q("UPDATE schedules SET sent=?, fails=0, last_error=NULL, status='fertig', next_run=NULL WHERE id=?",
          (sent, sid), commit=True)
        remove_job(sid)
    else:
        nxt = now_dt() + timedelta(minutes=interval)
        if blocked_until and successes == 0 and blocked_until > nxt:
            nxt = blocked_until + timedelta(seconds=5)
        q("UPDATE schedules SET sent=?, fails=?, last_error=?, next_run=? WHERE id=?",
          (sent, fails, reason, fmt(nxt), sid), commit=True)
        schedule_job(sid, nxt)
    return successes


def restore_jobs():
    """Neustart sendet NICHT sofort: next_run aus DB, Verpasstes ueberspringen."""
    auto = get_setting("auto_posting") == "1"
    for s in q("SELECT * FROM schedules WHERE status='aktiv'"):
        interval = max(1, int(s["interval_min"] or 20))
        nxt = parse_dt(s["next_run"])
        if nxt is None:
            nxt = now_dt() + timedelta(minutes=interval)
        elif nxt <= now_dt():
            nxt = skip_missed(nxt, interval)
        q("UPDATE schedules SET next_run=? WHERE id=?", (fmt(nxt), s["id"]), commit=True)
        if auto:
            schedule_job(s["id"], nxt)
        else:
            remove_job(s["id"])


# ============================================================ App
@asynccontextmanager
async def lifespan(_app):
    validate_config()
    init_db()
    if not sched.running:
        sched.start()
    restore_jobs()
    yield
    if sched.running:
        sched.shutdown(wait=False)


app = FastAPI(title="PostBot", version=VERSION, lifespan=lifespan)
app.add_middleware(SessionMiddleware,
                   secret_key=SESSION_SECRET or "nur-fuer-import-ohne-start",
                   max_age=60 * 60 * 24 * 7, same_site="lax")


def require_login(request: Request):
    if not request.session.get("user"):
        raise HTTPException(401, "Nicht eingeloggt")


class TokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class TokenTestIn(BaseModel):
    token: str | None = Field(default=None, max_length=200)


class SettingsIn(BaseModel):
    auto_posting: bool
    rate_limit: bool
    notify_errors: bool
    admin_chat_id: str | None = None


class ButtonIn(BaseModel):
    text: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=8, max_length=500)

    @field_validator("url")
    @classmethod
    def url_ok(cls, v):
        p = urlparse(v.strip())
        if p.scheme not in ("http", "https") or not p.netloc:
            raise ValueError("Button-URL muss mit http:// oder https:// beginnen")
        return v.strip()


class PostIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=4096)
    media_path: str | None = Field(default=None, max_length=500)
    buttons: list[ButtonIn] = Field(default_factory=list, max_length=5)

    @field_validator("media_path")
    @classmethod
    def media_ok(cls, v):
        if not v:
            return v
        if v.startswith(("http://", "https://")):
            if not urlparse(v).netloc:
                raise ValueError("Bild-URL ungueltig")
            return v
        if not v.startswith("uploads/") or not _UPLOAD_NAME.fullmatch(v[len("uploads/"):]):
            raise ValueError("Bild muss eine http(s)-URL oder ein Upload sein")
        return v


class ImportIn(BaseModel):
    handles: list[str] = Field(max_length=200)


class ChannelIn(BaseModel):
    handle: str = Field(min_length=2, max_length=100)
    mode: str = "auto"
    daily_limit: int = Field(default=1, ge=0, le=100)
    cooldown_hours: float = Field(default=0, ge=0, le=24 * 30)
    note: str = Field(default="", max_length=300)


class ChannelPatch(BaseModel):
    active: bool | None = None
    mode: str | None = None
    daily_limit: int | None = Field(default=None, ge=0, le=100)
    cooldown_hours: float | None = Field(default=None, ge=0, le=24 * 30)
    note: str | None = Field(default=None, max_length=300)


class ScheduleIn(BaseModel):
    post_id: int
    channel_ids: list[int] = Field(min_length=1, max_length=100)
    repeat_count: int = Field(ge=1, le=20)
    interval_min: int = Field(ge=1, le=1440)
    start_in_min: int = Field(default=0, ge=0, le=60 * 24 * 30)


class ManualDoneIn(BaseModel):
    channel_id: int
    post_id: int | None = None


LOGIN_HTML = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PostBot Login</title>
<style>body{background:#0a1224;color:#f1f5f9;font-family:system-ui;display:grid;place-items:center;height:100vh;margin:0}
form{background:#111c36;border:1px solid #22304f;padding:24px;border-radius:16px;width:300px;display:grid;gap:12px}
input,button{padding:12px;border-radius:10px;border:1px solid #22304f;font-size:16px;background:#0b1429;color:#f1f5f9}
button{background:#0a84d6;color:#fff;border:0;font-weight:600}.err{color:#f87171;margin:0}</style></head>
<body><form method="post" action="/login"><h2 style="margin:0">PostBot</h2>{{ERR}}
<input type="password" name="password" placeholder="Passwort" autofocus autocomplete="current-password">
<button>Anmelden</button></form></body></html>"""

_LOGIN_ERRORS = {"1": "Falsches Passwort", "2": "Zu viele Fehlversuche. Bitte spaeter erneut versuchen."}


@app.get("/login", response_class=HTMLResponse)
async def login_page(error: str = ""):
    msg = _LOGIN_ERRORS.get(error, "")
    block = f"<p class='err'>{html.escape(msg)}</p>" if msg else ""
    return LOGIN_HTML.replace("{{ERR}}", block)


@app.post("/login")
async def login(request: Request, password: str = Form(...)):
    ip = request.client.host if request.client else "?"
    if login_locked(ip):
        return RedirectResponse("/login?error=2", status_code=303)
    if check_admin_password(password):
        login_succeeded(ip)
        request.session["user"] = "admin"
        return RedirectResponse("/", status_code=303)
    login_failed(ip)
    code = "2" if login_locked(ip) else "1"
    return RedirectResponse(f"/login?error={code}", status_code=303)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    if not request.session.get("user"):
        return RedirectResponse("/login", status_code=303)
    f = BASE / "static" / "index.html"
    if f.exists():
        return f.read_text(encoding="utf-8")
    return "<h1>PostBot</h1><p>static/index.html fehlt.</p>"


@app.get("/health")
async def health():
    return {"status": "ok", "version": VERSION}


@app.get("/media/{name}")
async def media_file(name: str, _=Depends(require_login)):
    safe = Path(name).name
    p = UPLOADS / safe
    if not p.is_file():
        raise HTTPException(404, "Datei nicht gefunden")
    return FileResponse(p)


# ---- Einstellungen / Token
@app.post("/api/settings/test")
async def test_connection(data: TokenTestIn | None = None, _=Depends(require_login)):
    """Testet den eingetippten Token (falls uebergeben), sonst den gespeicherten.
    Speichert nichts."""
    token = (data.token.strip() if data and data.token else "") or \
        decrypt(get_setting("bot_token") or "")
    if not token:
        raise HTTPException(400, "Kein Bot-Token eingegeben oder gespeichert")
    try:
        me = await get_me(token)
    except TelegramError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=502)
    return {"ok": True, "username": me.get("username")}


@app.post("/api/settings/token")
async def save_token(data: TokenIn, _=Depends(require_login)):
    """Speichern nur nach erfolgreichem getMe mit genau diesem Token."""
    token = data.token.strip()
    try:
        me = await get_me(token)
    except TelegramError as e:
        return JSONResponse({"ok": False, "error": f"Token nicht gespeichert: {e}"},
                            status_code=502)
    old = decrypt(get_setting("bot_token") or "")
    changed = token != old
    set_setting("bot_token", encrypt(token))
    set_setting("bot_username", me.get("username") or "")
    if changed:
        q("UPDATE channels SET can_post=0, mode='manuell', last_error=NULL "
          "WHERE can_post!=0 OR mode!='manuell'", commit=True)
    return {"ok": True, "username": me.get("username"), "channels_reset": changed}


@app.get("/api/settings")
async def get_settings(_=Depends(require_login)):
    return {"has_token": bool(decrypt(get_setting("bot_token") or "")),
            "bot_username": get_setting("bot_username") or "",
            "auto_posting": get_setting("auto_posting") == "1",
            "rate_limit": get_setting("rate_limit") == "1",
            "notify_errors": get_setting("notify_errors") == "1",
            "admin_chat_id": get_setting("admin_chat_id") or "",
            "version": VERSION}


@app.put("/api/settings")
async def save_settings(data: SettingsIn, _=Depends(require_login)):
    old = get_setting("auto_posting")
    new = "1" if data.auto_posting else "0"
    set_setting("auto_posting", new)
    set_setting("rate_limit", "1" if data.rate_limit else "0")
    set_setting("notify_errors", "1" if data.notify_errors else "0")
    set_setting("admin_chat_id", data.admin_chat_id or "")
    if old != new:
        if new == "1":
            restore_jobs()
        else:
            for s in q("SELECT id FROM schedules WHERE status='aktiv'"):
                remove_job(s["id"])
    return {"ok": True}


# ---- Posts
@app.get("/api/posts")
async def list_posts(limit: int = 100, _=Depends(require_login)):
    return q("SELECT * FROM posts ORDER BY id DESC LIMIT ?", (min(limit, 500),))


def _post_values(data: PostIn):
    return (data.title.strip(), data.text, data.media_path or None,
            json.dumps([b.model_dump() for b in data.buttons]))


@app.post("/api/posts", status_code=201)
async def create_post(data: PostIn, _=Depends(require_login)):
    pid = q("INSERT INTO posts (title,text,media_path,buttons_json,created,updated) "
            "VALUES (?,?,?,?,?,?)", (*_post_values(data), now(), now()), commit=True)
    warn = bool(data.media_path and len(data.text) > 1024)
    return {"id": pid, "caption_warning": warn}


@app.put("/api/posts/{pid}")
async def update_post(pid: int, data: PostIn, _=Depends(require_login)):
    if not q("SELECT 1 FROM posts WHERE id=?", (pid,), one=True):
        raise HTTPException(404, "Post nicht gefunden")
    q("UPDATE posts SET title=?,text=?,media_path=?,buttons_json=?,updated=? WHERE id=?",
      (*_post_values(data), now(), pid), commit=True)
    return {"ok": True, "caption_warning": bool(data.media_path and len(data.text) > 1024)}


@app.delete("/api/posts/{pid}")
async def delete_post(pid: int, _=Depends(require_login)):
    for s in q("SELECT id FROM schedules WHERE post_id=?", (pid,)):
        remove_job(s["id"])
        q("DELETE FROM schedule_channels WHERE schedule_id=?", (s["id"],), commit=True)
    q("DELETE FROM schedules WHERE post_id=?", (pid,), commit=True)
    q("DELETE FROM manual_done WHERE post_id=?", (pid,), commit=True)
    q("DELETE FROM posts WHERE id=?", (pid,), commit=True)
    return {"ok": True}


_UPLOAD_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


@app.post("/api/posts/upload")
async def upload_image(file: UploadFile = File(...), _=Depends(require_login)):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in _UPLOAD_EXT:
        raise HTTPException(400, "Nur Bilddateien (jpg, png, webp, gif) erlaubt")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Bild zu gross (max. 10 MB)")
    if not data:
        raise HTTPException(400, "Datei ist leer")
    name = f"{uuid.uuid4().hex}{ext}"
    (UPLOADS / name).write_bytes(data)
    return {"media_path": f"uploads/{name}", "url": f"/media/{name}"}


# ---- Kanaele & Gruppen
@app.get("/api/channels")
async def list_channels(_=Depends(require_login)):
    rows = q("SELECT * FROM channels ORDER BY id DESC")
    for r in rows:
        block = limit_block(r, manual=(r["mode"] == "manuell"))
        r["sent_today"] = sent_today(r["id"])
        r["manual_done_today"] = manual_done_today(r["id"])
        r["locked"] = bool(block)
        r["lock_reason"] = block[0] if block else ""
        r["available_at"] = fmt(block[1]) if block and block[1] else None
        r["status"] = "bereit" if (r["mode"] == "auto" and r["can_post"]) else \
            ("manuell" if r["mode"] == "manuell" else "fehler")
    return rows


async def test_one(ch):
    token = decrypt(get_setting("bot_token") or "")
    if not token:
        q("UPDATE channels SET can_post=0,mode='manuell',last_error=?,last_test=? WHERE id=?",
          ("Kein Bot-Token gespeichert", now(), ch["id"]), commit=True)
        return {"id": ch["id"], "handle": ch["handle"], "ok": False, "status": "fehler",
                "error": "Kein Bot-Token gespeichert", "reason": "Kein Bot-Token gespeichert"}
    try:
        info = await check_channel(token, ch["handle"])
    except TelegramError as e:
        q("UPDATE channels SET can_post=0,mode='manuell',last_error=?,last_test=? WHERE id=?",
          (str(e), now(), ch["id"]), commit=True)
        return {"id": ch["id"], "handle": ch["handle"], "ok": False, "status": "fehler",
                "error": str(e), "reason": str(e)}
    # Manuell gewaehlte Kanaele bleiben manuell; Auto nur bei Recht.
    mode = ch["mode"] if ch.get("mode") == "manuell" else ("auto" if info["can_post"] else "manuell")
    q("""UPDATE channels SET chat_id=?,title=?,type=?,subscribers=?,can_post=?,mode=?,
         last_error=?,last_test=? WHERE id=?""",
      (info["chat_id"], info["title"], info["type"], info["subscribers"],
       int(info["can_post"]), mode, info["reason"] or None, now(), ch["id"]), commit=True)
    return {"id": ch["id"], "handle": ch["handle"], "ok": info["can_post"], **info}


async def add_and_test(raw, mode="auto", daily_limit=1, cooldown_hours=0, note=""):
    handle = normalize_handle(raw)
    q("INSERT OR IGNORE INTO channels (handle,mode,daily_limit,cooldown_hours,note) VALUES (?,?,?,?,?)",
      (handle, "manuell" if mode == "manuell" else "auto", daily_limit, cooldown_hours, note),
      commit=True)
    ch = q("SELECT * FROM channels WHERE handle=?", (handle,), one=True)
    if mode == "manuell":
        q("UPDATE channels SET mode='manuell' WHERE id=?", (ch["id"],), commit=True)
        return {"id": ch["id"], "handle": handle, "ok": False, "status": "manuell",
                "reason": "Manueller Modus gewaehlt", "title": ch.get("title"),
                "subscribers": ch.get("subscribers") or 0, "can_post": False}
    return await test_one(ch)


@app.post("/api/channels", status_code=201)
async def create_channel(data: ChannelIn, _=Depends(require_login)):
    if data.mode not in ("auto", "manuell"):
        raise HTTPException(400, "mode: auto oder manuell")
    return await add_and_test(data.handle, data.mode, data.daily_limit,
                              data.cooldown_hours, data.note)


@app.post("/api/channels/import")
async def import_channels(data: ImportIn, _=Depends(require_login)):
    results = []
    for h in data.handles[:200]:
        if h and h.strip():
            results.append(await add_and_test(h))
            await asyncio.sleep(0.4)
    return {"results": results}


@app.post("/api/channels/{cid}/test")
async def test_channel(cid: int, _=Depends(require_login)):
    ch = q("SELECT * FROM channels WHERE id=?", (cid,), one=True)
    if not ch:
        raise HTTPException(404, "Kanal nicht gefunden")
    return await test_one(ch)


@app.patch("/api/channels/{cid}")
async def patch_channel(cid: int, data: ChannelPatch, _=Depends(require_login)):
    ch = q("SELECT * FROM channels WHERE id=?", (cid,), one=True)
    if not ch:
        raise HTTPException(404, "Kanal nicht gefunden")
    if data.mode is not None:
        if data.mode not in ("auto", "manuell"):
            raise HTTPException(400, "mode: auto oder manuell")
        if data.mode == "auto" and not ch["can_post"]:
            raise HTTPException(400, "Auto-Modus nur mit geprueftem Bot-Post-Recht. "
                                     "Bitte zuerst im Tester pruefen.")
    sets, args = [], []
    for field in ("active", "mode", "daily_limit", "cooldown_hours", "note"):
        val = getattr(data, field)
        if val is not None:
            sets.append(f"{field}=?")
            args.append(int(val) if field == "active" else val)
    if sets:
        q(f"UPDATE channels SET {','.join(sets)} WHERE id=?", (*args, cid), commit=True)
    return {"ok": True}


@app.delete("/api/channels/{cid}")
async def delete_channel(cid: int, _=Depends(require_login)):
    affected = [r["schedule_id"] for r in q(
        "SELECT DISTINCT schedule_id FROM schedule_channels WHERE channel_id=?", (cid,))]
    q("DELETE FROM schedule_channels WHERE channel_id=?", (cid,), commit=True)
    q("DELETE FROM manual_done WHERE channel_id=?", (cid,), commit=True)
    q("DELETE FROM channels WHERE id=?", (cid,), commit=True)
    for sid in affected:
        left = q("SELECT COUNT(*) n FROM schedule_channels WHERE schedule_id=?",
                 (sid,), one=True)["n"]
        if not left:
            remove_job(sid)
            q("UPDATE schedules SET status='fertig', next_run=NULL, last_error='Keine Kanaele mehr' "
              "WHERE id=? AND status='aktiv'", (sid,), commit=True)
    return {"ok": True}


# ---- Heute (manuelle Tagesliste)
@app.get("/api/today")
async def today(post_id: int | None = None, _=Depends(require_login)):
    post = None
    if post_id:
        post = q("SELECT * FROM posts WHERE id=?", (post_id,), one=True)
    if post is None:
        post = q("SELECT * FROM posts ORDER BY id DESC LIMIT 1", one=True)
    rows = q("SELECT * FROM channels WHERE mode='manuell' AND active=1 ORDER BY id")
    items = []
    for r in rows:
        block = limit_block(r, manual=True)
        last = last_manual_at(r["id"])
        items.append({**r, "done_today": manual_done_today(r["id"]),
                      "locked": bool(block), "lock_reason": block[0] if block else "",
                      "available_at": fmt(block[1]) if block and block[1] else None,
                      "last_done_at": fmt(last) if last else None})
    done = sum(1 for i in items if i["locked"])
    return {"post": post, "items": items, "total": len(items), "done": done}


@app.post("/api/today/done")
async def today_done(data: ManualDoneIn, _=Depends(require_login)):
    ch = q("SELECT * FROM channels WHERE id=?", (data.channel_id,), one=True)
    if not ch:
        raise HTTPException(404, "Kanal nicht gefunden")
    if ch["mode"] != "manuell" or not ch["active"]:
        raise HTTPException(400, "Kanal ist nicht aktiv/manuell")
    block = limit_block(ch, manual=True)
    if block:
        raise HTTPException(409, block[0])
    q("INSERT INTO manual_done (channel_id,post_id,done_at) VALUES (?,?,?)",
      (data.channel_id, data.post_id, now()), commit=True)
    q("UPDATE channels SET last_post_at=? WHERE id=?", (now(), data.channel_id), commit=True)
    return {"ok": True, "done_at": now()}


# ---- Sendeplan
@app.get("/api/schedules")
async def list_schedules(status: str | None = None, limit: int = 100, _=Depends(require_login)):
    sql = """SELECT s.*, p.title AS post_title,
             (SELECT GROUP_CONCAT(c.handle, ', ') FROM schedule_channels sc
              JOIN channels c ON c.id=sc.channel_id WHERE sc.schedule_id=s.id) AS channels
             FROM schedules s LEFT JOIN posts p ON p.id=s.post_id"""
    args = ()
    if status:
        sql += " WHERE s.status=?"
        args = (status,)
    return q(sql + " ORDER BY s.id DESC LIMIT ?", args + (min(limit, 500),))


@app.post("/api/schedules", status_code=201)
async def start_schedule(data: ScheduleIn, _=Depends(require_login)):
    if not q("SELECT 1 FROM posts WHERE id=?", (data.post_id,), one=True):
        raise HTTPException(404, "Post nicht gefunden")
    if not decrypt(get_setting("bot_token") or ""):
        raise HTTPException(400, "Kein gueltiges Bot-Token gespeichert")
    if get_setting("auto_posting") != "1":
        raise HTTPException(400, "Auto-Posting ist aus – zuerst im Dashboard starten")
    for cid in data.channel_ids:
        ch = q("SELECT * FROM channels WHERE id=?", (cid,), one=True)
        if not ch:
            raise HTTPException(404, f"Kanal {cid} nicht gefunden")
        if not ch["active"] or ch["mode"] != "auto" or not ch["can_post"]:
            raise HTTPException(400, f"{ch['handle']} hat kein geprueftes Auto-Post-Recht "
                                     "(manueller Modus = Heute-Liste)")
    first = now_dt() + timedelta(minutes=data.start_in_min, seconds=5 if data.start_in_min == 0 else 0)
    sid = q("INSERT INTO schedules (post_id,repeat_count,interval_min,next_run,created) "
            "VALUES (?,?,?,?,?)",
            (data.post_id, data.repeat_count, data.interval_min, fmt(first), now()), commit=True)
    for cid in data.channel_ids:
        q("INSERT OR IGNORE INTO schedule_channels VALUES (?,?)", (sid, cid), commit=True)
    schedule_job(sid, first)
    return {"id": sid, "next_run": fmt(first)}


@app.patch("/api/schedules/{sid}")
async def toggle_schedule(sid: int, action: str, _=Depends(require_login)):
    s = q("SELECT * FROM schedules WHERE id=?", (sid,), one=True)
    if not s:
        raise HTTPException(404, "Nicht gefunden")
    if action == "pause":
        remove_job(sid)
        q("UPDATE schedules SET status='pausiert', next_run=NULL, last_error=NULL WHERE id=?",
          (sid,), commit=True)
        return {"ok": True, "status": "pausiert"}
    if action == "resume":
        if s["status"] != "pausiert":
            raise HTTPException(400, "Nur pausierte Plaene koennen fortgesetzt werden")
        # Weiter sendet NICHT sofort: naechster Termin nach einem Intervall.
        nxt = now_dt() + timedelta(minutes=max(1, int(s["interval_min"] or 20)))
        q("UPDATE schedules SET status='aktiv', fails=0, last_error=NULL, next_run=? WHERE id=?",
          (fmt(nxt), sid), commit=True)
        schedule_job(sid, nxt)
        return {"ok": True, "status": "aktiv", "next_run": fmt(nxt)}
    raise HTTPException(400, "action: pause oder resume")


@app.delete("/api/schedules/{sid}")
async def cancel_schedule(sid: int, _=Depends(require_login)):
    remove_job(sid)
    q("DELETE FROM schedule_channels WHERE schedule_id=?", (sid,), commit=True)
    q("DELETE FROM schedules WHERE id=?", (sid,), commit=True)
    return {"ok": True}


# ---- Dashboard
@app.get("/api/dashboard")
async def dashboard(_=Depends(require_login)):
    one = lambda sql, a=(): q(sql, a, one=True)["n"]
    act = q("SELECT * FROM schedules WHERE status='aktiv' ORDER BY next_run")
    queue = sum(max(0, int(s["repeat_count"] or 0) - int(s["sent"] or 0)) for s in act)
    nxt = act[0]["next_run"] if act else None
    return {
        "stats": {
            "posts": one("SELECT COUNT(*) n FROM posts"),
            "channels": one("SELECT COUNT(*) n FROM channels"),
            "subscribers": one("SELECT COALESCE(SUM(subscribers),0) n FROM channels"),
            "sent_ok": one("SELECT COUNT(*) n FROM logs WHERE ok=1"),
            "sent_err": one("SELECT COUNT(*) n FROM logs WHERE ok=0 AND message NOT LIKE 'Uebersprungen%'"),
            "skipped": one("SELECT COUNT(*) n FROM logs WHERE ok=0 AND message LIKE 'Uebersprungen%'"),
            "active_schedules": len(act),
            "queue": queue,
            "next_run": nxt,
            "interval_min": act[0]["interval_min"] if act else None,
        },
        "recent_logs": q("SELECT * FROM logs ORDER BY id DESC LIMIT 20"),
        "next_schedules": q("""SELECT s.*, p.title AS post_title,
            (SELECT GROUP_CONCAT(c.handle, ', ') FROM schedule_channels sc
             JOIN channels c ON c.id=sc.channel_id WHERE sc.schedule_id=s.id) AS channels
            FROM schedules s LEFT JOIN posts p ON p.id=s.post_id
            WHERE s.status='aktiv' ORDER BY s.next_run LIMIT 10"""),
        "bot_active": get_setting("auto_posting") == "1" and bool(get_setting("bot_token")),
        "bot_username": get_setting("bot_username") or "",
        "has_token": bool(get_setting("bot_token")),
        "version": VERSION,
    }


if __name__ == "__main__":
    validate_config()
    uvicorn.run(app, host=HOST, port=PORT)
