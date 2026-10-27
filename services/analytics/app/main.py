"""analytics-service (owner A, Phase 6 in main.md).

Gateway paths: /events, /analytics. Storage: Mongo event_log (reads everything).
"""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("analytics-service", [router])
