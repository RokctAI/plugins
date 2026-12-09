# QuickBooks Online: what it needs to work

## Register

- **Pulsar side:** `pulsar/connector.py` exposes `connect(user_fields)`, `status(connection)` and `refresh(connection)` as plain functions. Nothing registers them as `api.connectors.quickbooks.*` yet.
- **Core loader:** imported when `PULSAR_PLUGINS_ROOT` is set. Registers nothing.
- **Sticks side:** `sticks/index.ts` exports five tools. The engine must supply `ctx.connection.access_token` and `ctx.connection.realm_id`.
- **Manifest:** `plugins/quickbooks/manifest.json`. Plans: `all`. Creates need approval.

## Environment

| Name | Where | Purpose |
| --- | --- | --- |
| `QBO_CLIENT_ID` | occultation `production.env` | Intuit app client id. |
| `QBO_CLIENT_SECRET` | occultation `production.env` | Intuit app client secret. Used with Basic auth in `refresh()`. |

**Owner:** not in `production.env` yet. No existing key covers QuickBooks. Create the Intuit developer app, then add both values to `production.env`.

## Sign-in

- Token endpoint: `https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer`.
- Core passes `access_token`, `refresh_token` and `realm_id` (the company id returned by Intuit at sign-in). `connect()` rejects a set missing any of them.
- API base: `https://quickbooks.api.intuit.com/v3/company`, with `minorversion=65` on each call. Production only; no sandbox switch exists in code.
- Scopes and redirect URI: not defined in this repo. Confirm with the Intuit app.

## Still needed

- Owner: Intuit app with production keys, and approval to use the accounting scope.
- The OAuth callback that stores `realm_id`, and a rule that calls `refresh()` when `expires_at` has passed.
- No live API call has been made. Tests mock `fetch`.

## Tests

- Pulsar: `python -m unittest discover -s plugins/quickbooks/pulsar/tests -t plugins/quickbooks/pulsar`
- Sticks: `npm test` at the plugins repo root.
