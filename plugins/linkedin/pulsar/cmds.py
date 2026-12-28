"""Pulsar side for LinkedIn (OAuth2, one person's own profile).

Core runs the sign-in on LinkedIn's own page (pulsar/plugin_connections.py: oauth_start, oauth_callback). It works only
on a server that has LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET; without them core's status says sign_in_ready
False and the app shows no LinkedIn at all.

Three permissions and no more: openid and profile (whose profile this is) and w_member_social (post as that person).
Kept are the key, when it ends and the person's LinkedIn number. Their name is read when it is needed, never kept.

LinkedIn gives apps like ours no refresh token: the key ends after 60 days and the person connects again, so status
says "not connected" from then on. LinkedIn documents no way for an app to end a key early, so Disconnect deletes ours.
API calls are made by the Sticks side.
"""
import json
import re
import time
import urllib.request

REQUIRED = ("access_token", "person_id")
POSTING = "w_member_social"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
OAUTH = {
    "authorize_url": "https://www.linkedin.com/oauth/v2/authorization",
    "token_url": "https://www.linkedin.com/oauth/v2/accessToken",
    "scopes": ["openid", "profile", POSTING],
    "client_env": "LINKEDIN",
}


def oauth_complete(fields: dict, query: dict, get=None) -> dict:
    """Whose profile it is: LinkedIn's own number for the person who just signed in."""
    me = (get or _get_json)(USERINFO_URL, fields["access_token"])
    person = me.get("sub") if isinstance(me, dict) else None
    if not person:
        raise ValueError("LinkedIn did not say whose profile this is. Please connect again.")
    return {**fields, "person_id": person}


def connect(user_fields: dict) -> dict:
    missing = [k for k in REQUIRED if not user_fields.get(k)]
    if missing:
        raise ValueError("missing token fields: " + ", ".join(missing))
    given = [s for s in re.split(r"[\s,]+", str(user_fields.get("scope") or "")) if s]
    if given and POSTING not in given:
        raise ValueError("LinkedIn did not allow posting. Please connect again and allow it.")
    return {
        "provider": "linkedin",
        "access_token": user_fields["access_token"],
        "person_id": str(user_fields["person_id"]),
        "expires_at": user_fields.get("expires_at"),
    }


def status(connection: dict) -> dict:
    ends = (connection or {}).get("expires_at")
    if not connection or not connection.get("access_token") or (ends and int(ends) <= time.time()):
        return {"connected": False}
    return {"connected": True, "expires_at": ends}


def _get_json(url: str, token: str):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())
