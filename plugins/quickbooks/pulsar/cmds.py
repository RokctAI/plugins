"""Pulsar side for QuickBooks Online (Intuit OAuth2).

Core runs the OAuth2 sign-in. The token set includes the company `realmId`,
which every QuickBooks API path needs. connect() validates and returns the
record to store on the shared connection. refresh() exchanges the refresh
token for a new access token when core finds it expired.
"""
import base64
import json
import os
import time
import urllib.parse
import urllib.request

REQUIRED = ("access_token", "refresh_token", "realm_id")
TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
# Core runs the sign-in from this (pulsar/plugin_connections.py: oauth_start, oauth_callback).
OAUTH = {
    "authorize_url": "https://appcenter.intuit.com/connect/oauth2",
    "token_url": TOKEN_URL,
    "scopes": ["com.intuit.quickbooks.accounting"],
    "client_env": "QBO",
    "token_auth": "basic",
    "revoke": {"url": "https://developer.api.intuit.com/v2/oauth2/tokens/revoke", "json": True},
}


def oauth_complete(fields: dict, query: dict) -> dict:
    """Intuit names the company on the return address (realmId); every API path needs it."""
    return {**fields, "realm_id": query.get("realmId") or fields.get("realm_id")}


def connect(user_fields: dict) -> dict:
    missing = [k for k in REQUIRED if not user_fields.get(k)]
    if missing:
        raise ValueError("missing fields: " + ", ".join(missing))
    return {
        "provider": "quickbooks",
        "access_token": user_fields["access_token"],
        "refresh_token": user_fields["refresh_token"],
        "realm_id": user_fields["realm_id"],
        "expires_at": user_fields.get("expires_at"),
    }


def accounts(connection: dict, get) -> list:
    """The QuickBooks company. Two people can connect the same one, and ending one's access could end the other's, so
    core ends it at Intuit only when nobody else has it connected."""
    return [connection["realm_id"]]


def refresh(connection: dict, post=None) -> dict:
    """Return a connection record with a fresh access token.

    Intuit requires HTTP Basic auth with the app's client id and secret.
    `post` is injectable for tests; defaults to a real HTTPS POST.
    """
    post = post or _post_form
    client_id = os.environ.get("QBO_CLIENT_ID", "")
    client_secret = os.environ.get("QBO_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise ValueError("QuickBooks platform keys are not configured")
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    data = post(
        TOKEN_URL,
        {"grant_type": "refresh_token", "refresh_token": connection["refresh_token"]},
        {"Authorization": f"Basic {basic}"},
    )
    return {
        **connection,
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", connection["refresh_token"]),
        "expires_at": int(time.time()) + int(data.get("expires_in", 3600)),
    }


def status(connection: dict) -> dict:
    return {"connected": bool(connection and connection.get("realm_id"))}


def _post_form(url: str, fields: dict, headers: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        headers={**headers, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())
