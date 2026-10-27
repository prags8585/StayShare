"""Lazy, process-wide database clients. Nothing connects until first use."""

from __future__ import annotations

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None
_mongo: AsyncIOMotorClient | None = None
_redis: Redis | None = None


def get_mysql_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().mysql_url, pool_size=10, max_overflow=20,
                                      pool_pre_ping=True, pool_recycle=1800)
    return _engine


def get_mysql_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_mysql_engine(), expire_on_commit=False)
    return _sessionmaker


def get_mongo_db() -> AsyncIOMotorDatabase:
    global _mongo
    if _mongo is None:
        s = get_settings()
        _mongo = AsyncIOMotorClient(s.mongo_url, serverSelectionTimeoutMS=3000, tz_aware=True)
    return _mongo[get_settings().mongo_db]


def get_redis() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(get_settings().redis_url, decode_responses=True,
                                socket_connect_timeout=1, socket_timeout=1)
    return _redis


async def close_all() -> None:
    global _engine, _sessionmaker, _mongo, _redis
    if _engine is not None:
        await _engine.dispose()
    if _mongo is not None:
        _mongo.close()
    if _redis is not None:
        await _redis.aclose()
    _engine = _sessionmaker = _mongo = _redis = None
