"""Pulsar side for Xero (Xero OAuth2).

Core runs the Xero sign-in and passes the token set in `user_fields`, including `tenant_id` (the organisation
chosen from GET https://api.xero.com/connections). API calls are made by the Sticks side.

connect() validates the token set and returns the record to store on the shared connection. refresh() exchanges
the refresh token for a new access token. Xero's token endpoint takes HTTP Basic auth with the app's client id and
secret, as Intuit does.
"""
import base64
import json
import os
import time
import urllib.parse
import urllib.request

REQUIRED = ("access_token", "refresh_token", "tenant_id")
TOKEN_URL = "https://identity.xero.com/connect/token"
# Core runs the sign-in from this (pulsar/plugin_connections.py: oauth_start, oauth_callback).
OAUTH = {
    "authorize_url": "https://login.xero.com/identity/connect/authorize",
    "token_url": TOKEN_URL,
    "scopes": ["openid", "profile", "email", "offline_access", "accounting.transactions", "accounting.contacts", "accounting.settings.read"],
    "client_env": "XERO",
    "token_auth": "basic",
    "pkce": True,
    "revoke": {"url": "https://identity.xero.com/connect/revocation"},
}
CONNECTIONS_URL = "https://api.xero.com/connections"


def oauth_complete(fields: dict, query: dict, get=None) -> dict:
    """Xero's tokens can reach several organisations; the one just authorised is the newest connection."""
    rows = (get or _get_json)(CONNECTIONS_URL, fields["access_token"])
    orgs = [r for r in rows or [] if isinstance(r, dict) and r.get("tenantType", "ORGANISATION") == "ORGANISATION"]
    if not orgs:
        raise ValueError("No Xero organisation was shared. Please pick one when you sign in.")
    newest = max(orgs, key=lambda r: r.get("createdDateUtc") or "")
    return {**fields, "tenant_id": newest["tenantId"]}


def _get_json(url: str, token: str):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())


def connect(user_fields: dict) -> dict:
    missing = [k for k in REQUIRED if not user_fields.get(k)]
    if missing:
        raise ValueError("missing fields: " + ", ".join(missing))
    return {
        "provider": "xero",
        "access_token": user_fields["access_token"],
        "refresh_token": user_fields["refresh_token"],
        "tenant_id": user_fields["tenant_id"],
        "expires_at": user_fields.get("expires_at"),
    }


def accounts(connection: dict, get) -> list:
    """The Xero login (named in the id_token that comes with a new sign-in) and the organisation. Ending an access
    ends every organisation that login shared with us, so core does it only when nobody else has either connected."""
    claims = connection["id_token"].split(".")[1]
    login = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["xero_userid"]
    return ["login:" + login, "organisation:" + connection["tenant_id"]]


def refresh(connection: dict, post=None) -> dict:
    """Return a connection record with a fresh access token. `post` is injectable for tests."""
    post = post or _post_form
    client_id = os.environ.get("XERO_CLIENT_ID", "")
    client_secret = os.environ.get("XERO_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise ValueError("Xero platform keys are not configured")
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
        "expires_at": int(time.time()) + int(data.get("expires_in", 1800)),
    }


def status(connection: dict) -> dict:
    return {"connected": bool(connection and connection.get("tenant_id"))}


def _post_form(url: str, fields: dict, headers: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        headers={**headers, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())
