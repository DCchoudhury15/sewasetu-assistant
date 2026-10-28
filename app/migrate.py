# -*- coding: utf-8 -*-
"""
Apply database changes in app/migrations/ that have not been applied yet.

schema.sql only runs when the database is first created, so later changes to a
live database go here, one numbered .sql file each. Each file runs once, in its
own transaction. Run before the web server starts (see Dockerfile).
"""

import os
import sys
import time

import psycopg2

from app import get_db, now_ist

MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")


def wait_for_db(timeout=600):
    # On first boot Postgres loads the 100k-row seed before it accepts connections.
    deadline = time.time() + timeout
    while True:
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT to_regclass('public.applications')")
            ready = cur.fetchone()[0] is not None
            cur.close()
            if ready:
                return conn
            conn.close()
        except psycopg2.OperationalError:
            pass
        if time.time() > deadline:
            sys.exit("database not ready after %ds" % timeout)
        time.sleep(3)


def main():
    conn = wait_for_db()
    cur = conn.cursor()
    cur.execute("SELECT pg_advisory_lock(726354)")   # one migrator at a time
    cur.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                "(name VARCHAR(100) PRIMARY KEY, applied_at TIMESTAMP)")
    conn.commit()
    cur.execute("SELECT name FROM schema_migrations")
    done = {r[0] for r in cur.fetchall()}
    for name in sorted(os.listdir(MIGRATIONS_DIR)):
        if not name.endswith(".sql") or name in done:
            continue
        with open(os.path.join(MIGRATIONS_DIR, name), encoding="utf-8") as fh:
            sql = fh.read()
        cur.execute(sql)
        cur.execute("INSERT INTO schema_migrations (name, applied_at) VALUES (%s, %s)",
                    (name, now_ist()))
        conn.commit()
        print("applied migration %s" % name)
    cur.execute("SELECT pg_advisory_unlock(726354)")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()
