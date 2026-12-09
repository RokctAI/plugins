# WhatsApp: what it needs to work

## Register

- **Pulsar side:** `pulsar/connector.py` exposes `connect()` and `status()` as plain functions. `connect()` raises if the platform keys are missing and returns the hub number as the connection record. Nothing registers these as `api.connectors.whatsapp.*` commands yet.
- **Core loader:** imported when `PULSAR_PLUGINS_ROOT` is set. Registers nothing.
- **Sticks side:** `sticks/index.ts` exports `whatsapp_send_text` and `whatsapp_send_template`. The engine must supply the engine environment (the hub keys are read from `process.env`, never from the tenant).
- **Manifest:** `plugins/whatsapp/manifest.json`. Plans: `all`. Writes need approval.

## Environment

| Name | Where | Purpose |
| --- | --- | --- |
| `WHATSAPP_ACCESS_TOKEN` | occultation `production.env` | Meta system user token for the WhatsApp Cloud API. |
| `WHATSAPP_PHONE_NUMBER_ID` | occultation `production.env` | The one hub number we pay for. |

**Owner:** not in `production.env` yet. No existing key covers WhatsApp. Create the Meta Business app and Cloud API number, generate a system user token, then add both values to `production.env`.

## Meta requirements

- Graph API version `v20.0` (hard-coded in `sticks/index.ts`).
- Free-form text only works inside the 24-hour customer window. Outside it, a pre-approved template is required. Templates are approved in Meta Business Manager, and the template name and language must match exactly.
- Tenants do not enter credentials. Meta fees are a commercial decision (control #310/#311).

## Still needed

- Owner: Meta Business app, the hub number registered to the Cloud API, and the token above.
- Owner: at least one approved template for outside-window messages, created in Meta Business Manager.
- No live message has been sent. Tests mock `fetch`.

## Tests

- Pulsar: `python -m unittest discover -s plugins/whatsapp/pulsar/tests -t plugins/whatsapp/pulsar`
- Sticks: `npm test` at the plugins repo root.
