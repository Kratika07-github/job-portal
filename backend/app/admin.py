"""
Who is an admin (users.is_admin). Admins sign in with their own account; there is no separate admin password.

  python -m app.admin list                          # every user, admins marked
  python -m app.admin create-admin EMAIL [--name N] # new admin account; a strong password is made and shown once
  python -m app.admin create-admin EMAIL --ask      # ... or type the password yourself (not shown, not saved anywhere)
  python -m app.admin make-admin EMAIL              # an account that already exists becomes admin
  python -m app.admin remove-admin EMAIL
"""

from __future__ import annotations

import argparse
import getpass
import secrets
import sys

from sqlalchemy import select

from app.auth import EMAIL, MIN_PASSWORD, hash_password
from app.db import SessionLocal
from app.models import User

WORDS = "amber birch cedar delta ember fjord grove harbor iris juniper kestrel lumen maple nova orbit pine quartz raven sierra tundra umber vale willow yarrow zephyr".split()


def new_password() -> str:
    """Four random words and a number, e.g. 'cedar-orbit-maple-raven-4821' (about 64 bits)."""
    return "-".join(secrets.choice(WORDS) for _ in range(4)) + f"-{secrets.randbelow(9000) + 1000}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Make a signed-up user an admin, or list users.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list every user")
    create = sub.add_parser("create-admin", help="create a new admin account with a password")
    create.add_argument("email")
    create.add_argument("--name", default="Admin")
    create.add_argument("--ask", action="store_true", help="type the password instead of getting a made one")
    for name in ("make-admin", "remove-admin"):
        p = sub.add_parser(name)
        p.add_argument("email")
    args = parser.parse_args()

    with SessionLocal() as db:
        if args.cmd == "list":
            users = db.scalars(select(User).order_by(User.created_at)).all()
            for u in users:
                when = u.last_login_at.strftime("%d %b %Y %H:%M UTC") if u.last_login_at else "never"
                print(f"{'admin ' if u.is_admin else 'member'}  {u.email:<40} {u.name or '':<24} last sign-in: {when}")
            print(f"{len(users)} users, {sum(1 for u in users if u.is_admin)} admins")
            return 0
        email = args.email.strip().lower()
        user = db.scalars(select(User).where(User.email == email)).first()
        if args.cmd == "create-admin":
            if not EMAIL.match(email):
                print(f"{email} is not a valid email address.")
                return 1
            if user is not None:
                print(f"{email} already has an account. To make it admin: python -m app.admin make-admin {email}")
                return 1
            if args.ask:
                password = getpass.getpass("Password (not shown): ")
                if len(password) < MIN_PASSWORD or password != getpass.getpass("Same password again: "):
                    print(f"Passwords differ or are shorter than {MIN_PASSWORD} characters. Nothing created.")
                    return 1
            else:
                password = new_password()
            db.add(User(email=email, name=(args.name or "").strip()[:120] or None,
                        password_hash=hash_password(password), is_admin=True))
            db.commit()
            print(f"Admin account created: {email}")
            if not args.ask:
                print(f"Password: {password}")
                print("It is shown only this once and not saved anywhere: keep it in a password manager now.")
            print("Sign in on the portal with this email and password.")
            return 0
        if user is None:
            print(f"No user with email {email}. Sign up on the portal first, then run this again.")
            return 1
        if args.cmd == "remove-admin" and user.is_admin:
            admins = db.scalars(select(User).where(User.is_admin.is_(True))).all()
            if len(admins) <= 1:
                print(f"{email} is the only admin: make someone else admin first.")
                return 1
        user.is_admin = args.cmd == "make-admin"
        db.commit()
        print(f"{email} is {'now an admin' if user.is_admin else 'no longer an admin'}.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
