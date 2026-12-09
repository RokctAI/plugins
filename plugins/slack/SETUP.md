# Slack: what it needs to work

## Register

- **Pulsar side:** `pulsar/connector.py` exposes `connect(user_fields)` and `status(connection)` as plain functions. Nothing registers them as `api.connectors.slack.*` yet.
- **Core loader:** imported when `PULSAR_PLUGINS_ROOT` is set. Registers nothing.
- **Sticks side:** `sticks/index.ts` exports five tools. The engine must supply `ctx.connection.bot_token`.
- **Manifest:** `plugins/slack/manifest.json`. Plans: `team`, `ultra`. Posts need approval.

## Environment

| Name | Where | Purpose |
| --- | --- | --- |
| `SLACK_CLIENT_ID` | occultation `production.env` | Slack app client id. |
| `SLACK_CLIENT_SECRET` | occultation `production.env` | Slack app client secret. Used by the install flow. |

**Owner:** not in `production.env` yet. No existing key covers Slack. Create the Slack app, then add both values to `production.env`.

## Install

- Core runs the Slack OAuth install and passes `bot_token` (must start with `xoxb-`) and `team_id`. `connect()` rejects anything else.
- Bot tokens do not expire here, so there is no `refresh()`.
- Required bot scopes, from the methods the tools call: `channels:read` (conversations.list), `channels:history` (conversations.history), `chat:write` (chat.postMessage), `users:read` (users.list).
- Redirect URI: not defined in this repo.

## Still needed

- Owner: Slack app with the scopes above, installed to each workspace.
- The install callback that stores `bot_token` and `team_id`.
- Private channels are not listed (`types=public_channel` only). The bot must be invited to a channel before it can read or post in it.
- No live call has been made. Tests mock `fetch`.

## Tests

- Pulsar: `python -m unittest discover -s plugins/slack/pulsar/tests -t plugins/slack/pulsar`
- Sticks: `npm test` at the plugins repo root.
