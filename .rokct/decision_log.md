# Decision log

Decisions taken while building. Newest at the bottom.

## 2026-12-09 — Build new-idea plugins before moved ones

The six moved plugins (Email, Sage, GitHub, Xero, Gmail, Calendar) need source
from the core, sticks and sticks-server repos. Their source is not yet
confirmed, so the new-idea plugins were built first from this repo's guide.

## 2026-12-09 — Built: m365, whatsapp, quickbooks, google_drive, slack

- Each plugin is a folder with manifest, icon, `pulsar/connector.py`,
  `sticks/index.ts`, and `pulsar/test_connector.py` (stdlib unittest, no
  network).
- Pulsar side validates and stores the connection record only. Core runs the
  OAuth2 sign-in and passes tokens in `user_fields`. Sticks side makes the API
  calls using `ctx.connection`.
- Tool names are prefixed per plugin (`m365_`, `whatsapp_`, `qbo_`, `gdrive_`,
  `slack_`) so they stay unique across plugins.
- Platform keys are env var names only: `MS_GRAPH_CLIENT_ID`,
  `MS_GRAPH_CLIENT_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`,
  `QBO_CLIENT_ID`, `QBO_CLIENT_SECRET`, `GOOGLE_OAUTH_CLIENT_ID`,
  `GOOGLE_OAUTH_CLIENT_SECRET`, `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`.
  Values belong in occultation `production.env`.
- Slack requires a bot token (`xoxb-`) and is limited to team and ultra plans.
- Slack tools: list channels, list users, read channel, post message, reply in
  thread. Writes need approval.
- WhatsApp tools: send text (inside the 24-hour window) and send approved
  template (outside it). Both need approval.
- QuickBooks tools: list and get invoices, list customers, create customer,
  create invoice. Creates need approval.
- Google Drive tools: search, read, create folder, create text file. Creates
  need approval. Uses the full Drive scope (`auth/drive`), because `drive.file`
  would only expose files this app created. The full scope is a restricted
  scope that needs Google verification before production.
- Microsoft 365 tools: list mail, list events, send mail, create event. Sends
  and creates need approval.
- Token refresh: m365, quickbooks and google_drive expose `refresh(connection)`
  in Pulsar. Core is assumed to call it when `expires_at` has passed. Slack bot
  tokens do not expire, so Slack has no refresh.
- `scripts/check.py` now fails when a manifest's `tools` list does not match the
  tool names exported from `sticks/index.ts`. This keeps any tool the verifier
  removes consistent in both places.
- All write tools set `write: true` and rely on the default
  `writes_need_approval: true`.
- Icons are simple letter tiles, not brand logos. Replace with official assets
  once the brand use is cleared.

## 2026-12-09 — eTenders not built

The submit flow needs the real portal pages, which Ray has not provided yet.
Building it now would mean inventing the endpoints. It stays `idea` in
POTENTIAL.md.

## 2026-12-10 - Tenders plugin (matching) moved in

`plugins/tenders` holds the tender and grant matching cmds, moved unchanged
from the agent SDK (`agent/pulsar/cmds.py`, deleted there in the paired agent
PR). Names stay `api.sticks.tenders.*`: the Sticks app and engine call them by
those names. The Sticks side (`tenders_*` tools and the portal Submit lock)
stays in the engine, like Email. The eTenders portal submit pages are still
unbuilt (above).

## Unverified

- The OAuth token shape passed in `user_fields` is assumed. Confirm with core's
  connector loader before merging.
- Sticks tool calls have not been run against the live APIs. Only the Pulsar
  side is unit-tested.
- Sticks tests (`sticks/index.test.ts` in each plugin, 30 tests) mock `fetch`.
  `npm test` runs `scripts/run-sticks-tests.mjs`, which finds the files and runs
  them with tsx. No typecheck is configured.
- Pulsar tests moved to `pulsar/tests/test_connector.py` (with `__init__.py`) so
  the shared `universal-pulsar-ci.yml` finds them. It discovers folders named
  `*tests` under `pulsar/`.
- CI is `.github/workflows/ci.yml`. It calls the shared workflows
  `universal-pulsar-ci.yml` (Python tests), `universal-node-ci.yml` (Sticks tests
  with `npm test`, build skipped), plus a local manifest-check job. Lint is in
  its own `.github/workflows/linter.yml` ("Code Quality"), matching the fleet
  pattern used by paas, gravity and most repos: push to main, PRs, daily schedule,
  manual dispatch, with `copyright-text`. Occultation's caller was not used because
  it differs from the rest of the fleet. The linter's standardizer job can
  auto-fix and commit. Security, license and other shared workflows are not added. The old
  `check.yml` is removed. The shared workflows are called at `@main`, as most
  fleet callers do. Not yet run on GitHub.
- The Google Drive upload uses a hand-built multipart body. Confirm it against
  the live API.

## 2026-12-09 — Sage moved from core (draft, paired with core PR #1874)

- Source: `core/pulsar/pulsar/connectors_sage.py` and its test. Moved verbatim to
  `plugins/sage/pulsar/cmds.py`. Commands and behaviour are unchanged.
- Core PR #1874 (draft) deletes the old module and test, and extends
  `sdk_cmds_v16.cmd_files` to scan `PULSAR_PLUGINS_ROOT/plugins/<id>/pulsar/` for
  `cmds.json` / `cmds.py`. This reuses the existing loader instead of a second one.
  Without that env var, Sage stops working. Set it on every Pulsar deployment before
  merging core.
- `PULSAR_SDK_ROOT` cannot serve this repo: its layout is `plugins/plugins/<id>/pulsar`,
  which does not match `<root>/<repo>/<sdk>/pulsar/`.
- Plugin Pulsar modules are named `pulsar/cmds.py` on every plugin, to match the loader.
- The Sage Pulsar module still imports `_mailbox_owner` and `_stick_requester` from
  `pulsar.connectors_email`. Email is not yet moved, so that dependency stays.
- The plugin guide's `connect(user_fields)` / `status(connection)` contract does not
  match Sage. Sage is a set of registered cmds with its own password store. The move
  keeps Sage's shape.
- Sage has no Stick tools in the existing code. The seven tools in
  `sticks/index.ts` are new. They call `ctx.pulsar.call(cmd, args)`, which is an
  assumed interface of the Sticks engine. Not verified against the engine.
- Pulsar tests run only when `PULSAR_CORE` is set (CI sets it). Locally they skip.
  Core's Pulsar imports need packages beyond `requirements.txt` (e.g. `pulsar_map`),
  so they were not run locally.
## 2026-12-09 — GitHub plugin excluded

The GitHub plugin is not moved into this repo. It stays in sticks-server.
POTENTIAL.md marks it `excluded`. Remaining moves: Email, Xero, Gmail, Google Calendar.

## 2026-12-09 — MANUAL.md per plugin

Each plugin has a `MANUAL.md` listing only the steps a person must do by hand (app
registrations, keys to add to `production.env`). Setup notes were removed as too
broad. The Pulsar registration gap is recorded in the guide, not per plugin.

## 2026-12-10 � Email moved from core (draft, paired with core PR #1875)

- Source: core/pulsar/pulsar/connectors_email.py and its test. Moved to
  plugins/email/pulsar/cmds.py (copy, then wired to the shared rules).
- The two shared rules Sage also needs (stick_requester, mailbox_owner) moved to
  core pulsar/connector_access.py, so no plugin imports another. Sage now imports from
  connector_access, not from connectors_email.
- Core PR #1875 (draft, stacked on #1874) deletes the old module, its test and the
  http_api.py import. Email loads only with PULSAR_PLUGINS_ROOT set.
- Not moved: the Sticks side in sticks-server (overlay/apps/sticks-engine/src/email-plugin.ts).
  The engine import path for plugin Sticks tools is not defined, so it stays there.
- gent/agent/pulsar/cmds.py has its own copy of the same helpers and email code. Out of
  scope here; it needs its own decision.

## 2026-12-10 � Gmail and Google Calendar built as new plugins

- Gmail is a separate plugin (plugins/gmail), not part of Email. Email is any IMAP/SMTP mailbox
  with an app password; Gmail is the Google account connection (OAuth, Gmail scopes). An earlier note here said
  Gmail folds into Email. That was wrong.
- Google Calendar (plugins/google_calendar) has no existing source. It is built new on the same Google OAuth
  client as Drive.
- Both use pulsar/cmds.py with connect/status/refresh (same shape as Drive), Sticks tools that call Google
  APIs with ctx.connection.access_token, stub-free unit tests with mocked HTTP, and MANUAL.md steps.
- Not verified against Google's live APIs. Gmail and Calendar scopes are restricted or sensitive and need Google
  verification before production use.
