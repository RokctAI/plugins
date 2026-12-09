# Google Drive: what it needs to work

## Register

- **Pulsar side:** `pulsar/connector.py` exposes `connect(user_fields)`, `status(connection)` and `refresh(connection)` as plain functions. Nothing registers them as `api.connectors.google_drive.*` yet.
- **Core loader:** imported when `PULSAR_PLUGINS_ROOT` is set. Registers nothing.
- **Sticks side:** `sticks/index.ts` exports four tools. The engine must supply `ctx.connection.access_token`.
- **Manifest:** `plugins/google_drive/manifest.json`. Plans: `all`. Creates need approval.

## Environment

| Name | Where | Purpose |
| --- | --- | --- |
| `GOOGLE_OAUTH_CLIENT_ID` | occultation `production.env` | Google OAuth client id. |
| `GOOGLE_OAUTH_CLIENT_SECRET` | occultation `production.env` | Google OAuth client secret. Read by `refresh()`. |

**Owner:** not in `production.env` yet. `GOOGLE_API_KEY` and `GOOGLE_MAPS_API_KEY` are API keys and cannot be used for OAuth. Create a Google OAuth client in Google Cloud, then add both values to `production.env`.

## Sign-in

- Token endpoint: `https://oauth2.googleapis.com/token`.
- Scope: `https://www.googleapis.com/auth/drive` (full Drive). `drive.file` would not let search find existing files. This is a restricted scope and needs Google's verification before production use.
- Core passes `access_token` and `refresh_token`. `connect()` rejects a set missing either.
- Redirect URI: not defined in this repo.

## Still needed

- Owner: Google Cloud project with the Drive API enabled and the OAuth consent screen verified for the full Drive scope.
- The OAuth callback and the refresh rule (same as the other OAuth plugins).
- Upload uses a hand-built multipart body. It has not been checked against the live API.
- No live call has been made. Tests mock `fetch`.

## Tests

- Pulsar: `python -m unittest discover -s plugins/google_drive/pulsar/tests -t plugins/google_drive/pulsar`
- Sticks: `npm test` at the plugins repo root.
