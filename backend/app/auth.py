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

A signed-in browser holds a random token in an httpOnly cookie; the database keeps only its SHA-256, so a copy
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
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.mailer import send_email
from app.models import PasswordReset, User, UserSession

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


# ---------------------------------------------------------------- sessions

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(db: Session, user: User, response: Response) -> None:
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.add(UserSession(token_hash=_token_hash(token), user_id=user.id, created_at=now,
                       expires_at=now + timedelta(days=settings.session_days)))
    user.last_login_at = now
    user.last_seen_at = now
    db.execute(delete(UserSession).where(UserSession.expires_at < now))  # tidy up old sessions
    db.commit()
    response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                        secure=settings.session_cookie_secure, samesite=settings.session_cookie_samesite, path="/")


def current_user(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = db.scalars(select(UserSession).where(UserSession.token_hash == _token_hash(token))).first()
    now = datetime.now(timezone.utc)
    if row is None or row.expires_at < now:
        return None
    user = db.get(User, row.user_id)
    if user is not None and (user.last_seen_at is None or now - user.last_seen_at > SEEN_EVERY):
        user.last_seen_at = now  # "last active" on the admin Users page
        db.commit()
    return user


def require_user(jp_session: str | None = Cookie(default=None), db: Session = Depends(get_db)) -> User:
    """Dependency for every protected route: 401 when not signed in."""
    user = current_user(db, jp_session)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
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


def _out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, is_admin=bool(user.is_admin))


def _clean_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL.match(email) or len(email) > 254:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    return email


@router.post("/signup", response_model=UserOut)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)) -> UserOut:
    email = _clean_email(body.email)
    if len(body.password or "") < MIN_PASSWORD:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD} characters")
    if db.scalars(select(User).where(User.email == email)).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists. Sign in instead")
    name = (body.name or "").strip()[:120] or None
    user = User(email=email, name=name, password_hash=hash_password(body.password), is_admin=False)
    db.add(user)
    db.flush()
    _start_session(db, user, response)
    return _out(user)


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)) -> UserOut:
    email = _clean_email(body.email)
    if _too_many(email):
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Try again in 15 minutes")
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None or not check_password(body.password or "", user.password_hash):
        _failed(email)
        raise HTTPException(status_code=401, detail="Email or password is wrong")
    _start_session(db, user, response)
    return _out(user)


@router.post("/logout")
def logout(response: Response, jp_session: str | None = Cookie(default=None), db: Session = Depends(get_db)) -> dict:
    if jp_session:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(jp_session)))
        db.commit()
    settings = get_settings()
    response.delete_cookie(COOKIE, path="/", secure=settings.session_cookie_secure,
                           samesite=settings.session_cookie_samesite)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(require_user)) -> UserOut:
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


def _reset_email(user: User, link: str, minutes: int) -> tuple[str, str, str]:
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
def forgot_password(body: ForgotIn, background: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    email = _clean_email(body.email)
    answer = {"ok": True, "message": "If an account exists for this email, a reset link is on its way."}
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None or not _reset_mail_allowed(email):
        return answer  # same answer: nobody learns which emails have accounts
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.execute(delete(PasswordReset).where(PasswordReset.expires_at < now))  # tidy up
    db.execute(update(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
               .values(used_at=now))  # only the newest link works
    db.add(PasswordReset(token_hash=_token_hash(token), user_id=user.id, created_at=now,
                         expires_at=now + timedelta(minutes=settings.reset_link_minutes)))
    db.commit()
    link = f"{settings.app_url.rstrip('/')}/reset-password?token={token}"
    subject, text, html = _reset_email(user, link, settings.reset_link_minutes)
    background.add_task(send_email, user.email, subject, text, html)  # after the answer: same timing for everyone
    return answer


@router.post("/reset-password")
def reset_password(body: ResetIn, db: Session = Depends(get_db)) -> dict:
    if len(body.password or "") < MIN_PASSWORD:
        raise HTTPException(status_code=400, detail=f"Password must be at least {MIN_PASSWORD} characters")
    now = datetime.now(timezone.utc)
    row = db.scalars(select(PasswordReset).where(PasswordReset.token_hash == _token_hash(body.token or ""))).first()
    if row is None or row.used_at is not None or row.expires_at < now:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Ask for a new one")
    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Ask for a new one")
    user.password_hash = hash_password(body.password)
    row.used_at = now
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))  # sign out every browser
    db.commit()
    with _fails_lock:
        _fails.pop(user.email, None)  # a fresh password starts with a clean wrong-password count
    return {"ok": True, "message": "Password changed. Sign in with the new password."}
