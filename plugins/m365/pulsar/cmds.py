"""Pulsar side for Microsoft 365 (Microsoft Graph).

Core runs the OAuth2 sign-in and passes the resulting token set in
`user_fields`. connect() validates it and returns the record to store on the
shared connection. refresh() exchanges the refresh token for a new access
token when core finds it expired. API calls are made by the Sticks side.
"""
import json
import os
import time
import urllib.parse
import urllib.request

REQUIRED = ("access_token", "refresh_token")
TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
SCOPES = "offline_access Mail.ReadWrite Mail.Send Calendars.ReadWrite"
# Core runs the sign-in from this (pulsar/plugin_connections.py: oauth_start, oauth_callback).
OAUTH = {
    "authorize_url": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
    "token_url": TOKEN_URL,
    "scopes": SCOPES.split(),
    "client_env": "MS_GRAPH",
    "params": {"prompt": "select_account"},
    "pkce": True,
}


def connect(user_fields: dict) -> dict:
    """Return the connection record to store, or raise ValueError."""
    missing = [k for k in REQUIRED if not user_fields.get(k)]
    if missing:
        raise ValueError("missing token fields: " + ", ".join(missing))
    return {
        "provider": "m365",
        "access_token": user_fields["access_token"],
        "refresh_token": user_fields["refresh_token"],
        "expires_at": user_fields.get("expires_at"),
    }


def refresh(connection: dict, post=None) -> dict:
    """Return a connection record with a fresh access token.

    `post` is injectable for tests; defaults to a real HTTPS POST.
    """
    post = post or _post_form
    body = {
        "client_id": os.environ.get("MS_GRAPH_CLIENT_ID", ""),
        "client_secret": os.environ.get("MS_GRAPH_CLIENT_SECRET", ""),
        "grant_type": "refresh_token",
        "refresh_token": connection["refresh_token"],
        "scope": SCOPES,
    }
    if not body["client_id"] or not body["client_secret"]:
        raise ValueError("Microsoft 365 platform keys are not configured")
    data = post(TOKEN_URL, body)
    return {
        **connection,
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", connection["refresh_token"]),
        "expires_at": int(time.time()) + int(data.get("expires_in", 3600)),
    }


def status(connection: dict) -> dict:
    return {"connected": bool(connection and connection.get("refresh_token"))}


def _post_form(url: str, fields: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())
