"""notification-service (owner D, Phase 4 in main.md). Gateway paths: /ws. Storage: none (Kafka -> WebSocket)."""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("notification-service", [router])
