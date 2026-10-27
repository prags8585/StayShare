"""HTTP endpoints for analytics-service. Validate -> call service/dal -> respond.

TODO(owner A): implement the endpoints listed in main.md Section 8.4 for /events, /analytics.
"""

from fastapi import APIRouter

router = APIRouter(tags=["analytics-service"])
