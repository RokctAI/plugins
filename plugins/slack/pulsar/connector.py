"""Pulsar side for Slack (OAuth2 bot install).

Core runs the Slack OAuth2 install and passes the bot token in `user_fields`.
connect() validates it and returns the record to store on the shared
connection. API calls are made by the Sticks side.
"""

REQUIRED = ("bot_token", "team_id")


def connect(user_fields: dict) -> dict:
    missing = [k for k in REQUIRED if not user_fields.get(k)]
    if missing:
        raise ValueError("missing fields: " + ", ".join(missing))
    if not str(user_fields["bot_token"]).startswith("xoxb-"):
        raise ValueError("bot_token must be a bot token (xoxb-)")
    return {
        "provider": "slack",
        "bot_token": user_fields["bot_token"],
        "team_id": user_fields["team_id"],
    }


def status(connection: dict) -> dict:
    return {"connected": bool(connection and connection.get("bot_token"))}
