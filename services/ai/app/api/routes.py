"""HTTP endpoints for ai-service. Validate -> call service/dal -> respond.

TODO(owner E): implement the endpoints listed in main.md Section 8.4 for /ai.
"""

from fastapi import APIRouter

router = APIRouter(tags=["ai-service"])
