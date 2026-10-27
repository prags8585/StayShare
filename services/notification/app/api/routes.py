"""HTTP endpoints for notification-service. Validate -> call service/dal -> respond.

TODO(owner D): implement the endpoints listed in main.md Section 8.4 for /ws.
"""

from fastapi import APIRouter

router = APIRouter(tags=["notification-service"])
