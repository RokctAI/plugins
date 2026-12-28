"""Who wins at a buyer, from the awards that the state has published (the older tender app's "buyer dossier").

``market.json`` is worked out from 32,589 published awards up to its day (RokctAI/corporate tender/awards-dataset): only
buyers with at least 30 awards whose winner is named. It holds counts and shares, nothing about a person: a winner whose
name reads like a person's is left out, only its share stands there.

NO PRICES, on purpose. The older app also showed what a buyer "usually pays". Those amounts are not right: in the
published list most lost the comma before the cents, so R 1 769 215.39 stands there as R 176 921 539 (looked at
2026-12-28: under 2 in 100 amounts still have cents, and the middle one went from R3.6 million in 2023 to R23 million in
2024). Showing them would push an owner's price up by ten to a hundred times. Pure: no database, no network."""
import json
import os
import re

_SUFFIXES = frozenset("soc ltd limited pty (pty) (soc) (ltd) inc".split())
_data = None


def _table():
    global _data
    if _data is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "market.json"), encoding="utf-8") as f:
            _data = json.load(f)
        names = {}
        # Two buyers with one short name: the one with the most awards has it.
        for key, row in sorted(_data["buyers"].items(), key=lambda kv: (-kv[1]["awards"], kv[0])):
            for name in _names(row["buyer"]) | {key}:
                names.setdefault(name, key)
        _data["names"] = names
    return _data


def _key(name):
    return " ".join(str(name or "").lower().split()).rstrip(".,;:")


def _short(key):
    words = key.split()
    while words and words[-1] in _SUFFIXES:
        words.pop()
    return " ".join(words)


def _names(buyer):
    """The names a buyer goes by: as written, without "SOC Ltd", without what stands in brackets, and a short name in
    brackets by itself ("... (SANRAL)")."""
    bare = _key(re.sub(r"\([^)]{2,40}\)", " ", str(buyer or "")))
    out = {_key(buyer), _short(_key(buyer)), bare, _short(bare)}
    out |= {k for k in map(_key, re.findall(r"\(([^)]{2,40})\)", str(buyer or ""))) if " " not in k and 2 <= len(k) <= 12 and k not in _SUFFIXES}
    return {n for n in out if n}


def about(item):
    """{known, buyer, to, awards, winners, once, top_share, top} for a listing's buyer, or {known: False} with why."""
    table = _table()
    asked = item.get("institution") or item.get("organization")
    key = next((table["names"][n] for n in (_key(asked), _short(_key(asked))) if n in table["names"]), None)
    note = "Published awards only: many are never published. This says who won before, never who will."
    if key is None:
        return {"known": False, "why": "There are too few published awards of this buyer to say who wins there.", "to": table["to"]}
    row = table["buyers"][key]
    return dict({"known": True, "to": table["to"], "note": note}, **row,
                says="%d%% of the awards went to a business that won there once only; the business that won most has %d%%."
                     % (row["once"], row["top_share"]))
