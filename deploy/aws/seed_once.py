"""Guard the existing destructive seed loader: run only against an empty demo database."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path

spec = importlib.util.spec_from_file_location("seed", Path("/repo/db/seed/load_seed.py"))
seed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed)
seed.DEV_PASSWORD = os.environ["DEMO_PASSWORD"]
conn = seed.mysql_conn()
try:
    with conn.cursor() as cur:
        counts = []
        for table in ("hosts", "guests", "properties", "reservations"):
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            counts.append(cur.fetchone()[0])
    # Release metadata locks from the guard's read transaction before the loader
    # opens its own connection and initializes tables with TRUNCATE.
    conn.rollback()
    if all(counts):
        print("Database already contains demo data; seeding skipped.")
    elif any(counts):
        raise RuntimeError("Partially populated database: refusing destructive reseed. Inspect or restore backup.")
    else:
        # The development loader prints its password; suppress it in the production workflow.
        with contextlib.redirect_stdout(io.StringIO()):
            seed.main()
        print("Seed loaded successfully. Demo password remains in the private production environment.")
finally:
    conn.close()
