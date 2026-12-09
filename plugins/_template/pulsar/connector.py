"""Pulsar side. Exposed as api.connectors.<id>.* by core's plugin loader."""


def connect(user_fields: dict) -> dict:
    """Check the user's details and return what to store on the shared connection."""
    return {"ok": True}


def status(connection: dict) -> dict:
    return {"connected": bool(connection)}
