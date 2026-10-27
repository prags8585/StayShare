import uuid


def new_id() -> str:
    """A new UUID4 string. Every StayShare id uses this format (CHAR(36))."""
    return str(uuid.uuid4())
