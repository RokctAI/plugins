"""Pulsar side for WhatsApp (Meta Cloud API).

There is one shared hub number that we pay for, so tenants do not enter any
credentials. connect() only records which hub number the connection uses.
The platform keys are read from the environment (occultation production.env).
"""
import os


def connect(user_fields: dict) -> dict:
    """Return the connection record. Fails if the platform keys are not set."""
    phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
    if not phone_id or not os.environ.get("WHATSAPP_ACCESS_TOKEN"):
        raise ValueError("WhatsApp platform keys are not configured")
    return {"provider": "whatsapp", "phone_number_id": phone_id}


def status(connection: dict) -> dict:
    return {"connected": bool(connection and connection.get("phone_number_id"))}
