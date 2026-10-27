"""HTTP endpoints for review-service. Validate -> call service/dal -> respond.

TODO(owner D): implement the endpoints listed in main.md Section 8.4 for /reviews.
"""

from fastapi import APIRouter

router = APIRouter(tags=["review-service"])
