"""Validate every plugins/<id>/manifest.json. Run: python3 scripts/check.py"""
import json, pathlib, sys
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
    for t in m.get("sides", {}).get("sticks", {}).get("tools", []):
        if t in tools and d.name != "_template":
            errs.append(f"tool {t} already owned by {tools[t]}")
        tools[t] = d.name
    for e in errs:
        print(f"{d.name}: {e}"); bad += 1
print("ok" if not bad else f"{bad} problem(s)")
sys.exit(1 if bad else 0)
