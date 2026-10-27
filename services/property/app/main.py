"""property-service (owner B, Phase 2 in main.md).

Gateway paths: /properties. Storage: MySQL properties*, Mongo property_search, Redis.
"""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("property-service", [router])
