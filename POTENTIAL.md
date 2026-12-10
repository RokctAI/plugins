# Potential plugins

The work list for this marketplace. Any agent (a thread, a builder Stick, or
Ray's local agent) can pick an entry up. To claim one, set its status to
`in progress` with your name/thread in a PR, then follow [GUIDE.md](GUIDE.md).
When it merges, set it to `done`.

Status: `idea` · `in progress` · `done`

## Moves (existing code to bring in, then delete the old location)

| Plugin | Today lives in | Auth | Plans | Status | What's left |
| --- | --- | --- | --- | --- | --- |
| Email (IMAP/SMTP) | core `pulsar/connectors_email.py` (`api.connectors.email.*`, core #1839/#1840) | imap_smtp | all | in progress | Move code to `plugins/email/pulsar`, add Stick send/read tools (sends need owner Approve), core loader, delete old file |
| Sage (SA) | core `pulsar/connectors_sage.py` (core #1869) | api_key: our `SAGE_ZA_API_KEY` + user's Sage login + companyid | all | idea | Move code; write Stick tools over the cmds; partner key from Sage SA still pending |
| GitHub | sticks-server `github-app.ts`, patch 0031/0033 (#178, #193) | github_app (App in SticksPlatforms org; keys `STICKS_GITHUB_APP_*`) | all | excluded | Not moving. Stays in sticks-server (decision 2026-12-09). |
| Xero | engine `connections/*` | oauth2 | all | idea | Move sign-in to the shared Pulsar connection; Stick tools |
| Gmail | engine `connections/*` | oauth2 (Google) | all | in progress | Same as Xero; may fold into Email as a provider |
| Google Calendar | engine `connections/*` | oauth2 (Google) | all | in progress | Shared calendar connector does not exist yet in core; build it here |

## New ideas

| Plugin | What it does | API / auth notes | Plans | Status |
| --- | --- | --- | --- | --- |
| Microsoft 365 (Outlook mail + calendar) | Mail and calendar for M365 tenants | Microsoft Graph, oauth2 | all | in progress |
| WhatsApp | Reach a Stick on WhatsApp | One shared hub number we pay for; Meta fees from tenant credits (control #310/#311) | all | in progress |
| eTenders portal | Submit tenders on the portal | Tenant's own supplier login; owner Approve before submit; Ray to show the real submit pages | pro, team, ultra | idea |
| QuickBooks Online | Accounting | Intuit oauth2 | all | in progress |
| Google Drive | Search, read, create files and folders | Google oauth2 (full Drive scope) | all | in progress |
| Slack | Post and read channels | Slack oauth2 bot | team, ultra | in progress |

## Suggested next (business first, life second)

Suggestions from me, not from the spec. Popular apps are a reference only; we do not depend on Composio. Auth and
endpoints marked "confirm" must be checked against the vendor's docs before building. Where a Google or Microsoft
client already exists, the plugin reuses it.

| Plugin | Area | Why | Auth | Plans | Status |
| --- | --- | --- | --- | --- | --- |
| Stripe | Business | Invoices, payments, subscriptions | API key or OAuth (confirm) | all | suggested |
| HubSpot | Business | Contacts, deals, pipeline | oauth2 | all | suggested |
| Notion | Business | Pages and databases for records and notes | oauth2 | all | suggested |
| Google Sheets | Business | Read and write reports | oauth2 (Google client, reuse) | all | suggested |
| Trello | Business | Boards and cards for jobs and tasks | API key and token (confirm) | all | suggested |
| Shopify | Business | Orders, products, stock for retail | oauth2 | pro, team, ultra (confirm) | suggested |
| DocuSign | Business | Send and track contracts for signature | oauth2 | pro, team, ultra (confirm) | suggested |
| Todoist | Life | Personal tasks and reminders | oauth2 or API token (confirm) | all | suggested |
| Google Tasks | Life | Tasks in the Google account | oauth2 (Google client, reuse) | all | suggested |
| Microsoft To Do | Life | Tasks in the Microsoft account | oauth2 (Microsoft client, reuse) | all | suggested |
| Spotify | Life | Playlists and what is playing | oauth2 | all | suggested |
| Google Photos | Life | Find and share photos | oauth2 (Google client, reuse) | all | suggested |
| Dropbox | Life | Files and folders | oauth2 | all | suggested |
| Calendly | Life | Share availability, see bookings | oauth2 | all | suggested |
| Splitwise | Life | Shared household expenses | oauth2 (confirm) | all | suggested |
