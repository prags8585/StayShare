"""HTTP endpoints for property-service. Validate -> call service/dal -> respond.

TODO(owner B): implement the endpoints listed in main.md Section 8.4 for /properties.
"""

from fastapi import APIRouter

router = APIRouter(tags=["property-service"])
