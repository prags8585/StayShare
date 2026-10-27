"""booking-service (owner C, Phase 3 in main.md).

Gateway paths: /bookings. Storage: MySQL reservations, reservation_status_history.
"""

from app.api.routes import router
from stayshare_common.app import create_service_app

app = create_service_app("booking-service", [router])
