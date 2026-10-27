"""HTTP endpoints for booking-service. Validate -> call service/dal -> respond.

TODO(owner C): implement the endpoints listed in main.md Section 8.4 for /bookings.
"""

from fastapi import APIRouter

router = APIRouter(tags=["booking-service"])
