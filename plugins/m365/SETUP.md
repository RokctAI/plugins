# Microsoft 365: what it needs to work

## Register

- **Pulsar side:** `pulsar/connector.py` exposes `connect(user_fields)`, `status(connection)` and `refresh(connection)`. These are plain functions. Nothing registers them as `api.connectors.m365.*` commands yet, and core has no OAuth flow that calls them. Registration and the sign-in flow are open items.
- **Core loader:** core's `plugin_loader.py` (draft PR #1874) imports this module when `PULSAR_PLUGINS_ROOT` is set. It registers nothing, so no commands appear.
- **Sticks side:** `sticks/index.ts` exports four tools. The Sticks engine must import `tools` at build time and supply `ctx.connection.access_token`. The engine interface is not in this repo.
- **Manifest:** `plugins/m365/manifest.json`. Plans: `all`. Writes need approval.

## Environment

| Name | Where | Purpose |
| --- | --- | --- |
| `MS_GRAPH_CLIENT_ID` | occultation `production.env` | Azure app client id. Read by `refresh()`. |
| `MS_GRAPH_CLIENT_SECRET` | occultation `production.env` | Azure app client secret. Read by `refresh()`. |

**Owner:** not in `production.env` yet. No existing key covers Microsoft Graph. Register an Azure app (multi-tenant), then add both values to `production.env`.

## Sign-in

- Authority: `https://login.microsoftonline.com/common/oauth2/v2.0/token` (multi-tenant, `common`).
- Scopes requested by `refresh()`: `offline_access Mail.ReadWrite Mail.Send Calendars.ReadWrite`. The sign-in flow must request the same set.
- Core passes `access_token`, `refresh_token` and `expires_at` in `user_fields`. `connect()` rejects a set without both tokens.
- Redirect URI: not defined in this repo. Confirm with the Azure app registration.

## Still needed

- Owner: Azure app with the scopes above, and admin consent for tenants that need it.
- The OAuth callback that produces the token set, and a rule that calls `refresh()` when `expires_at` has passed.
- Graph's `sendMail` and `events` calls are covered by unit tests with mocked `fetch`. No live call has been made.

## Tests

- Pulsar: `python -m unittest discover -s plugins/m365/pulsar/tests -t plugins/m365/pulsar`
- Sticks: `npm test` at the plugins repo root.
