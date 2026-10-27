"""ai-service (owner E, Phase 5 in main.md). Gateway paths: /ai. Storage: Mongo ai_* collections, debate_messages."""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("ai-service", [router])
