# Copyright (c) 2027 ROKCT INTELLIGENCE (PTY) LTD
# SPDX-License-Identifier: AGPL-3.0-only
"""Google Maps plugin on a stand-in for Google: who may search, the limits that hold the cost, what of the answer goes on, the
picture's address and when a card goes. No network and no real key. On the real server: agent cmds_tests/test_places.py."""

import base64
import contextlib
import hashlib
import hmac
import json
import os
import sys
import types
import unittest
import urllib.parse
from unittest import mock

ANN, BEN = "ann@example.test", "ben@example.test"
KEY = {"GOOGLE_STICKS_MAP_KEY": "made-up-search-key"}
PICTURE = {"GOOGLE_MAP_PICTURE_KEY": "made-up-picture-key", "GOOGLE_MAP_PICTURE_SECRET": "bWFkZS11cC1zZWNyZXQ="}


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class Store:
    def __init__(self):
        self.rows = {}  # business -> {name: value}

    def transaction(self):
        return contextlib.nullcontext()

    def here(self):
        return self.rows.setdefault(AT[-1], {})

    def rows_of(self, doctype):
        return [{"name": n, "defkey": n.split("::", 1)[1]} for n in self.here()]

    def delete(self, doctype, name):
        del self.here()[name]


AT = ["acme"]
STORE = Store()
ASKED = {"by": None}  # None: a person's own call


class DB:
    def get_default(self, key, parent="__default"):
        return STORE.here().get("%s::%s" % (parent, key))

    def set_default(self, key, value, parent="__default"):
        STORE.here()["%s::%s" % (parent, key)] = value


@contextlib.contextmanager
def use(key):
    AT.append(key)
    try:
        yield key
    finally:
        AT.pop()


DAY = {"now": "2027-01-04"}
LOGGED, SENT = [], []
FX = types.SimpleNamespace(session=types.SimpleNamespace(user=ANN), db=DB(), nowdate=lambda: DAY["now"],
                           log_error=lambda *a, **k: LOGGED.append(a), _reg=lambda: types.SimpleNamespace(store=STORE))
_pulsar = _stub("pulsar")
sys.modules["pulsar.sdk_fx_v16"] = FX
_pulsar.sdk_fx_v16 = FX
_pulsar.tenancy = _stub("pulsar.tenancy", use=use, enabled=lambda: True, PLATFORM="_platform")
_pulsar.connector_access = _stub("pulsar.connector_access", stick_requester=lambda user: ASKED["by"],
                                 kept_under=lambda person: "Administrator" if person == "boss@example.test" else person)
CALLS = {}
_pulsar.sdk_cmds_v16 = _stub("pulsar.sdk_cmds_v16", fn=lambda path, params, fn, **k: CALLS.update({path: k}))

import cmds as m  # noqa: E402


def place(name, lat=-23.9, lng=29.45, **more):
    url = "https://maps.google.com/?cid=" + name.replace(" ", "")
    return dict({"id": "x" + name, "attribution": {"title": name, "url": url}, "location": {"latitude": lat, "longitude": lng},
                 "googleMapsLinks": {"placeUrl": url, "directionsUrl": url + "&dir=1"}}, **more)


ANSWER = {"summary": "Two shops. Tyre World [0] opens early, Wheel Inn [1] is on Landdros Mare Street.",
          "places": [place("Tyre World"), place("Wheel Inn", -23.91, 29.46)], "contentToken": "secret-token"}


class Places(unittest.TestCase):
    def setUp(self):
        STORE.rows.clear()
        del LOGGED[:], SENT[:]
        DAY["now"], ASKED["by"], FX.session.user = "2027-01-04", None, ANN
        self.answer, self.status = ANSWER, 200
        FX.requests = types.SimpleNamespace(post=self.post)
        patch = mock.patch.dict(os.environ, KEY)
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, url, **kw):
        SENT.append((url, kw))
        if isinstance(self.answer, Exception):
            raise self.answer
        return types.SimpleNamespace(status_code=self.status, json=lambda: self.answer)

    def search(self, query="tyre shops in Polokwane", by=ANN, **kw):
        was, ASKED["by"] = ASKED["by"], by
        try:
            return m.places_search(query, **kw)
        finally:
            ASKED["by"] = was

    def drawn(self):
        """A search whose card the person's app can draw."""
        m.places_ready()
        return self.search()

    def test_the_calls_need_a_sign_in_and_are_writes(self):
        self.assertEqual({p: (k["guest"], k["methods"]) for p, k in CALLS.items()},
                         {"api.sticks.places." + n: (False, ("POST",)) for n in ("ready", "search", "card")})
        FX.session.user = "Guest"
        for got in (m.places_ready(), self.search(), m.places_card("a" * 16)):
            self.assertEqual(got, {"status": "error", "message": "Please sign in first."})
        self.assertEqual(SENT, [])

    def test_without_a_key_nothing_is_there_and_nothing_is_asked(self):
        with mock.patch.dict(os.environ, {"GOOGLE_STICKS_MAP_KEY": " "}):
            self.assertEqual(m.places_ready(), {"ready": False})
            self.assertEqual(self.search()["message"], m.NOT_READY)
        self.assertEqual((SENT, any(STORE.rows.values())), ([], False))

    def test_a_person_cannot_search_past_a_stick(self):
        self.assertEqual(m.places_search("tyre shops"), {"status": "error", "message": m.NOT_A_STICK})
        self.assertEqual(SENT, [])

    def test_google_gets_the_words_and_the_country_and_never_who_asked(self):
        self.search("  tyre\nshops in Polokwane ", country="za")
        (url, kw), = SENT
        self.assertEqual(url, "https://mapstools.googleapis.com/v1:searchText")
        self.assertEqual(kw["json"], {"textQuery": "tyre shops in Polokwane", "languageCode": "en", "pageSize": 5, "regionCode": "ZA"})
        self.assertEqual(kw["headers"], {"X-Goog-Api-Key": "made-up-search-key"})
        self.assertFalse(kw["allow_redirects"])
        self.assertNotIn("includeExtendedDetails", kw["json"])  # that one costs double
        self.assertNotIn("ann", json.dumps(kw))
        self.search(country="South Africa")
        self.assertNotIn("regionCode", SENT[1][1]["json"])

    def test_the_stick_gets_each_place_with_its_link_numbered_as_on_the_card(self):
        got = self.search()
        self.assertEqual(got["places"], [{"name": "Tyre World", "link": "https://maps.google.com/?cid=TyreWorld"},
                                         {"name": "Wheel Inn", "link": "https://maps.google.com/?cid=WheelInn"}])
        self.assertEqual(got["about"], "Two shops. Tyre World [1] opens early, Wheel Inn [2] is on Landdros Mare Street.")
        self.assertNotIn("secret-token", json.dumps(got))

    def test_a_place_that_cannot_be_credited_is_left_out_and_the_numbers_still_fit(self):
        bad = [place("No name", attribution={"title": " "}), place("Elsewhere", attribution={"title": "Elsewhere", "url": "https://evil.example"}, googleMapsLinks={"placeUrl": "https://maps.google.com.evil.example/x"}),
               place("Plain", attribution={"title": "Plain"}, googleMapsLinks={"placeUrl": "http://maps.google.com/x"}), "junk"]
        self.answer = {"summary": "First [0], then [1], last [4]. [9]", "places": bad + [place("Good `one`| [x]")]}
        got = self.search()
        self.assertEqual([p["name"] for p in got["places"]], ["Good one x"])
        self.assertEqual(got["about"], "First, then, last [1].")

    def test_nothing_found_makes_no_card(self):
        m.places_ready()
        self.answer = {"summary": "", "places": []}
        got = self.search()
        self.assertEqual(got, {"status": "ok", "places": [], "about": ""})

    def test_no_answer_is_said_and_never_guessed_and_the_key_is_not_logged(self):
        for answer, status in ((ANSWER, 403), (ANSWER, 302), ([], 200), (TimeoutError("made-up-search-key"), 200)):
            self.answer, self.status = answer, status
            self.assertEqual(self.search(), {"status": "error", "message": m.NO_ANSWER})
        self.assertNotIn("made-up-search-key", repr(LOGGED))

    def test_words_that_are_none_or_too_many_are_not_sent(self):
        for bad in ("", "  ", None, "x" * 201):
            self.assertEqual(self.search(bad)["status"], "error")
        self.assertEqual(SENT, [])

    def test_a_business_has_its_own_number_a_day_and_it_starts_again(self):
        with mock.patch.dict(os.environ, {"GOOGLE_PLACES_DAY": "2"}):
            self.assertEqual([self.search()["status"] for _ in range(3)], ["ok", "ok", "error"])
            self.assertEqual(self.search()["message"], m.DAY_OVER % 2)
            self.assertEqual(len(SENT), 2)
            with use("globex"):
                self.assertEqual(self.search()["status"], "ok")
            DAY["now"] = "2027-01-05"
            self.assertEqual(self.search()["status"], "ok")

    def test_all_businesses_together_have_an_end_each_month(self):
        with mock.patch.dict(os.environ, {"GOOGLE_PLACES_MONTH": "3"}), mock.patch.object(m, "_month", lambda: "2027-01"):
            self.assertEqual([self.search()["status"] for _ in range(2)], ["ok", "ok"])
            with use("globex"):
                self.assertEqual([self.search()["status"] for _ in range(2)], ["ok", "error"])
                self.assertEqual(self.search()["message"], m.MONTH_OVER)
                # A search that the month refused doesn't use up the business's day.
                self.assertEqual(json.loads(FX.db.get_default("sticks_places_search_day"))["used"], 1)
            self.assertEqual(len(SENT), 3)
            with mock.patch.object(m, "_month", lambda: "2027-02"):
                self.assertEqual(self.search()["status"], "ok")

    def test_the_limits_stay_under_what_google_gives_free(self):
        self.assertLess(m.MONTH_SEARCHES, 10000)
        self.assertLess(m.MONTH_PICTURES, 10000)
        for bad in ("lots", "", "-5"):
            with mock.patch.dict(os.environ, {"GOOGLE_PLACES_MONTH": bad}):
                self.assertLessEqual(m._most("GOOGLE_PLACES_MONTH", m.MONTH_SEARCHES), m.MONTH_SEARCHES)

    def test_a_card_only_for_a_person_whose_app_draws_it(self):
        self.assertNotIn("card", self.search())
        m.places_ready()
        self.assertRegex(self.search()["card"], "^[0-9a-f]{16}$")
        self.assertNotIn("card", self.search(by=BEN))
        self.assertNotIn("card", self.search(by=""))  # a Stick that works by itself
        ASKED["by"] = BEN
        m.places_ready()  # a Stick's own look says nothing of anybody's app
        self.assertNotIn("card", self.search(by=BEN))

    def test_the_card_opens_for_the_person_who_asked_alone(self):
        card = self.drawn()["card"]
        got = m.places_card(card)
        self.assertEqual((got["words"], got["picture"]), ("tyre shops in Polokwane", ""))
        self.assertEqual(got["places"][0], {"name": "Tyre World", "link": "https://maps.google.com/?cid=TyreWorld",
                                            "directions": "https://maps.google.com/?cid=TyreWorld&dir=1"})
        FX.session.user = BEN
        self.assertEqual(m.places_card(card)["status"], "error")
        FX.session.user, ASKED["by"] = ANN, ANN
        self.assertEqual(m.places_card(card)["status"], "error")  # a Stick has its answer already
        ASKED["by"] = None
        for bad in ("", None, "zz", "a" * 16, "../" + card):
            self.assertEqual(m.places_card(bad)["message"], "These places are gone.")
        with use("globex"):
            self.assertEqual(m.places_card(card)["status"], "error")

    def test_the_platforms_administrator_is_one_person_under_both_names(self):
        FX.session.user = "Administrator"
        m.places_ready()
        card = self.search(by="Boss@example.test".lower())["card"]
        self.assertEqual(m.places_card(card)["status"], "ok")

    def test_the_picture_goes_by_a_signed_address_at_google_with_the_other_key(self):
        card = self.drawn()["card"]
        with mock.patch.dict(os.environ, PICTURE):
            url = m.places_card(card)["picture"]
        parts = urllib.parse.urlsplit(url)
        q = urllib.parse.parse_qs(parts.query)
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ("https", "maps.googleapis.com", "/maps/api/staticmap"))
        self.assertEqual(q["markers"], ["color:0x1f6f5c|label:1|-23.9,29.45", "color:0x1f6f5c|label:2|-23.91,29.46"])
        self.assertEqual(q["key"], ["made-up-picture-key"])
        self.assertNotIn("made-up-search-key", url)
        self.assertNotIn("made-up-secret", url)
        self.assertTrue(url.endswith("&signature=" + q["signature"][0]))

    def test_the_signature_is_googles_own_way(self):
        # Google's worked example in "Use a digital signature" (Maps Static API), its path, secret and result.
        path = "/maps/api/geocode/json?address=New+York&client=clientID"
        made = hmac.new(base64.urlsafe_b64decode("vNIXE0xscrmjlyV-12Nj_BvUPaw="), path.encode(), hashlib.sha1).digest()
        self.assertEqual(base64.urlsafe_b64encode(made).decode(), "chaRF2hTJKOScPr-RQCEhZbSzIE=")

    def test_pictures_have_their_own_end_and_the_card_stays(self):
        card = self.drawn()["card"]
        with mock.patch.dict(os.environ, dict(PICTURE, GOOGLE_PLACES_PICTURES_DAY="1")):
            self.assertTrue(m.places_card(card)["picture"])
            got = m.places_card(card)
        self.assertEqual((got["status"], got["picture"], len(got["places"])), ("ok", "", 2))

    def test_cards_go_before_googles_two_years_are_over(self):
        card = self.drawn()["card"]
        self.assertEqual(m.places_forget(), 0)
        DAY["now"] = "2028-12-05"  # 701 days later
        self.assertEqual(m.places_card(card)["status"], "error")
        self.assertEqual(m.places_forget(), 1)
        self.assertLess(m.KEPT_DAYS, 730)
        self.assertEqual([k for k in STORE.here() if m.CARDS + ":" in k], [])
        self.assertEqual(m.SCHEDULER_EVENTS, {"daily": ["places_forget"]})


if __name__ == "__main__":
    unittest.main()
