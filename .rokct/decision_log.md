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

## 2026-12-09 — GitHub plugin excluded

The GitHub plugin is not moved into this repo. It stays in sticks-server.
POTENTIAL.md marks it `excluded`. Remaining moves: Email, Xero, Gmail, Google Calendar.

## 2026-12-09 — SETUP.md per plugin

Each plugin has a `SETUP.md` covering registration, environment variables, sign-in,
tests and open items. Registration is stated as-is: the Pulsar `connect`/`status`/`refresh`
functions are not yet registered as `api.connectors.<id>.*` commands, and no OAuth
callback exists in core. Sage is the only plugin with registered commands.
