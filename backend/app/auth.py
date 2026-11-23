"""
Sign-in for the portal: email + password, anyone can sign up. Admins (users.is_admin, set with
python -m app.admin) also get the /v1/admin routes; everyone else gets the same access as before.

  POST /v1/auth/signup  {email, password, name?}  -> creates the account and signs in
  POST /v1/auth/login   {email, password}         -> signs in
  POST /v1/auth/logout                            -> signs out this browser
  GET  /v1/auth/me                                -> the signed-in user (with is_admin), or 401

A signed-in browser holds a random token in an httpOnly cookie; the database keeps only its SHA-256, so a copy
of the database cannot be used to sign in. Passwords are stored as scrypt hashes (Python standard library).
Every other /v1 route needs a signed-in user (require_user); /v1/admin needs an admin (require_admin). Too many wrong passwords for one email in a short
time are refused for a while.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User, UserSession

COOKIE = "jp_session"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8
MAX_FAILS = 8          # wrong passwords per email ...
FAIL_WINDOW = 15 * 60  # ... within this many seconds -> wait
SEEN_EVERY = timedelta(minutes=5)  # users.last_seen_at is written at most this often per user
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()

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
