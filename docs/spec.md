# plugins — accepted brief

> Copied verbatim from https://github.com/RokctAI/factory/issues/98 at spawn time. Do not edit: this is the
> record of what was accepted. Decisions taken while building belong in
> `.rokct/decision_log.md`.

**One line:** One curated home for every Sticks and Pulsar plugin (connector): manifest, connection code and Stick tools per folder.

## Rationale

Today plugins are split across the Sticks engine (connections/*, github-app.ts) and Pulsar core (connectors_email.py, Sage). Ray (2026-12-09) wants one repo holding them all, matching the app's Plugins screen, so there is one curated list for both sides.

Each plugin is a folder: `plugins/<id>/manifest.json` (name, icon, plans, keys it needs, sides: pulsar and/or sticks), the Pulsar connector code, and the tools a Stick can use. The hub's Pulsar and the Sticks engine pull them in at build time. A guide (GUIDE.md) explains how to build, test and add one, written so builder Sticks can add a plugin as one folder. Secrets rule: never a new secret when MONOREPO_PAT works; keys go in occultation production.env.

Done = repo with guide and manifest schema, then Email, Sage, GitHub, Xero, Gmail and Calendar moved in, and core and sticks-server consuming it with the old locations deleted (no aliases).
