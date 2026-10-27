"""user-service (owner B, Phase 2 in main.md). Gateway paths: /auth, /guests, /hosts. Storage: MySQL guests, hosts."""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("user-service", [router])
