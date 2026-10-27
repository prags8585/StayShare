"""HTTP endpoints for messaging-service. Validate -> call service/dal -> respond.

TODO(owner D): implement the endpoints listed in main.md Section 8.4 for /threads, /messages.
"""

from fastapi import APIRouter

router = APIRouter(tags=["messaging-service"])
