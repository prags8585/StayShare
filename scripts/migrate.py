"""Apply db/mysql/migrations/*.sql in filename order, once each (`make migrate`)."""

import os
from pathlib import Path
from urllib.parse import urlparse

import pymysql
from pymysql.constants import CLIENT

MIGRATIONS = Path(__file__).resolve().parents[1] / "db" / "mysql" / "migrations"


def main() -> None:
    u = urlparse(os.environ["MYSQL_URL"])
    conn = pymysql.connect(host=u.hostname, port=u.port or 3306, user=u.username, password=u.password,
                           database=u.path.lstrip("/"), client_flag=CLIENT.MULTI_STATEMENTS, autocommit=True)
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM schema_migrations")
        done = {r[0] for r in cur.fetchall()}
        files = sorted(p for p in MIGRATIONS.glob("*.sql"))
        for f in files:
            if f.name in done:
                continue
            print(f"applying {f.name}")
            cur.execute(f.read_text())
            while cur.nextset():
                pass
            cur.execute("INSERT INTO schema_migrations (filename) VALUES (%s)", (f.name,))
    print(f"migrations up to date ({len(files)} files)")


if __name__ == "__main__":
    main()
