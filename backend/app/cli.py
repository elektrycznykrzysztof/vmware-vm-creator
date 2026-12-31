"""Administrative commands: python -m app.cli create-admin [login]"""
import argparse
import getpass
import sys

from sqlalchemy import select

from .db import session_scope
from .models import User
from .security import hash_password


def create_admin(username: str) -> int:
    password = getpass.getpass("Hasło (min. 12 znaków): ")
    if len(password) < 12 or password != getpass.getpass("Powtórz hasło: "):
        print("Hasło za krótkie lub niezgodne.", file=sys.stderr)
        return 1
    with session_scope() as db:
        user = db.scalar(select(User).where(User.username == username))
        if user:
            user.password_hash, user.role, user.active = hash_password(password), "admin", True
        else:
            db.add(User(username=username, password_hash=hash_password(password), role="admin"))
    print(f"Administrator „{username}” gotowy.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-admin").add_argument("username", nargs="?", default="admin")
    args = parser.parse_args()
    return create_admin(args.username)


if __name__ == "__main__":
    sys.exit(main())
