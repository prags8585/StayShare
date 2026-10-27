"""Print a JWT for a seed account (`make token ROLE=guest N=1`) for curl / Postman testing."""

import argparse
import os
from urllib.parse import urlparse

import pymysql

from stayshare_common.auth import create_token


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", choices=["guest", "host"], default="guest")
    ap.add_argument("-n", type=int, default=1)
    a = ap.parse_args()
    u = urlparse(os.environ["MYSQL_URL"])
    conn = pymysql.connect(host=u.hostname, port=u.port or 3306, user=u.username, password=u.password,
                           database=u.path.lstrip("/"))
    table, col = ("guests", "guest_id") if a.role == "guest" else ("hosts", "host_id")
    with conn.cursor() as cur:
        cur.execute(f"SELECT {col} FROM {table} WHERE email=%s", (f"{a.role}{a.n}@stayshare.dev",))
        row = cur.fetchone()
    if not row:
        raise SystemExit(f"{a.role}{a.n}@stayshare.dev not found - did you run `make seed`?")
    print(create_token(f"{a.role}:{row[0]}", a.role))


if __name__ == "__main__":
    main()
