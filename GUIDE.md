# How to build a plugin

Written for people and for builder Sticks. A new plugin is one folder and one PR.

## 1. Copy the template

```bash
cp -r plugins/_template plugins/<id>
```

`<id>` is lowercase letters, digits and `_` (e.g. `sage`, `google_calendar`).
Set `"id"` in the manifest to the same value.

## 2. Fill in `manifest.json`

| Field | Meaning |
| --- | --- |
| `id` | Folder name. Pulsar exposes it as `api.connectors.<id>.*`. |
| `name`, `summary` | Shown on the Plugins screen. Summary is one line, max 120 chars. |
| `icon` | `icon.svg` (preferred) or `icon.png` in the folder. |
| `category` | `email`, `calendar`, `accounting`, `code`, `storage`, `messaging`, `other`. |
| `job` | The one job it does: `crm`, `books`, `tasks`, `hr`, `email`, `calendar`, `files`, `chat`, `tenders`, `other`. **One home per job** (Ray 2026-12-12): when a company has two things on the same job (say HubSpot and our CRM, or Xero and our ERP books), the owner picks one home once and the other is paused, never deleted. Sticks see only the home's tools. Disconnecting the home switches the other back on. Our own modules' jobs live in core `pulsar/job_homes.py`. Adding a plugin to the curated list means giving it its job. |
| `plans` | Who sees it: `all`, or any of `free`, `starter`, `pro`, `team`, `ultra`, `hub`. |
| `sides.pulsar.module` | Python file with the connection code (optional side). |
| `sides.sticks.entry` | TypeScript file exporting `tools` (optional side). |
| `sides.sticks.tools` | Tool names. Must be unique across all plugins. |
| `auth` | `oauth2`, `api_key`, `imap_smtp`, `github_app` or `none`. |
| `platform_keys` | OUR keys (e.g. `SAGE_ZA_API_KEY`). Env var names only. |
| `user_fields` | What the tenant types in to connect. Mark passwords `secret`. |
| `writes_need_approval` | Default `true`: any tool that sends, posts or changes data asks the owner first. |
| `profile` | The plugin's page in the app: `tagline`, `about`, optional `made_by`, `made_by_url`, `privacy_url`, `docs_url`, `support_url`, `added` (YYYY-MM), `sign_in_host`, `prompts` (ready-made asks; leave out when none) and `tools` (one `{name, title, asks}` per Sticks tool, title in plain words). `scripts/check.py` checks the tools match. |

A plugin needs at least one side. Most have both.

## 3. Write the Pulsar side

`pulsar/connector.py` holds `connect()`, `status()` and whatever calls the
service. It stores the tenant's details on the **shared connection** in core,
so every module (ERP, HRMS, CRM, Sticks) reads the same one. Pulsar only:
Frappe is frozen and never gets plugin code.

**When it ends.** A disconnect erases the connection, and deleting an account erases all of that person's (core
`plugin_connections.py`). Nothing to write for that, unless the plugin keeps a login itself: then call
`connector_access.keeps(STORE)`, with the person's name (`connector_access.kept_under`) as the entry's name. If the
service can end an access, add `"revoke": {"url": ...}` to `OAUTH` (and `"json": True` if it wants a JSON body) and an
`accounts(connection, get)` that names the service's own account. Core ends the access there only when nobody else has
that account connected, since most services end everybody's at once.

## 4. Write the Sticks side

`sticks/index.ts` exports `tools`. Each tool has `name`, `description`,
`input_schema`, `write` (true if it changes anything) and `run(input, ctx)`.
`ctx.connection` is the shared connection; never add a second sign-in.

## 5. Keys and secrets

- Never create a new secret when `MONOREPO_PAT` will do.
- Our platform keys go in occultation `production.env`, then list the name in
  `platform_keys`. Never put a value in this repo.
- Tenant keys are entered by the tenant and stored on their connection.

## 6. Test

```bash
pip install jsonschema && python3 scripts/check.py
```

CI runs the same check. Add unit tests (`pulsar/tests/test_*.py` with an empty
`pulsar/tests/__init__.py`, and `sticks/*.test.ts`) and mock the outside service;
tests never call it for real. CI runs both test suites through
`RokctAI/shared-workflows` (`universal-pulsar-ci.yml` and `universal-node-ci.yml`),
so the folder names above must match.

Run locally:

```bash
python -m unittest discover -s plugins/<id>/pulsar/tests -t plugins/<id>/pulsar
npm install && npm test
```

## 7. Rules

- **No aliases.** When moving a plugin in, delete the old code and switch every
  caller in the same change.
- **Branding:** a Stick is just "a Stick" on the Sticks platform. Never name the
  engine or write "by ROKCT".
- **Showing the Plugins screen** stays opt-in per app (`ConnectorsSection.register()`).
- New or changed visible UI needs Ray's yes on a light-mode render first.

## 8. Hand in

Open a PR with only your plugin folder, marked ready. The verifier merges it.
The next hub and engine build pick it up automatically.
