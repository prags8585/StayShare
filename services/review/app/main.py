"""review-service (owner D, Phase 4 in main.md). Gateway paths: /reviews. Storage: Mongo reviews."""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("review-service", [router])
