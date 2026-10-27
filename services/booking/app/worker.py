"""booking-worker (owner C): consumes booking.requested, decides PENDING/REJECTED (main.md Phase 3).

TODO(owner C): replace the stub with run_consumer([Topics.BOOKING_REQUESTED], "booking-worker", handler,
idempotency=MySQLIdempotency(...)) following the transaction steps in main.md Phase 3.
Run: python -m app.worker
"""

from stayshare_common.stub import run_idle

if __name__ == "__main__":
    run_idle("booking-worker", owner="C")
