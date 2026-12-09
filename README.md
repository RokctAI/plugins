# plugins

Our internal mini marketplace. Every plugin (connector) that Sticks or Pulsar
can offer lives here, one folder each. The hub reads this catalogue to fill
the app's **Plugins** screen, and the same connection works on both sides:
an ERP-only tenant connects Gmail once, and the Stick uses that connection
when the tenant moves to AI.

- **Build time:** the hub's Pulsar and the Sticks engine take **all** plugins.
  There is no per-build choice.
- **Runtime:** each manifest's `plans` decides who sees a plugin.

Start with [GUIDE.md](GUIDE.md).

| Folder | What it is |
| --- | --- |
| `plugins/<id>/` | One plugin: manifest, icon, Pulsar code, Stick tools |
| `plugins/_template/` | Copy this to start a new one |
| `schema/manifest.schema.json` | The manifest rules |
| `scripts/check.py` | Validates every plugin (runs in CI) |
| `POTENTIAL.md` | Plugins to build or move in; anyone can pick one up |
