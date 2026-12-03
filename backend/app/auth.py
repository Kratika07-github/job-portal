"""
Sign-in for the portal: email + password, anyone can sign up. Admins (users.is_admin, set with
python -m app.admin) also get the /v1/admin routes; everyone else gets the same access as before.

  POST /v1/auth/signup  {email, password, name?}  -> creates the account and signs in
  POST /v1/auth/login   {email, password}         -> signs in
  POST /v1/auth/logout                            -> signs out this browser
  GET  /v1/auth/me                                -> the signed-in user (with is_admin), or 401
  POST /v1/auth/forgot-password {email}           -> emails a one-use reset link (same answer whether or not
                                                     the email has an account, so it cannot be used to find accounts)
  POST /v1/auth/reset-password  {token, password} -> sets the new password and signs out every browser

Stored in MongoDB (users, user_sessions, password_resets; app/mongo). A signed-in browser holds a random token in an httpOnly cookie; the database keeps only its SHA-256, so a copy
of the database cannot be used to sign in. Passwords are stored as scrypt hashes (Python standard library).
Every other /v1 route needs a signed-in user (require_user); /v1/admin needs an admin (require_admin). Too many wrong passwords for one email in a short
time are refused for a while.
"""

from __future__ import annotations

import hashlib
import html as htmllib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from app.config import get_settings
from app.mailer import send_email
from app.mongo.docs import Doc, save

COOKIE = "jp_session"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
MAX_FAILS = 8          # wrong passwords per email ...
FAIL_WINDOW = 15 * 60  # ... within this many seconds -> wait
SEEN_EVERY = timedelta(minutes=5)  # users.last_seen_at is written at most this often per user
MAX_RESET_MAILS = 3        # reset emails per address ...
RESET_MAIL_WINDOW = 60 * 60  # ... within this many seconds
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()
_reset_mails: dict[str, list[float]] = {}

router = APIRouter(prefix="/v1/auth", tags=["auth"])


# ---------------------------------------------------------------- passwords

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(digest) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


# ---------------------------------------------------------------- storage (MongoDB, cluster 1)

def _db():
    from app.mongo.client import main_db

    return main_db()


def find_user(**query) -> Doc | None:
    col = _db()["users"]
    d = col.find_one(query)
    return Doc(d, col) if d else None


def _insert(collection: str, data: dict) -> Doc:
    from app.mongo import ids

    db = _db()
    new_id = ids.next_id(db, collection)
    doc = {"_id": new_id, "id": new_id, **data}
    db[collection].insert_one(doc)
    return Doc(doc, db[collection])


def create_user(email: str, name: str | None, password_hash: str, is_admin: bool) -> Doc:
    """Raises pymongo DuplicateKeyError when the email is taken (unique index)."""
    now = datetime.now(timezone.utc)
    return _insert("users", {"email": email, "name": name, "password_hash": password_hash, "is_admin": is_admin,
                             "created_at": now, "last_login_at": None, "last_seen_at": None})


# ---------------------------------------------------------------- sessions

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(user: Doc, response: Response) -> None:
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    _insert("user_sessions", {"token_hash": _token_hash(token), "user_id": user.id, "created_at": now,
                              "expires_at": now + timedelta(days=settings.session_days)})
    user.last_login_at = now
    user.last_seen_at = now
    save(user)
    _db()["user_sessions"].delete_many({"expires_at": {"$lt": now}})  # tidy up old sessions
    response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                        secure=settings.session_cookie_secure, samesite=settings.session_cookie_samesite, path="/")


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def current_user(db, token: str | None) -> Doc | None:
    if not token:
        return None
    row = _db()["user_sessions"].find_one({"token_hash": _token_hash(token)})
    now = datetime.now(timezone.utc)
    if row is None or _aware(row["expires_at"]) < now:
        return None
    user = find_user(_id=row["user_id"])
    if user is not None and (user.last_seen_at is None or now - _aware(user.last_seen_at) > SEEN_EVERY):
        user.last_seen_at = now  # "last active" on the admin Users page
        try:
            save(user)
        except Exception:  # e.g. the cluster is full and refuses writes: signing in must still work (3 Dec)
            pass
    return user


def require_user(jp_session: str | None = Cookie(default=None)) -> Doc:
    """Dependency for every protected route: 401 when not signed in."""
    user = current_user(None, jp_session)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user


def require_admin(user: Doc = Depends(require_user)) -> Doc:
    """Dependency for the admin routes: 403 for a signed-in user who is not an admin."""
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only admins can open this page")
    return user


# ---------------------------------------------------------------- wrong-password limit

def _too_many(email: str) -> bool:
    now = time.monotonic()
    with _fails_lock:
        recent = [t for t in _fails.get(email, []) if now - t < FAIL_WINDOW]
        _fails[email] = recent
        return len(recent) >= MAX_FAILS


def _failed(email: str) -> None:
    with _fails_lock:
        _fails.setdefault(email, []).append(time.monotonic())


# ---------------------------------------------------------------- routes

class SignupIn(BaseModel):
    email: str
    password: str
    name: str | None = None


class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    name: str | None
    is_admin: bool = False


def _out(user: Doc) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, is_admin=bool(user.is_admin))


def _clean_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL.match(email) or len(email) > 254:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    return email


@router.post("/signup", response_model=UserOut)
def signup(body: SignupIn, response: Response) -> UserOut:
    from pymongo.errors import DuplicateKeyError

    email = _clean_email(body.email)
    if len(body.password or "") < MIN_PASSWORD:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD} characters")
    taken = HTTPException(status_code=409, detail="An account with this email already exists. Sign in instead")
    if find_user(email=email):
        raise taken
    name = (body.name or "").strip()[:120] or None
    try:
        user = create_user(email, name, hash_password(body.password), is_admin=False)
    except DuplicateKeyError:  # signed up a moment ago in another tab
        raise taken
    _start_session(user, response)
    _notify("user.created", f"New account: {name or email}", email, link="/admin/users")
    _audit("user.signup", user, "user", user.id)
    return _out(user)


def _audit(action: str, user=None, entity_type=None, entity_id=None, **kw) -> None:
    from app import audit

    audit.record(action, user, entity_type, entity_id, **kw)


def _notify(kind: str, title: str, message: str = "", **kw) -> None:
    from app.notify import notify

    notify(kind, title, message, **kw)


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response) -> UserOut:
    email = _clean_email(body.email)
    if _too_many(email):
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Try again in 15 minutes")
    user = find_user(email=email)
    if user is None or not check_password(body.password or "", user.password_hash or ""):
        _failed(email)
        _audit("user.login_failed", None, "user", user.id if user else None, email=email,
               note=None if user else "no account with this email")
        if _too_many(email):  # this wrong password started the 15-minute block
            _notify("user.blocked", f"Sign-in blocked: {email}",
                    f"{MAX_FAILS} wrong passwords" + ("" if user else " (no account with this email)")
                    + ". Blocked for 15 minutes.", level="warning", link="/admin/users",
                    key=f"blocked:{email}", dedupe_hours=0.25)
        raise HTTPException(status_code=401, detail="Email or password is wrong")
    _start_session(user, response)
    _notify("user.login", f"{user.name or user.email} signed in", ("Admin · " if user.is_admin else "") + user.email,
            link="/admin/users")
    _audit("user.login", user, "user", user.id)
    return _out(user)


@router.post("/logout")
def logout(response: Response, jp_session: str | None = Cookie(default=None)) -> dict:
    if jp_session:
        _db()["user_sessions"].delete_one({"token_hash": _token_hash(jp_session)})
    settings = get_settings()
    response.delete_cookie(COOKIE, path="/", secure=settings.session_cookie_secure,
                           samesite=settings.session_cookie_samesite)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: Doc = Depends(require_user)) -> UserOut:
    return _out(user)


# ---------------------------------------------------------------- forgot / reset password

class ForgotIn(BaseModel):
    email: str


class ResetIn(BaseModel):
    token: str
    password: str


def _reset_mail_allowed(email: str) -> bool:
    now = time.monotonic()
    with _fails_lock:
        recent = [t for t in _reset_mails.get(email, []) if now - t < RESET_MAIL_WINDOW]
        if len(recent) >= MAX_RESET_MAILS:
            _reset_mails[email] = recent
            return False
        _reset_mails[email] = recent + [now]
        return True


def _reset_email(user: Doc, link: str, minutes: int) -> tuple[str, str, str]:
    hello = f"Hi {user.name}," if user.name else "Hi,"
    safe_hello = htmllib.escape(hello)
    subject = "Reset your Ziventra password"
    text = (f"{hello}\n\nSomeone asked to reset the password of your Ziventra Job Intelligence account.\n"
            f"Open this link to choose a new password (it works once, for {minutes} minutes):\n\n{link}\n\n"
            "If it was not you, ignore this email: your password stays the same.\n")
    html = f"""<div style="font-family:Inter,Arial,sans-serif;max-width:480px;margin:0 auto;color:#101828">
<p style="font-size:18px;font-weight:600;margin:0 0 16px">Ziventra Job Intelligence</p>
<p>{safe_hello}</p>
<p>Someone asked to reset the password of your account. Click the button to choose a new password.
The link works once, for {minutes} minutes.</p>
<p style="margin:24px 0"><a href="{htmllib.escape(link)}" style="background:#1d4ed8;color:#fff;padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:600">Reset password</a></p>
<p style="color:#475467;font-size:13px">If it was not you, ignore this email: your password stays the same.</p>
</div>"""
    return subject, text, html


@router.post("/forgot-password")
def forgot_password(body: ForgotIn, background: BackgroundTasks) -> dict:
    email = _clean_email(body.email)
    answer = {"ok": True, "message": "If an account exists for this email, a reset link is on its way."}
    user = find_user(email=email)
    if user is None or not _reset_mail_allowed(email):
        return answer  # same answer: nobody learns which emails have accounts
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    resets = _db()["password_resets"]
    resets.delete_many({"expires_at": {"$lt": now}})  # tidy up
    resets.update_many({"user_id": user.id, "used_at": None}, {"$set": {"used_at": now}})  # only the newest link works
    _insert("password_resets", {"token_hash": _token_hash(token), "user_id": user.id, "created_at": now,
                                "expires_at": now + timedelta(minutes=settings.reset_link_minutes), "used_at": None})
    link = f"{settings.app_url.rstrip('/')}/reset-password?token={token}"
    subject, text, html = _reset_email(user, link, settings.reset_link_minutes)
    background.add_task(send_email, user.email, subject, text, html)  # after the answer: same timing for everyone
    return answer


@router.post("/reset-password")
def reset_password(body: ResetIn) -> dict:
    if len(body.password or "") < MIN_PASSWORD:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD} characters")
    now = datetime.now(timezone.utc)
    resets = _db()["password_resets"]
    # used_at is set in the same step, so one link can never be used twice (even two clicks at once)
    row = resets.find_one_and_update({"token_hash": _token_hash(body.token or ""), "used_at": None,
                                      "expires_at": {"$gte": now}}, {"$set": {"used_at": now}})
    user = find_user(_id=row["user_id"]) if row else None
    if user is None:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Ask for a new one")
    user.password_hash = hash_password(body.password)
    save(user)
    _db()["user_sessions"].delete_many({"user_id": user.id})  # sign out every browser
    with _fails_lock:
        _fails.pop(user.email, None)  # a fresh password starts with a clean wrong-password count
    _notify("user.password_reset", f"Password changed: {user.name or user.email}", user.email, link="/admin/users")
    _audit("user.password_reset", user, "user", user.id, note="with an emailed reset link")
    return {"ok": True, "message": "Password changed. Sign in with the new password."}
