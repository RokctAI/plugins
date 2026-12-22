"""Pulsar side for Gmail (Google OAuth2).

This is the Google account connection. It is separate from the Email plugin, which uses IMAP/SMTP for any
mailbox. Core runs the OAuth2 sign-in with the Gmail scopes (gmail.modify, gmail.send) and passes the token set
in `user_fields`. The same Google OAuth client as Drive and Calendar is used (GOOGLE_OAUTH_CLIENT_ID/SECRET).

connect() validates the token set and returns the record to store on the shared connection. refresh() exchanges
the refresh token for a new access token. API calls are made by the Sticks side.
"""
import json
import os
import time
import urllib.parse
import urllib.request

REQUIRED = ("access_token", "refresh_token")
TOKEN_URL = "https://oauth2.googleapis.com/token"
# Core runs the sign-in from this (pulsar/plugin_connections.py: oauth_start, oauth_callback).
OAUTH = {
    "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
    "token_url": TOKEN_URL,
    "scopes": ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.send"],
    "client_env": "GOOGLE_OAUTH",
    "params": {'access_type': 'offline', 'prompt': 'consent', 'include_granted_scopes': 'true'},
    "pkce": True,
    "revoke": {"url": "https://oauth2.googleapis.com/revoke"},
}


def connect(user_fields: dict) -> dict:
    missing = [k for k in REQUIRED if not user_fields.get(k)]
    if missing:
        raise ValueError("missing token fields: " + ", ".join(missing))
    return {
        "provider": "gmail",
        "access_token": user_fields["access_token"],
        "refresh_token": user_fields["refresh_token"],
        "expires_at": user_fields.get("expires_at"),
    }


def accounts(connection: dict, get) -> list:
    """Whose Google account this is. Google ends all of an account's access to our client at once, so core asks for
    that only when nobody else has the same account connected. `get(url, token)` is core's."""
    me = get("https://gmail.googleapis.com/gmail/v1/users/me/profile", connection["access_token"])
    return [me["emailAddress"]]


def refresh(connection: dict, post=None) -> dict:
    """Return a connection record with a fresh access token. `post` is injectable for tests."""
    post = post or _post_form
    body = {
        "client_id": os.environ.get("GOOGLE_OAUTH_CLIENT_ID", ""),
        "client_secret": os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", ""),
        "grant_type": "refresh_token",
        "refresh_token": connection["refresh_token"],
    }
    if not body["client_id"] or not body["client_secret"]:
        raise ValueError("Google platform keys are not configured")
    data = post(TOKEN_URL, body)
    return {
        **connection,
        "access_token": data["access_token"],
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
