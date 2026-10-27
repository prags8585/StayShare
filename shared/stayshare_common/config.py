"""Environment-driven settings (main.md Section 9.1). Every value has a local-dev default."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    service_name: str = "unknown-service"
    port: int = 8000

    mysql_url: str = "mysql+aiomysql://stayshare:stayshare@localhost:3306/stayshare"
    mongo_url: str = "mongodb://localhost:27017"
    mongo_db: str = "stayshare"
    redis_url: str = "redis://localhost:6379/0"
    kafka_bootstrap: str = "localhost:9094"

    jwt_secret: str = "dev-secret-change-me"
    jwt_ttl_hours: int = 8

    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    llm_timeout_s: int = 30

    debug_faults: bool = False
    booking_hold_minutes: int = 1440
    ai_round0_timeout_s: int = 60
    ai_round2_timeout_s: int = 45
    ai_explain_timeout_s: int = 30
    ai_reflection: str = "on"
    search_cache_ttl_s: int = 120
    property_cache_ttl_s: int = 600

    tracing_enabled: bool = True
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
