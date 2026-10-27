"""Data access layer for user-service: ALL database reads/writes go through here (PDF 3.1)."""

from sqlalchemy import text

from stayshare_common.db import get_mysql_sessionmaker


async def get_credentials(role: str, email: str) -> tuple[str, str] | None:
    """(id, password_hash) for an active guest/host, or None."""
    if role == "guest":
        q = text("SELECT guest_id, password_hash FROM guests WHERE email=:e AND deleted_at IS NULL")
    else:
        q = text("SELECT host_id, password_hash FROM hosts WHERE email=:e")
    async with get_mysql_sessionmaker()() as s:
        row = (await s.execute(q, {"e": email.strip().lower()})).first()
    return (row[0], row[1]) if row else None
