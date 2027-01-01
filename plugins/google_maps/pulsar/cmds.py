# Copyright (c) 2027 ROKCT INTELLIGENCE (PTY) LTD
# SPDX-License-Identifier: AGPL-3.0-only
"""A Stick finds businesses and places by location (Ray 2026-12-30: "Can sticks get a map? Say google map so they can
search for businesses or poi on it by location", then "Ok api then"; agent queue item 1240).

  api.sticks.places.ready    whether this server can look places up at all; an app's own call also says that it draws the card
  api.sticks.places.search   a Stick's search, never a person's or a guest's
  api.sticks.places.card     what the app draws for a search: the places, their links and the picture of the map

Google's service is "Maps Experience agent tools", not its plain Places API: its terms are the ones that let an AI read the
answer and let a chat keep it (Service Specific Terms, section 10, read 2027-01-01 as changed on 16 December 2026). From them:
- 10.2.1: every answer stands with its links to Google Maps, in words and on the card.
- 10.2.2: an answer is kept for the chat it was given in, two years at most (KEPT_DAYS). Nothing else is kept of it.
- 10.3.1 and the Agreement's 3.2.3: nobody takes the places out of the chat into a list, a file or the customers.
- "near a non-Google map": the map is Google's own picture, and it goes from Google straight to the person's app, so the
  app gets a signed address and this server never fetches or keeps the picture (Google's FAQ on Maps Static).

The key is ours, so what it may cost has an end: DAY_SEARCHES for each business, and MONTH_SEARCHES and MONTH_PICTURES for the whole platform
stay under what Google gives free each month (10,000 of each, read 2027-01-01; then 7 and 2 dollars per 1,000).
"Pro" searches, which cost twice as much, are never asked for.

The keys come from the server's settings: GOOGLE_STICKS_MAP_KEY searches and never leaves the server. It is a name of its own on purpose: the
delivery apps' address search (GOOGLE_PLACES_KEY) may fall back to the key that the phone apps carry, and anybody can copy that one. GOOGLE_MAP_PICTURE_KEY stands in the picture's
address, so it opens pictures only, and only with the signature of GOOGLE_MAP_PICTURE_SECRET. Without the first one Sticks have
no such tool; without the other two the card stands without its map. Both calls of the app are POST, since each writes (who
draws the card, how many pictures went).
"""

import base64
import contextlib
import datetime as _dt
import hashlib
import hmac
import inspect as _inspect
import json
import os
import re
import secrets
import urllib.parse
from zoneinfo import ZoneInfo

from pulsar import sdk_fx_v16 as fx
from pulsar import tenancy
from pulsar.connector_access import kept_under, stick_requester

_R = _inspect.Parameter.empty
SEARCH_URL = "https://mapstools.googleapis.com/v1:searchText"
PICTURE_HOST, PICTURE_PATH = "https://maps.googleapis.com", "/maps/api/staticmap"
TIMEOUT = 20
# Five is the most that Google counts as a plain search. More, and its "extended details", cost double.
MOST_PLACES = 5
MOST_WORDS = 200
DAY_SEARCHES, MONTH_SEARCHES = 30, 9500
DAY_PICTURES, MONTH_PICTURES = 100, 9500
KEPT_DAYS = 700
CARDS = "sticks_places"
DRAWS = "sticks_places_drawn"  # on the person: their app knows the card
GOOGLE_HOSTS = ("maps.google.com", "www.google.com", "google.com", "maps.app.goo.gl")

NOT_READY = "Places can't be looked up on this server yet. Nothing was searched."
NOT_A_STICK = "Ask a Stick to look a place up."
DAY_OVER = "This business has used its %d place searches of today. They start again tomorrow. Nothing was searched."
MONTH_OVER = "No more places can be looked up this month. Nothing was searched."
NO_ANSWER = "Google Maps did not answer. Nothing was found or kept. Try again in a while."


class PlacesError(Exception):
    """A friendly, user-safe line."""


def _friendly(fn):
    def run(*args, **kw):
        try:
            return fn(*args, **kw)
        except PlacesError as e:
            return {"status": "error", "message": str(e)}
    run.__name__ = fn.__name__
    run.__doc__ = fn.__doc__
    return run


def _setting(name):
    return str(os.environ.get(name) or "").strip()


def _signed_in():
    user = fx.session.user
    if not user or user == "Guest":
        raise PlacesError("Please sign in first.")
    return user


def _name(person):
    """One name for a person, whether their app or a Stick of theirs calls. The platform's administrator has two there, an
    email and Administrator (core connector_access.kept_under)."""
    return str(kept_under(person) or "").strip().lower()


def _kept(key, **of):
    raw = fx.db.get_default(key, **of)
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _room(key, period, most):
    """Counts one more in this period, or says False when there is no room. In the business's own turn, so two at the same
    moment count as two. An earlier period's number goes. Counted before the call: a failed one costs at most one too many."""
    with fx._reg().store.transaction():
        held = _kept(key)
        used = held.get("used") if held.get("period") == period else 0
        if (used or 0) >= most:
            return False
        fx.db.set_default(key, json.dumps({"period": period, "used": (used or 0) + 1}))
        return True


def _give_back(key, period):
    with fx._reg().store.transaction():
        held = _kept(key)
        if held.get("period") == period and (held.get("used") or 0) > 0:
            fx.db.set_default(key, json.dumps({"period": period, "used": held["used"] - 1}))


def _month():
    """Google's month: it bills by the clock of California."""
    return _dt.datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m")


def _most(name, most):
    """A limit as the server's settings have it; never more than a whole number that was meant."""
    try:
        return max(0, int(_setting(name) or most))
    except ValueError:
        return most


def _platform():
    return tenancy.use(tenancy.PLATFORM) if tenancy.enabled() else contextlib.nullcontext()


def _count(what, day_most, month_most):
    """"" when this one may go, else which limit is reached: "day" or "month"."""
    day, day_key, month_key = str(fx.nowdate()), "sticks_places_%s_day" % what, "sticks_places_%s_month" % what
    if not _room(day_key, day, day_most):
        return "day"
    with _platform():
        if _room(month_key, _month(), month_most):
            return ""
    _give_back(day_key, day)
    return "month"


@_friendly
def places_ready():
    user = _signed_in()
    out = {"ready": bool(_setting("GOOGLE_STICKS_MAP_KEY"))}
    if out["ready"] and stick_requester(user) is None:  # a person's own app: it knows the card
        if not _kept(DRAWS, parent=_name(user)):
            fx.db.set_default(DRAWS, json.dumps({"draws": 1}), parent=_name(user))
    return out


def _link(url):
    """Only an address at Google itself goes on."""
    url = str(url or "").strip()
    parts = urllib.parse.urlsplit(url)
    return url if parts.scheme == "https" and parts.hostname in GOOGLE_HOSTS and "@" not in parts.netloc and len(url) < 2000 else ""


def _line(value, most=160):
    return re.sub(r"[\s`|\[\]<>]+", " ", str(value or "")).strip()[:most].strip()


def _degrees(point, key, most):
    v = (point or {}).get(key)
    return round(float(v), 6) if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= most else None


def places_of(answer):
    """Google's answer as we pass it on, and its words with the places numbered as on the card. A place without its name
    or its link is left out: it couldn't be credited."""
    out, number = [], {}
    for i, p in enumerate((answer.get("places") or [])[:MOST_PLACES]):
        if not isinstance(p, dict):
            continue
        credit, links = p.get("attribution") or {}, p.get("googleMapsLinks") or {}
        name, url = _line(credit.get("title")), _link(links.get("placeUrl")) or _link(credit.get("url"))
        if not name or not url:
            continue
        row = {"name": name, "link": url}
        way = _link(links.get("directionsUrl"))
        if way:
            row["directions"] = way
        lat, lng = _degrees(p.get("location"), "latitude", 90), _degrees(p.get("location"), "longitude", 180)
        if lat is not None and lng is not None:
            row["at"] = [lat, lng]
        out.append(row)
        number[i] = len(out)
    about = re.sub(r" ?\[(\d+)\]", lambda m: " [%d]" % number[int(m.group(1))] if int(m.group(1)) in number else "",
                   str(answer.get("summary") or "").replace("```", ""))
    return out, about.strip()[:4000]


def _ask_google(words, country):
    body = {"textQuery": words, "languageCode": "en", "pageSize": MOST_PLACES}
    if re.fullmatch(r"[A-Za-z]{2}", str(country or "")):
        body["regionCode"] = str(country).upper()
    try:
        r = fx.requests.post(SEARCH_URL, json=body, timeout=TIMEOUT, allow_redirects=False,
                             headers={"X-Goog-Api-Key": _setting("GOOGLE_STICKS_MAP_KEY")})
        status, got = r.status_code, (r.json() if r.status_code == 200 else None)
    except Exception as e:  # noqa: BLE001 - whatever went wrong on the way, the Stick hears one plain line
        fx.log_error("places: no answer", type(e).__name__)
        raise PlacesError(NO_ANSWER) from None
    if status != 200 or not isinstance(got, dict):
        # Never the answer's text: it can name the key.
        fx.log_error("places: refused", "HTTP %s" % status)
        raise PlacesError(NO_ANSWER)
    return got


@_friendly
def places_search(query, country=None):
    """One search of a Stick. Google gets the words and the country, never who asked or for which business."""
    user = _signed_in()
    asked = stick_requester(user)
    if asked is None:
        raise PlacesError(NOT_A_STICK)
    if not _setting("GOOGLE_STICKS_MAP_KEY"):
        raise PlacesError(NOT_READY)
    words = re.sub(r"\s+", " ", str(query or "")).strip()
    if not words or len(words) > MOST_WORDS:
        raise PlacesError("Say what to look for and where, in a few words. Nothing was searched.")
    most = _most("GOOGLE_PLACES_DAY", DAY_SEARCHES)
    over = _count("search", most, _most("GOOGLE_PLACES_MONTH", MONTH_SEARCHES))
    if over:
        raise PlacesError(DAY_OVER % most if over == "day" else MONTH_OVER)
    places, about = places_of(_ask_google(words, country))
    out = {"status": "ok", "places": [{"name": p["name"], "link": p["link"]} for p in places], "about": ""}
    if not places:
        return out
    out["about"] = about
    if asked and _kept(DRAWS, parent=_name(asked)):
        out["card"] = _keep_card(words, places, _name(asked))
    return out


def _keep_card(words, places, asked):
    name, today = secrets.token_hex(8), str(fx.nowdate())
    fx.db.set_default("%s:%s" % (CARDS, name), json.dumps({"words": words, "places": places, "day": today, "who": asked}))
    return name


def _old(day):
    try:
        return (_dt.date.fromisoformat(str(fx.nowdate())) - _dt.date.fromisoformat(str(day))).days > KEPT_DAYS
    except ValueError:
        return True


def picture_url(places):
    """The signed address of Google's own map with the places on it, numbered as on the card; "" without the keys."""
    key, secret = _setting("GOOGLE_MAP_PICTURE_KEY"), _setting("GOOGLE_MAP_PICTURE_SECRET")
    points = [(i, p["at"]) for i, p in enumerate(places, 1) if p.get("at")]
    if not key or not secret or not points:
        return ""
    query = [("size", "640x320"), ("scale", "2"), ("language", "en")]
    if len({tuple(at) for _, at in points}) == 1:
        query.append(("zoom", "15"))
    query += [("markers", "color:0x1f6f5c|label:%d|%s,%s" % (i, at[0], at[1])) for i, at in points]
    path = PICTURE_PATH + "?" + urllib.parse.urlencode(query + [("key", key)])
    try:
        made = hmac.new(base64.urlsafe_b64decode(secret + "=" * (-len(secret) % 4)), path.encode(), hashlib.sha1).digest()
    except ValueError:
        return ""
    return PICTURE_HOST + path + "&signature=" + base64.urlsafe_b64encode(made).decode()


@_friendly
def places_card(card):
    """The card of one search, for the person in whose chat it stands."""
    user = _signed_in()
    if stick_requester(user) is not None:
        raise PlacesError("Only a person's app reads this.")
    held = _kept("%s:%s" % (CARDS, card)) if re.fullmatch(r"[0-9a-f]{16}", str(card or "")) else {}
    if not held or held.get("who") != _name(user) or _old(held.get("day")):
        raise PlacesError("These places are gone.")
    places = held.get("places") or []
    picture = picture_url(places)
    if picture and _count("picture", _most("GOOGLE_PLACES_PICTURES_DAY", DAY_PICTURES), _most("GOOGLE_PLACES_PICTURES_MONTH", MONTH_PICTURES)):
        picture = ""
    return {"status": "ok", "words": held.get("words") or "", "picture": picture,
            "places": [{k: p[k] for k in ("name", "link", "directions") if p.get(k)} for p in places]}


def places_forget():
    """Every day: cards past Google's two years go, in the business it runs for."""
    store, gone = fx._reg().store, 0
    for row in store.rows_of("DefaultValue"):
        key = str(row.get("defkey") or "")
        if key.startswith(CARDS + ":") and _old(_kept(key).get("day")):
            store.delete("DefaultValue", row["name"])
            gone += 1
    return gone


SCHEDULER_EVENTS = {"daily": ["places_forget"]}

# Imported last: importing sdk_cmds_v16 loads every SDK and plugin cmds.py.
from pulsar import sdk_cmds_v16 as sc  # noqa: E402

for _path, _fn, _params, _methods in [
    ("api.sticks.places.ready", places_ready, [], ("POST",)),
    ("api.sticks.places.search", places_search, [("query", _R), ("country", None)], ("POST",)),
    ("api.sticks.places.card", places_card, [("card", _R)], ("POST",)),
]:
    sc.fn(_path, _params, _fn, guest=False, methods=_methods)
