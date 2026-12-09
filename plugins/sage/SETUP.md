# Sage (SA): what it needs to work

## Register

- **Pulsar side:** `pulsar/connector.py` registers `api.connectors.sage.*` when it is imported. Core's `pulsar/plugin_loader.py` (core PR #1874) imports it, but only if `PULSAR_PLUGINS_ROOT` points at a checkout of `RokctAI/plugins`. Set it on every Pulsar deployment. Without it, Sage is not registered.
- **Whitelist:** each command is registered with `sc.fn(...)` (not `http_api.whitelist`). Writes are POST only (`connect`, `disconnect`, `select_company`, `create_customer`, `create_invoice`).
- **Sticks side:** `sticks/index.ts` exports seven tools. Each calls `ctx.pulsar.call("api.connectors.sage.<cmd>", args)`. The Sticks engine must provide `ctx.pulsar.call`. That interface is not in this repo and is not verified.
- **Manifest:** `plugins/sage/manifest.json` lists the tools. `scripts/check.py` fails if they do not match the exported names.

## Environment

| Name | Where | Purpose |
| --- | --- | --- |
| `SAGE_ZA_API_KEY` | occultation `production.env`, or site config `sage_za_api_key` | Our partner key from Sage. Sent as the `apikey` query value. |
| `SAGE_ZA_BASE_URL` | optional env | Overrides the API base. Default is the Sage SA reseller API 2.0.0. |

**Owner:** `SAGE_ZA_API_KEY` is not in `production.env` yet. It comes from Sage SA as a partner, not from a registration we create. Add it when Sage issues it.
| `PULSAR_PLUGINS_ROOT` | Pulsar deployment env | Path to a checkout of `RokctAI/plugins`. The loader reads `plugins/<id>/manifest.json` under it. |
| `PULSAR_SDK_ROOT` | Pulsar deployment env | Root of the SDK repos. Core's `sdk_paths.py` finds `pulsar_map` (and the other SDK packages) under `<root>/zones/map/pulsar/src`. This is why `zones` mattered: core's Pulsar gateway imports `pulsar_map` at startup. |

## Tenant login

- The person enters their Sage email and password once (`connect`). Pulsar stores the password encrypted and never returns it.
- Each request is HTTP Basic auth with that login, plus `apikey` and `companyid`.
- The login may see several companies. `connect` picks one if there is only one; otherwise `select_company` must be called.

## Still needed

- Core Email (`pulsar/connectors_email.py`) must stay in core. Sage imports `_mailbox_owner` and `_stick_requester` from it. Moving Email is a separate change.
- Owner: the Sage SA partner key is pending. Do not enable Sage for any tenant until it is in `production.env`.
- Core PR #1874 is draft. Until it merges, Sage still lives in core and this plugin is not loaded.

## Tests

- Pulsar: `python -m unittest discover -s plugins/sage/pulsar/tests -t plugins/sage/pulsar`. Core modules are stubbed, so no core checkout is needed.
- Sticks: `npm test` at the plugins repo root.
