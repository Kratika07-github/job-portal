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

from app.auth import EMAIL, MIN_PASSWORD, create_user, find_user, hash_password
from app.mongo.docs import save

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

    from app.mongo.client import main_db

    users_col = main_db()["users"]
    if args.cmd == "list":
        users = list(users_col.find().sort("created_at", 1))
        for u in users:
            when = u["last_login_at"].strftime("%d %b %Y %H:%M UTC") if u.get("last_login_at") else "never"
            print(f"{'admin ' if u.get('is_admin') else 'member'}  {u['email']:<40} {u.get('name') or '':<24} last sign-in: {when}")
        print(f"{len(users)} users, {sum(1 for u in users if u.get('is_admin'))} admins")
        return 0
    email = args.email.strip().lower()
    user = find_user(email=email)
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
        create_user(email, (args.name or "").strip()[:120] or None, hash_password(password), is_admin=True)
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
        if users_col.count_documents({"is_admin": True}) <= 1:
            print(f"{email} is the only admin: make someone else admin first.")
            return 1
    user.is_admin = args.cmd == "make-admin"
    save(user)
    print(f"{email} is {'now an admin' if user.is_admin else 'no longer an admin'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
