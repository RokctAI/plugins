"""Validate every plugins/<id>/manifest.json. Run: python3 scripts/check.py"""
import json, pathlib, re, sys
from jsonschema import Draft202012Validator

root = pathlib.Path(__file__).resolve().parent.parent
v = Draft202012Validator(json.loads((root / "schema/manifest.schema.json").read_text()))
bad, tools = 0, {}
for d in sorted(p for p in (root / "plugins").iterdir() if p.is_dir()):
    m = json.loads((d / "manifest.json").read_text())
    errs = [e.message for e in v.iter_errors(m)]
    if d.name != "_template" and m.get("id") != d.name:
        errs.append(f"id {m.get('id')!r} != folder {d.name!r}")
    if not (d / m.get("icon", "icon.svg")).exists():
        errs.append("icon file missing")
    for side, key in (("pulsar", "module"), ("sticks", "entry")):
        s = m.get("sides", {}).get(side)
        if s and not (d / s[key]).exists():
            errs.append(f"{side} file {s[key]} missing")
    declared = m.get("sides", {}).get("sticks", {}).get("tools", [])
    for t in declared:
        if t in tools and d.name != "_template":
            errs.append(f"tool {t} already owned by {tools[t]}")
        tools[t] = d.name
    # The profile page lists every tool in plain words (Ray 2026-12-12): one entry per declared tool, no more.
    named = [t["name"] for t in m.get("profile", {}).get("tools", [])]
    if "profile" in m and sorted(named) != sorted(declared):
        errs.append(f"profile tools {sorted(named)} != manifest tools {sorted(declared)}")
    entry = m.get("sides", {}).get("sticks", {}).get("entry")
    if entry and (d / entry).exists():
        exported = set(re.findall(r'^\s*name:\s*"([a-z][a-z0-9_]*)"', (d / entry).read_text(), re.M))
        if exported != set(declared):
            errs.append(f"manifest tools {sorted(declared)} != exported {sorted(exported)}")
    for e in errs:
        print(f"{d.name}: {e}"); bad += 1
print("ok" if not bad else f"{bad} problem(s)")
sys.exit(1 if bad else 0)
