# -*- coding: utf-8 -*-
"""
Create, update and list block officer accounts.

    docker compose exec app python manage_officers.py list
    docker compose exec app python manage_officers.py add <username> "<Full Name>" <Block>[,<Block>]
    docker compose exec app python manage_officers.py disable <username>

`add` asks for the password (or reads OFFICER_PASSWORD) and updates the officer
if the username exists.
"""

import getpass
import os
import sys

from werkzeug.security import generate_password_hash

from app import get_db, now_ist, BLOCKS, ADMIN_USERNAME


def add(username, full_name, blocks):
    blocks = [b.strip() for b in blocks.split(",") if b.strip()]
    unknown = [b for b in blocks if b not in BLOCKS]
    if not blocks or unknown:
        sys.exit("blocks must be from: " + ", ".join(BLOCKS))
    if username == ADMIN_USERNAME:
        sys.exit("%s is the department administrator, set by ADMIN_PASSWORD" % username)
    password = os.environ.get("OFFICER_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < 10:
        sys.exit("password must be at least 10 characters")
    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT INTO officers (username, full_name, password_hash, blocks, created_at) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (username) DO UPDATE SET "
                "full_name = EXCLUDED.full_name, password_hash = EXCLUDED.password_hash, "
                "blocks = EXCLUDED.blocks, active = TRUE",
                (username, full_name, generate_password_hash(password, method="pbkdf2:sha256:600000"),
                 blocks, now_ist()))
    conn.commit()
    cur.close(); conn.close()
    print("officer %s (%s) can now sign in for: %s" % (username, full_name, ", ".join(blocks)))


def disable(username):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE officers SET active = FALSE WHERE username = %s", (username,))
    conn.commit()
    print("disabled" if cur.rowcount else "no such officer")
    cur.close(); conn.close()


def show():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT username, full_name, blocks, active FROM officers ORDER BY username")
    for username, name, blocks, active in cur.fetchall():
        print("%-20s %-30s %-40s %s" % (username, name, ", ".join(blocks),
                                        "" if active else "(disabled)"))
    cur.close(); conn.close()


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["add"] and len(args) == 4:
        add(*args[1:])
    elif args[:1] == ["disable"] and len(args) == 2:
        disable(args[1])
    elif args[:1] == ["list"]:
        show()
    else:
        sys.exit(__doc__)
