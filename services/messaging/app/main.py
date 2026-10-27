"""messaging-service (owner D, Phase 4 in main.md).

Gateway paths: /threads, /messages. Storage: Mongo message_threads, messages.
"""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("messaging-service", [router])
