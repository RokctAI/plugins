# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
# SPDX-License-Identifier: AGPL-3.0-only
"""Tenders plugin: matching, briefs, compliance gaps, owner-only writes and the answer flow. No network."""

import json
import sys
import types
import unittest


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


class _DB:
    def __init__(self):
        self.defaults = {}

    def get_default(self, key):
        return self.defaults.get(key)

    def set_default(self, key, value):
        self.defaults[key] = value

    def exists(self, *a):
        return False


FX = types.SimpleNamespace(
    conf={}, session=types.SimpleNamespace(user="owner@example.test"), db=_DB(),
    log_error=lambda *a, **k: None, get_traceback=lambda: "", nowdate=lambda: "2026-12-01",
)
STICK = {"user": None}
_pulsar = _stub("pulsar")
sys.modules["pulsar.sdk_fx_v16"] = FX
_pulsar.sdk_fx_v16 = FX
_pulsar.connector_access = _stub("pulsar.connector_access", stick_requester=lambda user: STICK["user"])
REGISTERED = []
_pulsar.sdk_cmds_v16 = _stub("pulsar.sdk_cmds_v16", fn=lambda path, *a, **k: REGISTERED.append((path, k)))

import cmds as m  # noqa: E402

ITEMS = [
    {"slug": "a", "title": "Tender Opportunity: Build a hall", "category": "Construction", "province": "Limpopo",
     "status": "ACTIVE", "closing_date": "2026-12-10", "is_there_a_briefing_session": "Yes",
     "is_it_compulsory": "Yes", "briefing_date_and_time": "2026-12-01 10:00", "briefing_venue": "Polokwane"},
    {"slug": "b", "title": "Tender Opportunity: Cleaning services", "category": "Services: General",
     "province": "Gauteng", "status": "ACTIVE", "closing_date": "See Documents"},
    {"slug": "c", "title": "Tender Opportunity: Road works", "category": "Construction", "province": "National",
     "status": "ACTIVE"},
    {"slug": "d", "title": "Tender Opportunity: Old", "category": "Construction", "province": "Limpopo",
     "status": "CLOSED"},
]


class Tenders(unittest.TestCase):
    def setUp(self):
        FX.db.defaults.clear()
        FX.session.user = "owner@example.test"
        STICK["user"] = None
        FX.conf.clear()
        FX.conf["opportunities_tenders_url"] = "https://feed.example.test/tenders.json"
        FX.requests = types.SimpleNamespace(get=lambda url, timeout: types.SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: ITEMS))

    def test_cmds_keep_their_names_and_writes_are_post(self):
        names = {p: k["methods"] for p, k in REGISTERED}
        self.assertEqual(set(names), {"api.sticks.tenders." + n for n in (
            "prefs_get", "prefs_set", "matches", "compliance_get", "compliance_set", "answer", "submitted")})
        for w in ("prefs_set", "compliance_set", "answer"):
            self.assertEqual(names["api.sticks.tenders." + w], ("POST",), w)
        self.assertTrue(all(not k["guest"] for _, k in REGISTERED))

    def test_filters_keep_national_and_drop_closed(self):
        got = [i["slug"] for i in m.matches(ITEMS, {"categories": ["construction"], "provinces": ["Limpopo"]})]
        self.assertEqual(got, ["a", "c"])

    def test_empty_prefs_match_all_open_and_skip_answered(self):
        self.assertEqual([i["slug"] for i in m.matches(ITEMS, {}, {"a": "decline"})], ["b", "c"])

    def test_keywords(self):
        self.assertEqual([i["slug"] for i in m.matches(ITEMS, {"keywords": ["cleaning"]})], ["b"])

    def test_brief_has_deadline_and_compulsory_briefing(self):
        b = m.project_brief(ITEMS[0])
        self.assertEqual(b["title"], "Build a hall")
        self.assertEqual(b["deadline"], "2026-12-10")
        self.assertEqual(b["tasks"][0]["title"], "Attend compulsory briefing")
        self.assertIsNone(m.project_brief(ITEMS[1])["deadline"])

    def test_choices_most_used_first_without_national(self):
        got = m.choices(ITEMS)
        self.assertEqual(got["categories"], ["Construction", "Services: General"])
        self.assertEqual(got["provinces"], ["Gauteng", "Limpopo"])

    def test_compliance_gaps(self):
        profile = m._clean_compliance({"tax_clearance": {"held": True, "expires": "2026-12-05"},
                                       "csd": {"held": True}, "bbbee": {"held": True, "expires": "2026-11-01"}})
        gaps = m.compliance_gaps(ITEMS[0], profile, "2026-12-01")
        self.assertIn("No CIDB grading on file", gaps)
        self.assertTrue(any("before the closing date" in g for g in gaps))
        self.assertTrue(any("expired on 2026-11-01" in g for g in gaps))
        self.assertFalse(any("CIDB" in g for g in m.compliance_gaps(ITEMS[1], profile, "2026-12-01")))

    def test_project_docs_from_brief(self):
        project, tasks = m.project_docs(m.project_brief(ITEMS[0]))
        self.assertEqual(project["expected_end_date"], "2026-12-10")
        self.assertEqual(tasks[0]["exp_end_date"], "2026-12-01")
        self.assertEqual(tasks[0]["description"], "Polokwane")

    def test_a_stick_cannot_set_prefs_or_documents(self):
        STICK["user"] = "stick-1"
        self.assertEqual(m.tender_prefs_set(categories=["Construction"])["status"], "error")
        self.assertEqual(m.tender_compliance_set(documents={})["status"], "error")
        self.assertNotIn("sticks_tender_prefs", FX.db.defaults)

    def test_signed_out_is_refused(self):
        FX.session.user = "Guest"
        self.assertEqual(m.tender_matches()["status"], "error")

    def test_matches_need_prefs_then_list(self):
        self.assertEqual(m.tender_matches()["message"], "Choose what to look for first.")
        m.tender_prefs_set(categories="Construction")
        got = m.tender_matches()
        self.assertEqual([i["slug"] for i in got["matches"]], ["a", "c"])
        self.assertIn("compliance_gaps", got["matches"][0])

    def test_accept_once_then_submitted(self):
        out = m.tender_answer("a", "accept")
        self.assertEqual(out["status"], "accepted")
        self.assertEqual(out["project"]["deadline"], "2026-12-10")
        self.assertEqual(m.tender_answer("a", "decline")["status"], "already")
        with self.assertRaises(m.TenderError):
            m.tender_submitted("b", "REF1")
        self.assertEqual(m.tender_submitted("a", "REF1")["submission"]["reference"], "REF1")
        self.assertEqual(m.tender_submitted("a", "REF2")["status"], "already")
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_answers"]), {"a": "accept"})

    def test_feed_defaults_to_public_registry(self):
        FX.conf.clear()
        seen = []
        FX.requests = types.SimpleNamespace(get=lambda url, timeout: seen.append(url) or types.SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: ITEMS))
        got = m.tender_prefs_get()
        self.assertEqual(seen, [m.FEED_URL % "tender"])
        self.assertIn("Construction", got["choices"]["categories"])


if __name__ == "__main__":
    unittest.main()


class GrantCategoryTest(unittest.TestCase):
    def test_general_grants_get_a_topic_from_their_words(self):
        g = m._with_category({"title": "Accelerator for agritech startups", "category": "General"})
        self.assertEqual(g["category"], "Agriculture & food")
        self.assertEqual(m._with_category({"title": "Film fund", "category": ""})["category"], "Arts, media & culture")
        self.assertEqual(m._with_category({"title": "Partnership call", "category": "General"})["category"], "Other")

    def test_real_categories_are_kept(self):
        self.assertEqual(m._with_category({"title": "Water", "category": "Construction"})["category"], "Construction")
