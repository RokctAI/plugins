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
    wall_now=lambda: __import__("datetime").datetime(2026, 12, 1, 9),
)
STICK = {"user": None}
_pulsar = _stub("pulsar")
sys.modules["pulsar.sdk_fx_v16"] = FX
_pulsar.sdk_fx_v16 = FX
_pulsar.connector_access = _stub("pulsar.connector_access", stick_requester=lambda user: STICK["user"])


class _Refused(Exception):
    pass


SPACES = {"mine": {}, "other": {}}  # the businesses the signed-in person manages; "locked" is not one of them
_HOME = FX.db.defaults


@__import__("contextlib").contextmanager
def _entered(space, write=False):
    if not space:  # no space: the business signed in at, and none at the platform address (core space_calls.check)
        if SPACES.get("at_platform"):
            raise _Refused("Pick a business first.")
        yield None
        return
    if space not in SPACES:
        raise _Refused("You do not manage that space.")
    if write and space == "other" and SPACES.get("read_only"):
        raise _Refused("That space is read only for now.")
    FX.db.defaults = SPACES[space]  # each business's own rows
    try:
        yield space
    finally:
        FX.db.defaults = _HOME


_pulsar.space_calls = _stub("pulsar.space_calls", entered=_entered, SpaceRefused=_Refused)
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
            "prefs_get", "prefs_set", "matches", "compliance_get", "compliance_set", "compliance_upload", "answer", "submitted", "result",
            "plan", "open_project", "briefings", "my_briefings", "briefing_send", "briefing_words", "briefings_heard",
            "equity_get", "equity_set", "equity_check", "equity_shown", "equity_answer", "unplanned",
            "files", "business", "paper", "reminders", "market", "keep", "kept")})
        for w in ("prefs_set", "result", "compliance_set", "compliance_upload", "answer", "plan", "open_project", "files", "briefings", "reminders", "briefing_send", "briefing_words",
                  "briefings_heard", "keep", "equity_set", "equity_check", "equity_shown", "equity_answer"):
            self.assertEqual(names["api.sticks.tenders." + w], ("POST",), w)
        self.assertTrue(all(not k["guest"] for _, k in REGISTERED))
        named = {p for p, k in REGISTERED if k.get("spaces")}  # answer at the platform address, for a picked business
        self.assertEqual(named, {"api.sticks.tenders." + n for n in (
            "prefs_get", "prefs_set", "compliance_get", "compliance_set", "compliance_upload", "result", "equity_get", "equity_set")})

    def test_filters_keep_national_and_drop_closed(self):
        got = [i["slug"] for i in m.matches(ITEMS, {"categories": ["construction"], "provinces": ["Limpopo"]})]
        self.assertEqual(got, ["a", "c"])

    def test_each_space_keeps_its_own_picks(self):
        for v in SPACES.values():
            v.clear()
        got = m.tender_prefs_set(categories=["Construction"], space="other")
        self.assertEqual((got["status"], got["space"]), ("saved", "other"))
        m.tender_prefs_set(provinces=["Gauteng"])
        self.assertEqual(m.tender_prefs_get(space="other")["prefs"]["categories"], ["Construction"])
        self.assertEqual(m.tender_prefs_get()["prefs"]["provinces"], ["Gauteng"])
        self.assertNotIn("space", m.tender_prefs_get())
        self.assertNotIn("sticks_tender_prefs", SPACES["mine"])
        self.assertEqual(json.loads(SPACES["other"]["sticks_tender_prefs"])["categories"], ["Construction"])
        self.assertIs(FX.db.defaults, _HOME)  # back in the signed-in business afterwards

    def test_a_space_the_person_does_not_manage_is_refused(self):
        got = m.tender_prefs_set(categories=["Construction"], space="locked")
        self.assertEqual(got, {"status": "error", "message": "You do not manage that space."})
        self.assertEqual(m.tender_prefs_get(space="locked")["status"], "error")
        SPACES["read_only"] = True
        try:
            self.assertEqual(m.tender_prefs_set(categories=["X"], space="other")["status"], "error")
        finally:
            del SPACES["read_only"]
        self.assertIs(FX.db.defaults, _HOME)

    def test_at_the_platform_address_a_setting_needs_a_business(self):
        # Ray 2026-12-28: "Tenders still can't be set per business". The platform administrator signs in at the
        # platform address, where no business is current: a setting without a space is refused, never kept in the
        # platform's own rows that no business's Stick reads.
        for v in SPACES.values():
            v.clear()
        SPACES["at_platform"] = True
        try:
            got = m.tender_prefs_set(categories=["Construction"])
            self.assertEqual(got, {"status": "error", "message": "Pick a business first."})
            self.assertEqual(m.tender_prefs_get()["status"], "error")
            self.assertEqual(m.tender_compliance_get()["status"], "error")
            self.assertEqual(m.tender_compliance_set({"bbbee": {"held": True}})["status"], "error")
            self.assertNotIn("sticks_tender_prefs", FX.db.defaults)
            self.assertNotIn("sticks_tender_compliance", FX.db.defaults)
            # Naming the business works as before.
            self.assertEqual(m.tender_prefs_set(categories=["Construction"], space="other")["status"], "saved")
            self.assertEqual(m.tender_prefs_get(space="other")["prefs"]["categories"], ["Construction"])
        finally:
            del SPACES["at_platform"]
        self.assertIs(FX.db.defaults, _HOME)

    def test_a_stick_cannot_set_prefs_in_any_space(self):
        STICK["user"] = "owner@example.test"
        self.assertEqual(m.tender_prefs_set(categories=["Construction"], space="other")["status"], "error")

    def test_empty_prefs_match_all_open_and_skip_answered(self):
        self.assertEqual([i["slug"] for i in m.matches(ITEMS, {}, {"a": "decline"})], ["b", "c"])

    def test_keywords(self):
        self.assertEqual([i["slug"] for i in m.matches(ITEMS, {"keywords": ["cleaning"]})], ["b"])

    # Claude Duet, 2026-12-28: most titles are only a reference number, and what a tender is for stands in its
    # description; on that day's list eight telecoms words found 1 tender in the titles. Shaped like real list rows.
    WORDY = [
        {"slug": "fibre", "title": "Tender Opportunity: GT/GDE/045/2026", "status": "ACTIVE", "province": "Gauteng",
         "description": "Supply, Installation and Support of Enterprise Network Switching, Structured Cabling And Fibre"},
        {"slug": "xray", "title": "Tender Opportunity: RT-281", "status": "ACTIVE", "province": "National",
         "description": "Supply and delivery of radiographic materials and consumables to the state"},
        {"slug": "course", "title": "Tender Opportunity: RFQ 12/2026", "status": "ACTIVE", "province": "Limpopo",
         "description": "Executive Masterclasses for a period of 24 months", "about": "Training in a district office"},
        {"slug": "radios", "title": "Tender Opportunity: B-55", "status": "ACTIVE", "province": "Limpopo",
         "about": "Two-way radios for the traffic department"},
    ]

    def test_words_are_read_in_the_description_too(self):
        self.assertEqual([i["slug"] for i in m.matches(self.WORDY, {"keywords": ["fibre"]})], ["fibre"])
        self.assertEqual([i["slug"] for i in m.matches(self.WORDY, {"keywords": ["structured cabling"]})], ["fibre"])

    def test_words_are_whole_words_with_a_plural(self):
        got = lambda *w: [i["slug"] for i in m.matches(self.WORDY, {"keywords": list(w)})]
        self.assertEqual(got("radio"), ["radios"])  # not "radiographic"
        self.assertEqual(got("mast", "ict"), [])  # not "Masterclasses", not "district"
        self.assertEqual(got("Masterclass"), ["course"])

    def test_among_follows_the_same_word_rule(self):
        m.tender_prefs_set(keywords=["radio"])
        old, m._feed = m._feed, lambda kind: [dict(i, closing_date="2099-03-01") for i in self.WORDY]
        try:
            got = m.tender_matches(among=["radios", "xray"])
        finally:
            m._feed = old
        self.assertEqual(([i["slug"] for i in got["fit"]], got["unfit"]), (["radios"], ["xray"]))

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

    def test_platform_tasks_are_the_briefing_and_documents_to_get_ready(self):
        profile = m._clean_compliance({"tax_clearance": {"held": True, "expires": "2026-12-05", "file_id": "f1"},
                                       "csd": {"held": True, "file_id": "f2"},
                                       "bbbee": {"held": True, "expires": "2027-06-01"}})
        b = m.project_brief(ITEMS[0], profile, "2026-12-01")
        titles = [t["title"] for t in b["tasks"]]
        self.assertEqual(titles, ["Attend compulsory briefing", "Get Tax clearance (SARS tax compliance PIN) ready",
                                  "Get B-BBEE certificate or affidavit ready", "Get CIDB grading ready"])
        why = {t["document"]: t["where"] for t in b["tasks"][1:]}
        self.assertIn("before the closing date", why["tax_clearance"])
        self.assertIn("No copy uploaded", why["bbbee"])
        self.assertEqual(why["cidb"], "Not on file yet.")
        self.assertEqual({t["when"] for t in b["tasks"][1:]}, {"2026-12-03"})  # a week before the 10th
        self.assertFalse(any("Check compliance" in t or "submit the pack" in t for t in titles))

    def test_document_tasks_skip_cidb_off_construction_and_fall_back_to_the_deadline(self):
        tasks = m.document_tasks(ITEMS[1], m._clean_compliance({}), "2026-12-01", "2026-12-05")
        self.assertEqual([t["document"] for t in tasks], ["tax_clearance", "csd", "bbbee"])
        self.assertEqual({t["when"] for t in tasks}, {"2026-12-05"})
        self.assertIsNone(m.document_tasks(ITEMS[1], {}, "2026-12-01")[0]["when"])

    def test_a_grant_gets_no_tender_papers(self):
        # Ray 2026-12-19: a grant's project listed tax clearance, CSD and B-BBEE, "what is needed for tenders".
        grant = {"slug": "g", "title": "Grant Opportunity: Research partnership", "deadline": "2026-12-17",
                 "category": "General", "applying_link": "https://grants.example.test/call"}
        b = m.project_brief(grant, m._clean_compliance({}), "2026-12-01", "grant")
        self.assertEqual((b["title"], b["deadline"], b["tasks"]), ("Research partnership", "2026-12-17", []))
        self.assertEqual(m.compliance_gaps(grant, m._clean_compliance({}), "2026-12-01", "grant"), [])
        self.assertTrue(m.compliance_gaps(ITEMS[1], m._clean_compliance({}), "2026-12-01"))  # a tender still has them

    def test_grant_projects_lose_their_tender_paper_tasks_once(self):
        FX.db.defaults["sticks_grant_projects"] = json.dumps({"g": "PROJ-1", "h": None})
        tasks = [{"name": "T1", "project": "PROJ-1", "subject": "Get CSD registration ready", "status": "Open"},
                 {"name": "T2", "project": "PROJ-1", "subject": "Get CSD registration ready", "status": "Working"},
                 {"name": "T3", "project": "PROJ-1", "subject": "Write the application", "status": "Open"},
                 {"name": "T4", "project": "PROJ-9", "subject": "Get CSD registration ready", "status": "Open"}]

        def get_all(doctype, filters=None, **_):
            f = filters or {}
            return [{"name": t["name"]} for t in tasks if t["project"] in f["project"][1] and t["subject"] in f["subject"][1]
                    and t["status"] == f["status"]]

        def set_value(doctype, name, field, value):
            next(t for t in tasks if t["name"] == name)[field] = value
        old = (FX.db.exists, getattr(FX, "get_all", None), getattr(FX.db, "set_value", None))
        FX.db.exists = lambda doctype, name=None: doctype == "DocType" and name == "Task"
        FX.get_all, FX.db.set_value = get_all, set_value
        self.addCleanup(lambda: (setattr(FX.db, "exists", old[0]), setattr(FX, "get_all", old[1]),
                                 setattr(FX.db, "set_value", old[2])))
        self.assertEqual(m._tidy_grant_projects(), 1)
        self.assertEqual([t["status"] for t in tasks], ["Cancelled", "Working", "Open", "Open"])
        tasks[1]["status"] = "Open"
        self.assertEqual(m._tidy_grant_projects(), 0)  # once per business
        self.assertEqual(tasks[1]["status"], "Open")

    def test_a_document_task_becomes_a_task_with_its_reason(self):
        b = m.project_brief(ITEMS[1], m._clean_compliance({}), "2026-12-01")
        _project, tasks = m.project_docs(b)
        self.assertEqual(tasks[0]["description"], "Not on file yet.")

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

    # Ray 2027-01-01: "when tender is not closed yet but its compulsary briefing is passed, it should not be offered".
    def _hall_with(self, **briefing):
        m.tender_prefs_set(categories=["Construction"])
        hall = dict(self.AMONG[0], is_there_a_briefing_session="Yes", is_it_compulsory="Yes", **briefing)
        old, m._feed = m._feed, lambda kind: [dict(hall)]
        try:
            new, card = m.tender_matches(), m.tender_matches(among=["hall"])
        finally:
            m._feed = old
        offered = [i["slug"] for i in new["matches"]]
        self.assertEqual([i["slug"] for i in card["fit"]], offered)  # a card in Asks goes by the same rule as a new find
        self.assertEqual(card["unfit"], [] if offered else ["hall"])
        return bool(offered)

    def test_a_tender_whose_compulsory_briefing_is_over_is_not_offered_and_its_open_card_goes(self):
        # It is Tuesday 1 December, 09:00 on the business's wall.
        for over in ("2026-11-30 10:00", "2026-12-01 08:30", "2026-12-01 09:00", "2026-12-01T08:30:00", "2026-11-30", "2026-11-30 00:00"):
            self.assertFalse(self._hall_with(briefing_date_and_time=over), over)
        for ahead in ("2026-12-01 09:30", "2026-12-02 08:00", "2026-12-01", "2026-12-01 00:00"):  # a day alone lasts all day
            self.assertTrue(self._hall_with(briefing_date_and_time=ahead), ahead)

    def test_a_briefing_with_no_date_an_optional_one_or_none_hides_no_tender(self):
        for unknown in ("N/A", "", None, "0001-01-01 00:00", "0001-01-01", "See Documents", "2026-13-40 10:00"):
            self.assertTrue(self._hall_with(briefing_date_and_time=unknown), unknown)
        past = {"briefing_date_and_time": "2026-11-30 10:00"}
        for other in ({"is_it_compulsory": "No"}, {"is_it_compulsory": None}, {"is_there_a_briefing_session": "No"}):
            self.assertFalse(m.briefing_missed({"is_there_a_briefing_session": "Yes", "is_it_compulsory": "Yes", **past, **other}, FX.wall_now()), other)
        self.assertFalse(m.briefing_missed({"title": "no such fields"}, FX.wall_now()))

    def test_an_accepted_tender_keeps_its_project_after_the_briefing(self):
        item = dict(self.AMONG[0], is_there_a_briefing_session="Yes", is_it_compulsory="Yes", briefing_date_and_time="2026-11-30 10:00")
        FX.db.defaults["sticks_tender_answers"] = json.dumps({"hall": "accept"})
        m.tender_prefs_set(categories=["Construction"])
        old, m._feed = m._feed, lambda kind: [dict(item)]
        try:
            self.assertEqual(m.tender_matches(among=["hall"]), {"kind": "tender", "fit": [], "unfit": []})  # in neither list: left alone
            self.assertNotEqual(m.tender_open_project("hall")["status"], "error")
        finally:
            m._feed = old

    # Ray 2026-12-28: "Il need the app now as now il get flooded with tenders for one business". The engine asks which
    # open cards still fit the picks, and takes the others off the Asks list.
    AMONG = [
        {"slug": "hall", "title": "Tender Opportunity: Build a hall", "category": "Construction", "province": "Limpopo",
         "status": "ACTIVE", "closing_date": "2099-03-01"},
        {"slug": "clean", "title": "Tender Opportunity: Cleaning services", "category": "Services: General",
         "province": "Gauteng", "status": "ACTIVE", "closing_date": "2099-03-01"},
        {"slug": "shut", "title": "Tender Opportunity: Old", "category": "Services: General", "province": "Gauteng",
         "status": "CLOSED", "closing_date": "2099-03-01"},
        {"slug": "said", "title": "Tender Opportunity: Fence", "category": "Services: General", "province": "Gauteng",
         "status": "ACTIVE", "closing_date": "2099-03-01"},
        {"slug": "late", "title": "Tender Opportunity: Paint", "category": "Services: General", "province": "Gauteng",
         "status": "ACTIVE", "closing_date": "2099-03-01"},
    ]

    def _among(self, among):
        old, m._feed = m._feed, lambda kind: [dict(i) for i in self.AMONG]
        try:
            return m.tender_matches(among=among)
        finally:
            m._feed = old

    def test_among_names_the_open_cards_that_the_picks_now_leave_out(self):
        m.tender_prefs_set(categories=["Construction"])
        FX.db.defaults["sticks_tender_answers"] = json.dumps({"said": "decline"})
        got = self._among(["hall", "clean", "shut", "said", "gone"])
        self.assertEqual([i["slug"] for i in got["fit"]], ["hall"])
        self.assertIn("compliance_gaps", got["fit"][0])
        # Only what the picks leave out: a closed, answered or vanished find is in neither list.
        self.assertEqual(got["unfit"], ["clean"])
        self.assertNotIn("matches", got)

    # Ray 2026-12-28: "I picked province then removed so they now coming unrestricted". Every group empty is nothing
    # picked; the whole country only when somebody chooses it.
    def test_every_group_empty_is_nothing_picked(self):
        m.tender_prefs_set(provinces=["Limpopo"])
        got = m.tender_prefs_set(provinces=[])
        self.assertEqual((got["prefs"], got["off"]), ({}, False))
        self.assertEqual(m.tender_matches()["message"], "Choose what to look for first.")
        self.assertEqual(m.tender_prefs_get()["prefs"], {})  # the app shows "Choose", as for nothing saved

    def test_picks_saved_empty_before_the_rule_bring_nothing(self):
        FX.db.defaults["sticks_tender_prefs"] = json.dumps({"categories": [], "provinces": [], "keywords": []})
        self.assertEqual(m.tender_matches()["matches"], [])
        self.assertEqual(self._among(["hall"])["unfit"], ["hall"])

    def test_everything_only_when_chosen_and_a_pick_drops_it(self):
        got = m.tender_prefs_set(everything=True)
        self.assertEqual(got["prefs"], {"categories": [], "provinces": [], "keywords": [], "everything": True})
        self.assertEqual({i["slug"] for i in m.tender_matches()["matches"]}, {"a", "b", "c"})
        got = m.tender_prefs_set(categories=["Construction"], everything=True)
        self.assertNotIn("everything", got["prefs"])

    def test_off_keeps_the_picks_and_stops_every_card(self):
        m.tender_prefs_set(categories=["Construction"])
        got = m.tender_prefs_set(off=True)
        self.assertEqual((got["off"], got["prefs"]["categories"]), (True, ["Construction"]))
        self.assertEqual(m.tender_matches()["matches"], [])
        self.assertEqual(self._among(["hall", "clean"]), {"kind": "tender", "fit": [], "unfit": ["hall", "clean"]})
        # Picks saved while off stay off; on again brings the picks back.
        m.tender_prefs_set(categories=["Construction", "Services: General"])
        self.assertTrue(m.tender_prefs_get()["off"])
        got = m.tender_prefs_set(off=False)
        self.assertEqual((got["off"], got["prefs"]["categories"]), (False, ["Construction", "Services: General"]))
        self.assertEqual([i["slug"] for i in self._among(["hall", "clean"])["fit"]], ["hall", "clean"])

    def test_off_is_per_business_and_kind(self):
        for v in SPACES.values():
            v.clear()
        m.tender_prefs_set(categories=["Construction"], space="other")
        m.tender_prefs_set(categories=["Construction"])
        m.tender_prefs_set(off=True, space="other")
        self.assertTrue(m.tender_prefs_get(space="other")["off"])
        self.assertFalse(m.tender_prefs_get()["off"])
        self.assertFalse(m.tender_prefs_get("grant")["off"])
        self.assertTrue(m.tender_matches()["matches"])

    def test_a_stick_cannot_switch_it_off(self):
        STICK["user"] = "stick-1"
        self.assertEqual(m.tender_prefs_set(off=True)["status"], "error")

    def test_among_widened_picks_fit_again(self):
        m.tender_prefs_set(categories=["Construction"])
        self.assertEqual(self._among(["clean"])["unfit"], ["clean"])
        m.tender_prefs_set(categories=["Construction", "Services: General"])
        got = self._among(["clean"])
        self.assertEqual(([i["slug"] for i in got["fit"]], got["unfit"]), (["clean"], []))

    def test_among_with_no_picks_saved_nothing_fits(self):
        self.assertEqual(self._among(["hall"]), {"kind": "tender", "fit": [], "unfit": ["hall"]})

    def test_among_nothing_named_reads_no_list(self):
        def boom(kind):
            raise AssertionError("the list was read")
        old, m._feed = m._feed, boom
        try:
            self.assertEqual(m.tender_matches(among=[]), {"kind": "tender", "fit": [], "unfit": []})
        finally:
            m._feed = old

    def test_among_reads_the_picks_of_its_own_business_only(self):
        for v in SPACES.values():
            v.clear()
        m.tender_prefs_set(categories=["Construction"], space="other")  # another business picks only Construction
        m.tender_prefs_set(categories=["Services: General"])  # this one picks cleaning
        got = self._among(["hall", "clean"])
        self.assertEqual(([i["slug"] for i in got["fit"]], got["unfit"]), (["clean"], ["hall"]))

    def test_among_when_the_list_fails_says_neither(self):
        m.tender_prefs_set(categories=["Construction"])

        def down(kind):
            raise RuntimeError("feed down")
        old, m._feed = m._feed, down
        try:
            got = m.tender_matches(among=["hall"])
        finally:
            m._feed = old
        self.assertEqual(got["status"], "error")
        self.assertNotIn("unfit", got)

    def test_ranked_drops_too_soon_and_marks_urgent(self):
        items = [{"slug": "late", "closing_date": "2026-12-30", "category": "x"},
                 {"slug": "soon", "closing_date": "2026-12-02", "category": "x"},
                 {"slug": "urgent", "closing_date": "2026-12-06", "category": "x"},
                 {"slug": "nodate", "closing_date": "See Documents", "category": "x"}]
        got = m.ranked(items, {}, "2026-12-01")
        self.assertEqual([i["slug"] for i in got], ["urgent", "late", "nodate"])
        self.assertTrue(got[0]["urgent"])
        self.assertFalse(got[1]["urgent"])

    def test_declines_sink_a_category(self):
        items = [{"slug": "a", "closing_date": "2026-12-10", "category": "Cleaning"},
                 {"slug": "b", "closing_date": "2026-12-20", "category": "Construction"}]
        got = m.ranked(items, {"cleaning": {"decline": 2}}, "2026-12-01")
        self.assertEqual([i["slug"] for i in got], ["b", "a"])

    def test_decline_is_recorded_as_feedback(self):
        m.tender_answer("b", "decline")
        fb = json.loads(FX.db.defaults["sticks_tender_feedback"])
        self.assertEqual(sum(v.get("decline", 0) for v in fb.values()), 1)

    def test_a_declined_tender_number_never_comes_back(self):
        feed = [{"slug": "x1", "tender_number": "RFQ-9", "category": "Construction", "closing_date": "2026-12-20"},
                {"slug": "x2", "tender_number": "rfq-9", "category": "Construction", "closing_date": "2026-12-28"}]
        old, m._feed = m._feed, lambda kind: feed
        try:
            m.tender_prefs_set(categories="Construction")
            m.tender_answer("x1", "decline")
            self.assertEqual(m.tender_matches()["matches"], [])
        finally:
            m._feed = old

    def test_a_letter_about_a_tender_is_no_find(self):
        """Titles and first lines from the list itself (agent queue items 824 and 921)."""
        about = "Supply of smart meters"
        letters = [("MWP2473DX regret letter", about), ("RegretE1699NTCSAMPR", about), ("E1652GXGPLET-cancellation", about),
                   ("MWP2525DX Cancel", about), ("E3686CXMWPEALCANCELATION", about), ("10-2026 Award", about), ("E3100DXMWP-Award", about),
                   ("E3018DXGOU- Letter to Extend Validity Period of Te", about), ("E2537GXMPARN - Bidders list", about),
                   ("E2778DXGOUBidderslist", about), ("NAMES OF BIDDERS E2147GCMWP", about), ("11-2026 Bids Received Register", about),
                   ("E3749GXMPTUT Names", about), ("04 05 06-2026", "Notice of Awards: RFP04-2026 Re-gravelling of roads"),
                   ("E3741GXMPDUVP", "PUBLICATION OF NAMES: mobile crane services"), ("E1336GXMPMAT-RRL", "Regret Letter - boiler valves"),
                   ("MWP1237GX-R-C", "Cancellation of tender MWP 1237GX-R"), ("E2126TSSERI ext", "Tender validity extension for bushings")]
        open_ones = [("Re-Advert CD24/2026", about), ("RFT111/11/2025/26 ERRATUM", about), ("LDPWRI-ICT/20692 ADDENDEM", about),
                     ("EPMLM/8/3/549 Closing Extension", about), ("RFQ 7 Printing of award certificates", "Printing of award certificates"),
                     ("RFQ25 Supply of tools (pdf)", "RFQ25 Supply of tools (pdf)"), ("E1234GX", "Collection of names badges and tags")]
        feed = [{"slug": "%s%d" % (sort, n), "title": "Tender Opportunity: " + title, "about": words, "tender_number": "N%s%d" % (sort, n),
                 "category": "Construction", "closing_date": "2026-12-20", "status": "ACTIVE"}
                for sort, rows in (("letter", letters), ("open", open_ones)) for n, (title, words) in enumerate(rows)]
        old, m._feed = (m._feed, m._our_country), lambda kind: feed
        m._our_country = lambda: "ZA"
        try:
            m.tender_prefs_set(categories="Construction")
            got = m.tender_matches()
            self.assertEqual(sorted(i["slug"] for i in got["matches"]), ["open%d" % n for n in range(len(open_ones))])
            self.assertEqual(got["more"], 0)
            # a grant with such a word in its name is still a grant
            m.tender_prefs_set(kind="grant", categories="Construction")
            self.assertEqual(len(m.tender_matches("grant")["matches"]) + m.tender_matches("grant")["more"], len(feed))
        finally:
            m._feed, m._our_country = old

    # Rows of the public list as they stood on 2026-12-26: (what the grant is, its funder, its page, for a business here).
    GRANTS = (
        ("InovIA: Vouchers for Innovation Program (Portugal)", "FCT", "https://www.fct.pt/financiamento/", "no"),
        ("CFAs: FinGlobe Open Challenge Programme 3.0 for Indian Startups", "Sayuj", "https://sayuj.net/contest-detail", "no"),
        ("Apply for Dubbing High-Quality Foreign Children\u2019s Films", "Nederlands Filmfonds", "https://www.filmfonds.nl/subsidies/", "unclear"),
        ("Broadband Expansion", "FFG", "https://www.ffg.at/Breitband2030/", "unclear"),
        ("Call for Defence Electronics Manufacturing Support", "European Commission", "https://ec.europa.eu/info/", "unclear"),
        ("Call for Expression of Interest for Tech-Savvy SMEs", "Mantra", "https://mantra-project.eu/", "unclear"),
        ("Expanding into International Markets (Canada)", "Government of Canada", "https://agriculture.canada.ca/en", "no"),
        ("Energy Transition Challenge Fund \u2013 Nigeria: Commercial Window", "AECF (Africa Enterprise Challenge Fund)", "https://www.aecfafrica.org/", "no"),
        ("West African Food Fund", "Trust", "https://trust.org/", "no"),
        ("Relief for shops in South Sudan", "Trust", "https://trust.org/", "no"),
        ("Women\u2019s Health Innovation Challenge (South Africa)", "Unspecified", "https://fund.org/", "yes"),
        ("Pan-African Incubation Programme for AgriTech Startups", "United Nations", "https://www.undp.org/ghana/press-releases/", "yes"),
        ("U.S.-Africa Strategic Investment Program", "Grants.gov", "https://www.grants.gov/", "yes"),
        ("Small Business Fund for the SADC region", "Unspecified", "https://fund.org/", "yes"),
        ("Call for CreativeTech Startups to join Timbuktoo Launchpad", "United Nations", "https://www.undp.org/south-africa/press-releases/x", "yes"),
        ("Women in Business Fund", "Trust", "https://www.trust.co.za/apply", "yes"),
        ("Fintech prize, open to founders worldwide", "Trust", "https://trust.org/", "yes"),
        ("Ventures Growth Funding for Start-ups", "German Corporation for International Cooperation", "https://www.developpp.de/", "unclear"),
        ("Contact us about the Start Path Fintech Program", "Mastercard", "https://www.mastercard.com/global/en/", "unclear"),
        ("Fast-Track To Impact Programme", "ProVeg Incubator", "https://proveg.io/incubator/", "unclear"),
    )

    def _grants(self, country="South Africa"):
        feed = [{"slug": "2026-12-31_%d" % n, "title": "Grant Opportunity: " + t, "organization": o, "applying_link": link, "deadline": "2026-12-31",
                 "category": "General", "source": "https://list.example.test/grant/x"} for n, (t, o, link, _w) in enumerate(self.GRANTS)]
        feed.append({"slug": "q", "title": "Grant Opportunity: How do I find grants for women entrepreneurs?", "deadline": "Ongoing", "source": "N/A"})
        feed.append({"slug": "p", "title": "Grant Opportunity: Wellness at Work: Employee Wellness Program Proposal", "deadline": "Ongoing",
                     "source": "https://list.example.test/sample-proposals/wellness/"})
        old = (m._feed, m._company, getattr(FX.db, "get_value", None))
        m._feed, m._company = (lambda kind: feed), (lambda: "Ours")
        FX.db.get_value = lambda doctype, name, field: country if (doctype, name, field) == ("Company", "Ours", "country") else None
        try:
            m.tender_prefs_set(kind="grant", everything=True)  # the whole list, chosen
            return m.tender_matches("grant")["matches"], m.tender_prefs_get("grant")["choices"]["categories"]
        finally:
            m._feed, m._company, FX.db.get_value = old

    def test_a_grant_for_another_country_is_not_offered(self):
        """Ray 2026-12-26: "Challenge Programme 3.0 for Indian Startups" and "InovIA (Portugal)" were offered to him."""
        got, _cats = self._grants()
        said = {i["title"].replace("Grant Opportunity: ", ""): i["open_to"] for i in got}
        for title, _o, _l, want in self.GRANTS:
            self.assertEqual(said.get(title, "no"), want, title)

    def test_an_article_is_no_grant(self):
        got, _cats = self._grants()
        self.assertFalse({"q", "p"} & {i["slug"] for i in got})

    def test_a_business_abroad_gets_its_own(self):
        got, _cats = self._grants("Portugal")
        self.assertIn("Grant Opportunity: " + self.GRANTS[0][0], [i["title"] for i in got])
        self.assertNotIn("Grant Opportunity: " + self.GRANTS[10][0], [i["title"] for i in got])

    def test_a_business_without_a_country_gets_only_what_is_open_to_everybody_or_names_none(self):
        got, _cats = self._grants("")
        want = {t for t, _o, _l, w in self.GRANTS if w == "unclear"} | {
            "Fintech prize, open to founders worldwide", "Women in Business Fund", "Call for CreativeTech Startups to join Timbuktoo Launchpad"}
        self.assertEqual({i["title"].replace("Grant Opportunity: ", "") for i in got}, want)

    def test_a_grant_that_names_no_country_is_offered_to_every_business(self):
        """Ray 2026-12-28: "If no named can't it treat as global?" """
        silent = {"slug": "s", "title": "Open call", "organization": "Australian Department of Defence",
                  "applying_link": "https://fund.org.au/call", "countries": "Climate Change, Technology"}
        for country in ("ZA", "KE", "DE", "IN", ""):
            self.assertEqual([i["open_to"] for i in m.for_us([silent], country)], ["unclear"], country)
        self.assertEqual(m.places.open_to(silent, "AU"), "yes")

    def test_the_countries_of_the_source_decide(self):
        """Ray 2026-12-28: "Sticks is not checking countries". Shaped like rows of the list of that day."""
        everywhere = ", ".join(n for n in ("Albania", "Algeria", "Kenya", "South Africa", "Turkey"))
        for title, countries, here, kenya, germany in (
                ("Ventures Growth Funding for Start-ups", "Egypt, Kenya, Nigeria, Rwanda, South Africa, Tanzania", "yes", "yes", "no"),
                ("Africa Prize for young firms", "Nigeria", "no", "no", "no"),  # the title says more than the source allows
                ("SMART Call 10", "Austria, Belgium, South Africa", "yes", "no", "no"),
                ("Growth Accelerator Program", "Kenya, Rwanda", "no", "yes", "no"),
                ("Trade grant", everywhere, "yes", "yes", "no"),
                ("Green fund", "Africa", "yes", "yes", "no"),
                ("Green fund", "SADC", "yes", "no", "no"),
                ("Green fund", "Developing countries", "yes", "yes", "no"),
                ("Green fund", "Worldwide", "yes", "yes", "yes"),
                ("Green fund (Portugal)", "Worldwide", "yes", "yes", "yes"),
                ("Green fund", "Middle East", "no", "no", "no"),
                ("Startup Foundry, Cohort 4", "", "unclear", "unclear", "unclear")):
            item = {"title": title, "countries": countries, "applying_link": "https://fund.org/", "slug": "x"}
            self.assertEqual([m.places.open_to(item, c) for c in ("ZA", "KE", "DE")], [here, kenya, germany], (title, countries))
        self.assertEqual(m.places.open_to({"title": "x", "countries": "Asia Pacific, Europe, MENA, United States, Canada"}, "ZA"), "no")

    def test_the_card_says_where_the_business_may_apply_from(self):
        got = {i["slug"]: i for i in m.for_us([
            {"slug": "yes", "title": "A", "countries": "Kenya, South Africa", "category": "Energy"},
            {"slug": "none", "title": "B", "category": "Energy"}, {"slug": "no", "title": "C", "countries": "India"}], "ZA")}
        self.assertEqual(got["yes"]["fit_reasons"], ["Open to businesses in South Africa", "Matches your work in energy"])
        self.assertEqual((got["none"]["open_to"], "fit_reasons" in got["none"], "no" in got), ("unclear", False, False))

    def test_an_open_card_for_another_country_leaves_the_asks(self):
        feed = [{"slug": s, "title": "Grant Opportunity: " + s, "countries": c, "deadline": "2099-01-01", "category": "Energy"}
                for s, c in (("here", "South Africa"), ("india", "India"), ("unsaid", ""))]
        old = (m._feed, m._our_country)
        m._feed, m._our_country = (lambda kind: feed), (lambda: "ZA")
        try:
            m.tender_prefs_set(kind="grant", everything=True)
            got = m.tender_matches("grant", among=["here", "india", "unsaid"])
        finally:
            m._feed, m._our_country = old
        self.assertEqual(([i["slug"] for i in got["fit"]], got["unfit"]), (["here", "unsaid"], ["india"]))

    def test_a_business_abroad_is_offered_no_south_african_tender(self):
        m.tender_prefs_set(categories="Construction")
        self.assertTrue(m.tender_matches()["matches"])
        old = m._our_country
        try:
            m._our_country = lambda: "KE"
            self.assertEqual(m.tender_matches(), {"kind": "tender", "matches": [], "message": m.ONLY_HERE})
            self.assertEqual(m.tender_prefs_set(categories="Construction"), {"status": "error", "message": m.ONLY_HERE})
            self.assertEqual(m.tender_prefs_set()["status"], "saved")  # taking the picks off stays possible
            self.assertEqual(m.tender_prefs_set(kind="grant", categories="Construction")["status"], "saved")
        finally:
            m._our_country = old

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

    def test_a_bid_sent_by_email_is_recorded_without_a_reference(self):
        m.tender_answer("a", "accept")
        with self.assertRaises(m.TenderError):
            m.tender_submitted("a")  # a portal always gives a reference
        with self.assertRaises(m.TenderError):
            m.tender_submitted("a", how="pigeon")
        sent = m.tender_submitted("a", how="email")["submission"]
        self.assertEqual((sent["reference"], sent["at"], sent["how"]), ("", m._today(), "email"))
        self.assertEqual(m.tender_submitted("a", "REF1")["submission"], sent)  # the first record stays

    def test_the_owner_can_say_that_a_bid_went_in_and_no_date_is_made_up(self):
        with self.assertRaises(m.TenderError):
            m.tender_submitted("a", how="owner")  # never accepted
        m.tender_answer("a", "accept")
        self.assertEqual(m.tender_submitted("a", how="owner")["submission"], {"reference": "", "at": "", "how": "owner"})

    def _site(self, companies=(), default=None, fail=()):
        """A fake site with the Project doctype: records each insert; doctypes in `fail` refuse to save."""
        saved = []

        class Doc(dict):
            def insert(self, **_):
                if self["doctype"] in fail:
                    raise ValueError("refused")
                self["name"] = self.get("name") or "%s-%d" % (self["doctype"], len(saved) + 1)
                saved.append(dict(self))
                return types.SimpleNamespace(name=self["name"])

        old = (FX.db.exists, getattr(FX.db, "get_single_value", None), getattr(FX, "get_all", None), getattr(FX, "get_doc", None))
        FX.db.exists = lambda doctype, name=None: name in ("Project", "Task", "Company") if doctype == "DocType" else False
        FX.db.get_single_value = lambda doctype, field: default if (doctype, field) == ("Global Defaults", "default_company") else None
        FX.get_all = lambda doctype, **k: [{"name": c} for c in sorted(companies)][:k.get("limit") or None] if doctype == "Company" else []
        FX.get_doc = lambda d: Doc(d)

        def restore():
            FX.db.exists, FX.db.get_single_value, FX.get_all, FX.get_doc = old
        self.addCleanup(restore)
        return saved

    def test_accept_books_the_project_to_the_default_company(self):
        saved = self._site(companies=["Zeta", "Acme"], default="Zeta")
        out = m.tender_answer("a", "accept")
        self.assertEqual(out["project"]["name"], "Project-1")
        self.assertEqual({d["company"] for d in saved}, {"Zeta"})
        self.assertEqual([d["doctype"] for d in saved][:2], ["Project", "Task"])
        self.assertTrue(all(d.get("project") == "Project-1" for d in saved[1:]))

    def test_accept_falls_back_to_the_first_company(self):
        saved = self._site(companies=["Zeta", "Acme"])
        m.tender_answer("a", "accept")
        self.assertEqual(saved[0]["company"], "Acme")

    def test_no_company_means_no_project_but_the_accept_is_kept(self):
        saved = self._site()
        out = m.tender_answer("a", "accept")
        self.assertEqual((out["status"], out["project"]["name"], saved), ("accepted", None, []))
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_answers"]), {"a": "accept"})

    def test_a_project_that_will_not_save_still_keeps_the_accept(self):
        self._site(companies=["Acme"], fail=("Project",))
        out = m.tender_answer("a", "accept")
        self.assertEqual((out["status"], out["project"]["name"]), ("accepted", None))

    def test_a_task_that_will_not_save_keeps_the_project(self):
        saved = self._site(companies=["Acme"], fail=("Task",))
        self.assertEqual(m.tender_answer("a", "accept")["project"]["name"], "Project-1")
        self.assertEqual([d["doctype"] for d in saved], ["Project"])

    def test_accept_remembers_the_project_for_planning(self):
        self._site(companies=["Acme"])
        m.tender_answer("a", "accept")
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_projects"]), {"a": "Project-1"})

    def test_plan_needs_an_accepted_tender_with_a_project(self):
        self.assertIn("Only an accepted", m.tender_plan("a", [{"subject": "Price it"}])["message"])
        self._site()  # no company, so the accept makes no project
        m.tender_answer("a", "accept")
        self.assertIn("no project", m.tender_plan("a", [{"subject": "Price it"}])["message"])

    def test_what_was_accepted_and_never_planned_is_named_until_it_is(self):
        """Ray 2026-12-26: "tenders_plan isn't available", so what he had accepted stayed without a plan."""
        rows = [("road", "tender", {"closing_date": "2026-12-20"}), ("late", "tender", {"closing_date": "2026-12-02"}),
                ("gone", "tender", {"closing_date": "2026-12-20"}), ("sent", "tender", {"closing_date": "2026-12-20"}),
                ("over", "tender", {"closing_date": "2026-12-20"}), ("never", "tender", {"closing_date": "2026-12-20"}),
                ("women", "grant", {"title": "Women in business (South Africa)", "deadline": "Ongoing", "applying_link": "https://fund.org/apply"}),
                ("porto", "grant", {"title": "InovIA (Portugal)", "deadline": "2026-12-31"})]
        feeds = {k: [dict(x, slug=slug, title=x.get("title", "Tender Opportunity: " + slug)) for slug, kind, x in rows if kind == k] for k in m.KINDS}
        d = FX.db.defaults
        d["sticks_tender_projects"] = json.dumps({s: "P-" + s for s in ("road", "late", "gone", "sent", "over")})
        d["sticks_tender_submissions"] = json.dumps({"sent": {}})
        d["sticks_grant_projects"] = json.dumps({"women": "P-women", "porto": "P-porto"})
        old = (m._feed, m._our_country, FX.db.exists, getattr(FX.db, "get_value", None))
        m._feed, m._our_country = feeds.__getitem__, (lambda: "ZA")
        FX.db.exists = lambda doctype, name=None: name != "P-gone"
        FX.db.get_value = lambda doctype, name, field: "Completed" if name == "P-over" else "Open"
        before = dict(d)
        try:
            got = m.tender_unplanned()["unplanned"]
            self.assertEqual([(i["kind"], i["source"], i["name"]) for i in got], [("tender", "road", "P-road"), ("grant", "women", "P-women")])
            self.assertEqual((got[1]["title"], got[1]["link"]), ("Women in business (South Africa)", "https://fund.org/apply"))
            self.assertEqual(d, before)  # it only reads
            d["sticks_tender_planned"] = json.dumps(["road"])
            self.assertEqual([i["source"] for i in m.tender_unplanned()["unplanned"]], ["women"])
            FX.session.user = "Guest"
            self.assertEqual(m.tender_unplanned()["status"], "error")
        finally:
            FX.session.user = "owner@example.test"
            m._feed, m._our_country, FX.db.exists, FX.db.get_value = old

    def test_an_earlier_accept_gets_its_project_once(self):
        saved = self._site(companies=["Acme"])
        FX.db.defaults["sticks_tender_feedback"] = json.dumps({"construction": {"accept": 1}})
        FX.db.exists = lambda doctype, name=None: (name in ("Project", "Task", "Company") if doctype == "DocType"
                                                   else (doctype, name) == ("Project", "Project-1") and bool(saved))
        opened = m.tender_open_project("a")
        self.assertEqual((opened["status"], opened["name"]), ("opened", "Project-1"))
        self.assertTrue(opened["title"])
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_answers"]), {"a": "accept"})
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_projects"]), {"a": "Project-1"})
        self.assertEqual(m.tender_open_project("a"), {"status": "already", "name": "Project-1"})
        self.assertEqual(len([d for d in saved if d["doctype"] == "Project"]), 1)
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_feedback"]), {"construction": {"accept": 1}})

    def test_a_project_that_its_owner_deleted_is_not_opened_again(self):
        saved = self._site(companies=["Acme"])
        m.tender_answer("a", "accept")
        FX.db.exists = lambda doctype, name=None: doctype == "DocType"  # the project itself is gone
        self.assertEqual(m.tender_open_project("a"), {"status": "gone", "name": None})
        self.assertEqual(len([d for d in saved if d["doctype"] == "Project"]), 1)

    def test_open_project_refuses_a_decline_and_says_gone_when_closed(self):
        self._site(companies=["Acme"])
        m.tender_answer("b", "decline")
        self.assertIn("declined", m.tender_open_project("b")["message"])
        self.assertEqual(m.tender_open_project("gone-slug"), {"status": "gone", "name": None})

    def test_open_project_keeps_the_accept_when_no_project_can_be_made(self):
        self._site()  # no company
        self.assertEqual(m.tender_open_project("a")["status"], "no_project")
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_answers"]), {"a": "accept"})

    def test_plan_items_are_cleaned(self):
        items = m._plan_items('[{"id": "f", "subject": " Fill SBD 1 ", "due": "2026-12-05T10:00", "weight": 4},'
                              ' {"subject": ""}, "x", {"subject": "Price it", "depends_on": ["f", {"x": 1}], "weight": 5}]')
        self.assertEqual([(i["id"], i["subject"], i["due"], i["weight"], i["depends_on"]) for i in items],
                         [("f", "Fill SBD 1", "2026-12-05", None, []), ("4", "Price it", None, 5, ["f"])])
        for bad in ([], "nope", [{"subject": " "}]):
            with self.assertRaises(m.TenderError):
                m._plan_items(bad)
        self.assertEqual(len(m._plan_items([{"subject": "t%d" % i} for i in range(50)])), m.MAX_PLAN_TASKS)

    def test_feed_defaults_to_public_registry(self):
        FX.conf.clear()
        seen = []
        FX.requests = types.SimpleNamespace(get=lambda url, timeout: seen.append(url) or types.SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: ITEMS))
        got = m.tender_prefs_get()
        self.assertEqual(seen, [m.FEED_URL % "tender"])
        self.assertIn("Construction", got["choices"]["categories"])

class BriefingTest(unittest.TestCase):
    """A tender's briefing goes under the owner's own tasks (Ray 2026-12-24)."""

    OWNER = "owner@example.test"
    ROAD = {"slug": "road", "title": "Tender Opportunity: THLM/SCM21", "description": "Rehabilitation of roads", "status": "ACTIVE",
            "category": "Construction", "closing_date": "2027-02-04 12:00", "is_there_a_briefing_session": "Yes",
            "is_it_compulsory": "Yes", "briefing_date_and_time": "2027-01-14 10:00", "briefing_venue": "Municipal Shelter"}

    def setUp(self):
        rows = self.rows = {"Project": {}, "Task": {}, "Deleted Document": {}}
        self.items = [dict(self.ROAD)]

        class Doc(types.SimpleNamespace):
            def set(self, key, value):
                setattr(self, key, value)

            def save(self, **_):
                rows[self.doctype][self.name] = {k: v for k, v in vars(self).items() if k != "doctype"}
                return self

            def insert(self, **_):
                self.name = "%s-%d" % (self.doctype, len(rows[self.doctype]) + 1)
                return self.save()

        def get_doc(what, name=None):
            return Doc(**what) if name is None else Doc(doctype=what, **rows[what][name])

        def get_all(doctype, filters=None, fields=None, **_):
            if doctype == "Company":
                return [{"name": "Acme"}]
            def fits(row):
                return all(row.get(k) in v[1] if isinstance(v, list) else row.get(k) == v for k, v in (filters or {}).items())
            return [dict(r) for r in rows[doctype].values() if fits(r)]

        def set_value(doctype, name, field, value):
            rows[doctype][name][field] = value
        in_table = {"DocType": lambda name: name in ("Project", "Task", "Company")}
        fakes = [
            (FX.db, "exists", lambda doctype, name=None: in_table.get(doctype, lambda n: n in rows[doctype])(name)),
            (FX.db, "get_single_value", lambda *a: None), (FX.db, "set_value", set_value),
            (FX.db, "get_value", lambda doctype, name, field: rows[doctype][name].get(field)),
            (FX, "get_doc", get_doc), (FX, "get_all", get_all), (FX, "_reg", lambda: types.SimpleNamespace(store=None)),
            (FX, "now_datetime", lambda: m._dt.datetime(2026, 12, 25, 9)),
            (_pulsar.connector_access, "works_here", lambda email: email not in ("left@example.test", "Deleted account")),
            (_pulsar.connector_access, "kept_under", lambda email: "Administrator" if email == "admin@example.test" else email)]
        for on, name, fake in fakes:
            self.addCleanup(setattr, on, name, getattr(on, name, None))
            setattr(on, name, fake)
        _pulsar.account_email = _stub("pulsar.account_email", find=lambda store, email: None)
        _pulsar.tenancy = _stub("pulsar.tenancy", enabled=lambda: False)
        FX.db.defaults.clear()
        FX.conf["opportunities_tenders_url"] = "https://feed.example.test/tenders.json"
        FX.requests = types.SimpleNamespace(get=lambda url, timeout: types.SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: self.items))
        FX.session.user = "chief@sticks.local"
        STICK["user"] = self.OWNER

    def look(self, now="2026-12-25T09:00"):
        out = m.tender_briefings(now)
        self.assertIn("briefings", out, out)
        return [(b["slug"], b["state"]) for b in out["briefings"]]

    def mine(self):
        return [t for t in self.rows["Task"].values() if t.get("client_id")]

    def test_the_projects_own_task_becomes_the_owners_with_date_place_and_a_reminder(self):
        m.tender_answer("road", "accept")
        before = len(self.rows["Task"])
        self.assertEqual(self.mine(), [])
        self.assertEqual(self.look(), [("road", "given")])
        self.assertEqual(len(self.rows["Task"]), before)  # the same task, not a second one
        (task,) = self.mine()
        self.assertEqual((task["owner"], task["project"], task["status"]), (self.OWNER, "Project-1", "Open"))
        self.assertTrue(task["client_id"].startswith("briefing-"))
        self.assertEqual(task["subject"], "Compulsory briefing, Thu 14 Jan, 10:00: Rehabilitation of roads")
        self.assertEqual((task["exp_end_date"], task["remind_at"]), ("2027-01-14 10:00:00", "2027-01-13 09:00:00"))
        self.assertEqual([s["subject"] for s in task["subtasks"]], ["Be there at 10:00: Municipal Shelter"])
        self.assertIn("you must attend", task["subtasks"][0]["instruction"])
        self.assertEqual(self.look(), [])  # once

    def test_only_the_engine_for_the_owner_may_ask(self):
        m.tender_answer("road", "accept")
        for nobody in (None, ""):  # a person, and a Stick that nobody signed for
            STICK["user"] = nobody
            self.assertEqual(m.tender_briefings()["status"], "error")
        STICK["user"] = "left@example.test"
        self.assertEqual(m.tender_briefings()["status"], "error")
        FX.session.user = "Guest"
        self.assertEqual(m.tender_briefings()["status"], "error")
        self.assertEqual(self.mine(), [])

    def test_the_administrators_task_is_kept_under_the_name_they_sign_in_with(self):
        m.tender_answer("road", "accept")
        STICK["user"] = "admin@example.test"
        self.look()
        self.assertEqual(self.mine()[0]["owner"], "Administrator")
        _pulsar.tenancy.enabled = lambda: True
        self.assertEqual(m._owner_account("admin@example.test"), "admin@example.test")

    def test_nothing_is_given_for_a_decline_a_past_briefing_none_at_all_or_a_deleted_project(self):
        self.items += [dict(self.ROAD, slug="past", briefing_date_and_time="2026-12-25 08:00"),
                       dict(self.ROAD, slug="none", is_there_a_briefing_session="No"), dict(self.ROAD, slug="gone"), dict(self.ROAD, slug="done")]
        m.tender_answer("road", "decline")
        for slug in ("past", "none", "gone", "done"):
            m.tender_answer(slug, "accept")
        projects = json.loads(FX.db.defaults["sticks_tender_projects"])
        for name, task in list(self.rows["Task"].items()):
            if task["project"] == projects["gone"]:
                del self.rows["Task"][name]
            elif task["project"] == projects["done"]:
                task["status"] = "Completed"
        del self.rows["Project"][projects["gone"]]
        self.assertEqual(self.look(), [])
        self.assertEqual(self.mine(), [])

    def test_a_tender_with_no_project_still_gives_its_briefing(self):
        FX.db.set_default("sticks_tender_answers", json.dumps({"road": "accept"}))
        self.assertEqual(self.look(), [("road", "given")])
        self.assertIsNone(self.mine()[0].get("project"))

    def test_a_briefing_online_with_its_link_and_one_that_is_optional(self):
        self.items[0].update(is_it_compulsory="No", briefing_venue="https://teams.microsoft.com/meet/37?p=Lo")
        m.tender_answer("road", "accept")
        self.look()
        (task,) = self.mine()
        self.assertTrue(task["subject"].startswith("Optional briefing, Thu 14 Jan, 10:00"))
        self.assertEqual(task["subtasks"][0]["subject"], "Join online at 10:00: the link is below")
        self.assertIn("Join at https://teams.microsoft.com/meet/37?p=Lo", task["description"])
        for venue in ("Click https://evil.example.test/teams.microsoft.com/x", "https://teams.microsoft.com.evil.example.test/a"):
            got = m.briefing_of(dict(self.ROAD, briefing_venue=venue))
            self.assertEqual(got["link"], "", venue)  # only a meeting's own address is passed on
            self.assertNotIn("http", got["where"])

    BUYER = {"contact_person": "Jane Buyer", "telephone": "015 555 0100", "email": "jane@buyer.example.test",
             "documents": [{"title": "Bid", "url": "https://files.example.test/bid.pdf"}]}

    def _task(self, **listing):
        item = dict(self.ROAD, **listing)
        (step,) = m.briefing_task(m.briefing_of(item), m._dt.datetime(2026, 12, 25), item)["subtasks"]
        return step["subject"], step["instruction"]

    def test_an_online_briefing_without_a_link_says_so_and_where_to_get_it(self):
        step, notes = self._task(briefing_venue="MS Teams", **self.BUYER)
        self.assertEqual(step, "Join online at 10:00: MS Teams")
        self.assertIn("The listing gives no link. To get it, look in the tender's documents or ask the buyer: "
                      "Jane Buyer, 015 555 0100, jane@buyer.example.test.", notes)
        # Nobody named and no documents: it says what is left, and makes nothing up.
        self.assertIn("The listing gives no link. To get it, ask the buyer.", self._task(
            briefing_venue="Online", contact_person="N/A", telephone="", email=None, documents=[])[1])
        step, notes = self._task(briefing_venue="Meeting ID: 322 190 208 775 662 4 Passcode: kQ34Jn6B", **self.BUYER)
        self.assertEqual(step, "Join online at 10:00: Meeting ID: 322 190 208 775 662 4 Passcode: kQ34Jn6B")
        self.assertIn("The listing gives no link. Join with the meeting ID and passcode", notes)
        step, notes = self._task(briefing_venue="https://short.example.test/abc", **self.BUYER)
        self.assertEqual(step, "Join online at 10:00: check the listing's link first")
        self.assertIn("isn't a meeting address we know", notes)
        self.assertNotIn("http", step + notes)
        self.assertIn("The listing gives no date and no link, so look in the tender's documents or ask the buyer: Jane Buyer",
                      self._task(briefing_venue="MS TEAMS", briefing_date_and_time="N/A", **self.BUYER)[1])
        for fine in ("https://teams.microsoft.com/meet/37?p=Lo", "Municipal Shelter", "12 Link Road, Musina", "N/A"):
            self.assertNotIn("no link", self._task(briefing_venue=fine, **self.BUYER)[1], fine)

    def test_which_briefings_are_online(self):
        for venue in ("Link on the ITT", "Link", "MS TEAM LINK", "Meeting ID: 373 263 310 272 187 Passcode: Ja7a4QE6", "Click here to Join meeting",
                      "https://short.example.test/abc", "Will be held virtually"):
            self.assertTrue(m.briefing_of(dict(self.ROAD, briefing_venue=venue))["online"], venue)
        for venue in ("12 Link Road, Musina", "Link Building, Polokwane", "Town Hall, map at https://maps.example.test/x", "Municipal Shelter", "N/A"):
            self.assertFalse(m.briefing_of(dict(self.ROAD, briefing_venue=venue))["online"], venue)

    def test_the_engine_is_told_that_the_link_is_missing(self):
        self.items[0].update(briefing_venue="MS Teams", **self.BUYER)
        m.tender_answer("road", "accept")
        (b,) = m.tender_briefings("2026-12-25T09:00")["briefings"]
        self.assertEqual((b["state"], b["online"], b["link"], b["no_link"]), ("given", True, "", "none"))
        kept = json.loads(FX.db.defaults["sticks_tender_briefings"])
        del kept["road"]["no_link"]  # one that was given before this
        FX.db.set_default("sticks_tender_briefings", json.dumps(kept))
        (b,) = m.tender_briefings("2027-01-13T09:30")["briefings"]
        self.assertEqual((b["state"], b["no_link"]), ("reminder", ""))

    def test_a_briefing_with_no_date_says_to_find_out_and_gets_its_date_later(self):
        self.items[0]["briefing_date_and_time"] = "N/A"
        m.tender_answer("road", "accept")
        self.look()
        (task,) = self.mine()
        self.assertIn("no date given", task["subject"])
        self.assertEqual((task["exp_end_date"], task["remind_at"]), (None, None))
        self.assertEqual(task["subtasks"][0]["subject"], "Find out when it is. Where: Municipal Shelter")
        self.items[0]["briefing_date_and_time"] = "2027-01-14 10:00"
        self.assertEqual(self.look(), [("road", "changed")])
        self.assertEqual(self.mine()[0]["exp_end_date"], "2027-01-14 10:00:00")

    def test_a_listing_that_moves_its_briefing_moves_the_task_and_its_reminder(self):
        m.tender_answer("road", "accept")
        self.look()
        self.assertEqual(self.look("2027-01-13T09:30"), [("road", "reminder")])
        kept = self.mine()[0]["client_id"]
        self.items[0]["briefing_date_and_time"] = "2027-01-20 11:00"
        self.assertEqual(self.look("2027-01-13T10:30"), [("road", "changed")])
        (task,) = self.mine()
        self.assertEqual((task["client_id"], task["exp_end_date"]), (kept, "2027-01-20 11:00:00"))
        self.assertEqual(self.look("2027-01-19T09:30"), [("road", "reminder")])

    def test_the_reminder_comes_once_and_again_only_when_the_owner_moves_it(self):
        m.tender_answer("road", "accept")
        self.look()
        self.assertEqual(self.look("2027-01-13T08:59"), [])
        self.items.clear()  # also when the listing has left the list
        self.assertEqual(self.look("2027-01-13T09:00"), [("road", "reminder")])
        self.assertEqual(self.look("2027-01-13T10:00"), [])
        self.mine()[0]["remind_at"] = "2027-01-14 07:00:00"
        self.assertEqual(self.look("2027-01-14T07:10"), [("road", "reminder")])
        self.mine()[0]["remind_at"] = "2027-01-14 09:59:00"
        self.assertEqual(self.look("2027-01-14T10:10"), [])  # over

    def test_a_task_ticked_or_deleted_is_left_alone(self):
        m.tender_answer("road", "accept")
        self.look()
        self.mine()[0]["status"] = "Completed"
        self.items[0]["briefing_date_and_time"] = "2027-01-20 11:00"
        self.assertEqual(self.look("2027-01-13T09:30"), [])
        del self.rows["Task"][self.mine()[0]["name"]]
        self.assertEqual(self.look("2027-01-13T09:30"), [])
        self.assertEqual(self.mine(), [])

    def test_a_late_accept_is_reminded_two_hours_before(self):
        now = m._dt.datetime(2027, 1, 13, 15)
        self.assertEqual(str(m._remind_at("2027-01-14 10:00", now)), "2027-01-14 08:00:00")
        self.assertIsNone(m._remind_at("2027-01-14", now))
        self.assertIsNone(m._remind_at("", now))

    def test_a_briefing_after_the_closing_date_keeps_its_date_in_the_title_only(self):
        task = m.briefing_task(m.briefing_of(self.ROAD), m._dt.datetime(2026, 12, 25), dict(self.ROAD, closing_date="2027-01-10 11:00"))
        self.assertIsNone(task["exp_end_date"])
        self.assertIn("14 Jan", task["subject"])

    def test_the_sticks_plan_does_not_add_the_briefing_again(self):
        m.tender_answer("road", "accept")
        self.look()
        out = m.tender_plan("road", [{"subject": "Attend compulsory briefing"}, {"subject": "Price it"}])
        self.assertEqual(json.loads(FX.db.get_default("sticks_tender_planned")), ["road"])
        self.assertEqual((out["added"], out["skipped"]), (["Price it"], ["Attend compulsory briefing"]))

    # -- what was said there (Ray 2026-12-25) --

    def as_person(self, email="owner@example.test"):
        FX.session.user, STICK["user"] = email, None

    def as_engine(self):
        FX.session.user, STICK["user"] = "chief@sticks.local", self.OWNER

    def files(self):
        kept = []
        _pulsar.http_api = _stub("pulsar.http_api", session_registry=lambda: None)

        def save_file(reg, name, content, is_private=0, attached_to=None, user=None):
            kept.append((name, content.decode(), is_private, attached_to, user))
            return {"name": "F-%d" % len(kept)}
        _pulsar.platform_api_v16 = _stub("pulsar.platform_api_v16", save_file=save_file)
        return kept

    def test_the_person_sees_their_own_briefings_ahead_and_nobody_elses(self):
        m.tender_answer("road", "accept")
        self.look()
        self.as_person()
        (b,) = m.tender_my_briefings()["briefings"]
        self.assertEqual((b["slug"], b["client_id"], b["when"], b["where"], b["must"]),
                         ("road", self.mine()[0]["client_id"], "2027-01-14 10:00", "Municipal Shelter", True))
        self.as_person("other@example.test")
        self.assertEqual(m.tender_my_briefings()["briefings"], [])
        self.mine()[0]["status"] = "Completed"
        self.as_person()
        self.assertEqual(m.tender_my_briefings()["briefings"], [])
        FX.session.user = "Guest"
        self.assertEqual(m.tender_my_briefings()["status"], "error")

    def test_the_words_stay_on_the_project_tick_the_task_and_wait_for_the_stick_once(self):
        files = self.files()
        m.tender_answer("road", "accept")
        self.look()
        self.as_person()
        said = "The closing date moves to 11 February. Bring three references."
        self.assertEqual(m.tender_briefing_words("road", said, "rec-1", 3700), {"state": "kept"})
        self.assertEqual(files, [("Briefing word for word 2027-01-14.txt", said, 1, ("Project", "Project-1"), self.OWNER)])
        self.assertEqual(self.mine()[0]["status"], "Completed")
        self.assertEqual(m.tender_briefing_words("road", said, "rec-1", 3700), {"state": "again"})  # a send tried again
        self.assertEqual(len(files), 1)
        self.as_engine()
        (h,) = m.tender_briefings_heard()["heard"]
        self.assertEqual((h["recording"], h["slug"], h["project"], h["by"], h["seconds"], h["words"], h["when"], h["closes"]),
                         ("rec-1", "road", "Project-1", self.OWNER, 3700, said, "2027-01-14 10:00", "2027-02-04 12:00"))
        self.assertEqual(m.tender_briefings_heard(["rec-1"])["heard"], [])
        self.assertEqual(m.tender_briefings_heard()["heard"], [])
        self.as_person()
        self.assertEqual(m.tender_briefing_words("road", said, "rec-1"), {"state": "again"})  # also after it was read

    def test_somebody_else_is_sent_and_then_only_they_have_the_briefing(self):
        self.files()
        m.tender_answer("road", "accept")
        self.look()
        old = self.mine()[0]["client_id"]
        self.as_person("other@example.test")
        self.assertEqual(m.tender_briefing_send("road", "other@example.test")["status"], "error")  # not theirs to give
        self.as_person()
        for bad in ("left@example.test", self.OWNER, ""):
            self.assertEqual(m.tender_briefing_send("road", bad)["status"], "error", bad)
        self.assertEqual(m.tender_briefing_send("road", "other@example.test"), {"state": "given", "to": "other@example.test"})
        self.assertEqual(m.tender_my_briefings()["briefings"], [])
        self.assertEqual(m.tender_briefing_words("road", "words", "r")["status"], "error")
        (gone,) = [d for d in self.rows["Deleted Document"].values()]
        self.assertEqual(json.loads(gone["data"])["client_id"], old)  # the giver's phone drops it
        self.as_person("other@example.test")
        (b,) = m.tender_my_briefings()["briefings"]
        self.assertNotEqual(b["client_id"], old)
        self.assertEqual(m.tender_briefing_words("road", "words", "r"), {"state": "kept"})
        self.assertEqual(m.tender_briefing_send("road", self.OWNER)["status"], "error")  # been and over
        self.as_engine()
        self.assertEqual(m.tender_briefings_heard()["heard"][0]["by"], "other@example.test")

    def test_a_briefing_of_somebody_who_left_is_the_owners_again(self):
        m.tender_answer("road", "accept")
        self.look()
        self.as_person()
        m.tender_briefing_send("road", "other@example.test")
        self.as_engine()
        self.assertEqual(self.look(), [])  # they work here: it stays theirs
        (task,) = self.mine()
        theirs = task["client_id"]
        for left in ("left@example.test", "Deleted account"):  # switched off or taken off the business; the account is gone
            with self.subTest(left=left):
                task = self.mine()[0]
                task["owner"] = left
                self.assertEqual(self.look(), [("road", "given")])
                (task,) = self.mine()
                self.assertEqual((task["owner"], task["status"]), (self.OWNER, "Open"))
                self.assertNotEqual(task["client_id"], theirs)
                self.assertEqual(self.look(), [])  # said once
        self.assertEqual(self.look("2027-01-13T09:30"), [("road", "reminder")])
        self.as_person()
        self.assertEqual([b["slug"] for b in m.tender_my_briefings()["briefings"]], ["road"])

    def test_a_briefing_that_is_over_or_ticked_is_not_given_again(self):
        m.tender_answer("road", "accept")
        self.look()
        self.mine()[0]["owner"] = "left@example.test"
        self.assertEqual(self.look("2027-01-14T10:30"), [])
        self.mine()[0]["status"] = "Completed"
        self.assertEqual(self.look(), [])
        self.assertEqual(self.mine()[0]["owner"], "left@example.test")

    def test_only_whoever_has_the_briefing_sends_its_words_and_only_the_engine_reads_them(self):
        files = self.files()
        m.tender_answer("road", "accept")
        self.look()
        for who in ("other@example.test", "left@example.test", "Guest"):
            self.as_person(who)
            self.assertEqual(m.tender_briefing_words("road", "words", "r")["status"], "error", who)
        self.as_engine()  # a Stick puts no words in a tender
        self.assertEqual(m.tender_briefing_words("road", "words", "r")["status"], "error")
        self.as_person()
        for bad in (("gone", "words", "r"), ("road", " ", "r"), ("road", "words", ""), ("road", "x" * (m.MAX_WORDS + 1), "r")):
            self.assertEqual(m.tender_briefing_words(*bad)["status"], "error")
        self.assertEqual(files, [])
        self.assertEqual(m.tender_briefings_heard()["status"], "error")  # a person
        STICK["user"] = ""
        self.assertEqual(m.tender_briefings_heard()["status"], "error")  # a Stick nobody signed for

    def test_a_site_without_files_still_gives_the_stick_the_words(self):
        _pulsar.http_api = _stub("pulsar.http_api", session_registry=lambda: None)
        _pulsar.platform_api_v16 = _stub("pulsar.platform_api_v16")
        m.tender_answer("road", "accept")
        self.look()
        self.as_person()
        self.assertEqual(m.tender_briefing_words("road", "Questions until Friday.", "rec-2"), {"state": "kept"})
        self.as_engine()
        self.assertEqual(m.tender_briefings_heard()["heard"][0]["words"], "Questions until Friday.")


if __name__ == "__main__":
    unittest.main()


class KeptTest(BriefingTest):
    """An opportunity that a person shares is kept as their own task (Ray 2026-12-28: "I see lots of opportunities that I
    miss"). The fake records are BriefingTest's; its tests run there only."""

    FOUNDRY = {"title": "SIA Startup Foundry", "funder": "SIA", "closes": "2027-01-22", "link": "https://foundry.example/apply?utm_source=li&call=3",
               "amount": "R2 million", "fits": ["Supacharge"], "note": "For companies under five years old."}

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, FX, "wall_now", FX.wall_now)
        FX.wall_now = lambda: m._dt.datetime(2026, 12, 28, 13)

    def test_it_becomes_the_persons_own_task_with_the_date_and_a_reminder(self):
        out = m.tender_keep(**self.FOUNDRY)
        self.assertEqual((out["status"], out["closes"], out["remind_at"]), ("kept", "2027-01-22", "2027-01-15 09:00"))
        (task,) = self.mine()
        self.assertEqual((task["owner"], task["status"], task["subject"]), (self.OWNER, "Open", "Apply by Fri 22 Jan: SIA Startup Foundry"))
        self.assertTrue(task["client_id"].startswith("kept-"))
        self.assertEqual((task["exp_end_date"], task["remind_at"]), ("2027-01-22 23:59:00", "2027-01-15 09:00:00"))
        for said in ("From SIA.", "R2 million", "Fits Supacharge.", "https://foundry.example/apply?call=3"):
            self.assertIn(said, task["description"])
        self.assertNotIn("utm_", task["description"])
        self.assertEqual([k["title"] for k in m.tender_kept()["kept"]], ["SIA Startup Foundry"])

    def test_the_same_one_twice_is_kept_once(self):
        m.tender_keep(**self.FOUNDRY)
        for again in ({"title": "Startup Foundry 2027", "link": "http://www.foundry.example/apply/?call=3"}, {"title": "SIA startup  foundry!"},
                      {"title": "SIA Startup Foundry", "funder": "sia", "link": "https://other.example/news"}):
            self.assertEqual(m.tender_keep(**again)["status"], "already", again)
        self.assertEqual(m.tender_keep("SIA Startup Foundry", funder="Another maker")["status"], "kept")
        self.assertEqual(len(self.mine()), 2)

    def test_a_closing_date_found_later_is_filled_in(self):
        out = m.tender_keep("Green Fund", funder="DBSA")
        self.assertEqual((out["status"], out["remind_at"]), ("kept", "2026-12-31 09:00"))
        self.assertEqual(self.mine()[0]["subject"], "Find the closing date: Green Fund")
        self.assertIn("doesn't fit any", self.mine()[0]["description"])
        out = m.tender_keep("Green Fund", closes="2027-01-02", fits="Polaris")
        self.assertEqual((out["status"], out["remind_at"]), ("updated", "2026-12-31 09:00"))
        (task,) = self.mine()
        self.assertEqual(task["subject"], "Apply by Sat 2 Jan: Green Fund")
        self.assertIn("From DBSA. Fits Polaris.", task["description"])

    def test_one_that_is_done_deleted_or_closed(self):
        m.tender_keep(**self.FOUNDRY)
        name = next(iter(self.rows["Task"]))
        self.rows["Task"][name]["status"] = "Completed"
        self.assertEqual(m.tender_keep(**self.FOUNDRY)["state"], "done")
        self.assertEqual(m.tender_kept()["kept"], [])
        del self.rows["Task"][name]
        self.assertEqual(m.tender_keep(**self.FOUNDRY)["status"], "kept")  # deleted, then shared again
        self.assertEqual(len(m.tender_kept()["kept"]), 1)
        self.assertEqual(m.tender_keep("Late", closes="2026-12-27")["status"], "closed")
        self.assertEqual(m.tender_keep("Today", closes="2026-12-28")["remind_at"], "")
        self.assertEqual(m.tender_keep("When", closes="next week")["status"], "error")
        self.assertEqual(m.tender_keep("  ")["status"], "error")

    def test_everybody_has_their_own_and_only_what_a_person_asked_for_is_kept(self):
        m.tender_keep(**self.FOUNDRY)
        STICK["user"] = "colleague@example.test"
        self.assertEqual(m.tender_kept()["kept"], [])
        self.assertEqual(m.tender_keep(**self.FOUNDRY)["status"], "kept")
        self.assertEqual(sorted(t["owner"] for t in self.mine()), ["colleague@example.test", self.OWNER])
        for nobody in (None, "", "left@example.test"):  # a person's own call, a Stick nobody signed for, somebody who left
            STICK["user"] = nobody
            self.assertEqual(m.tender_keep("Another")["status"], "error")
            self.assertEqual(m.tender_kept()["status"], "error")
        STICK["user"], FX.session.user = self.OWNER, "Guest"
        self.assertEqual(m.tender_keep("Another")["status"], "error")
        self.assertEqual(len(self.mine()), 2)

    def test_what_is_no_web_address_and_long_words_stay_out(self):
        m.tender_keep("A" * 400, link="javascript:alert(1)", note="x\n" * 900)
        (task,) = self.mine()
        self.assertLessEqual(len(task["subject"]), 140)
        self.assertNotIn("javascript", task["description"])
        self.assertLess(len(task["description"]), 500)


for _name in [n for n in vars(BriefingTest) if n.startswith("test_")]:
    setattr(KeptTest, _name, None)


class AboutTest(unittest.TestCase):
    """Ray 2026-12-24: "from inside project a brief of what the tender or grant is about should be there"."""
    ITEM = {"slug": "s1", "title": "Tender Opportunity: CS 14/2026", "institution": "CAPRICORN DISTRICT MUNICIPALITY",
            "description": "CS 14/2026: SUPPLY AND DELIVER ICT DESKS TO 12 SCHOOLS IN POLOKWANE UNTIL JUNE 2030",
            "place_required": "41 Biccard Street, POLOKWANE, POLOKWANE, 0699", "province": "Limpopo", "closing_date": "2027-01-26 11:00",
            "is_there_a_briefing_session": "Yes", "is_it_compulsory": "Yes", "briefing_date_and_time": "2027-01-11 10:00",
            "contact_person": "J Doe", "email": "j@example.test", "telephone": "015-000-0000"}
    GRANT = {"slug": "g1", "title": "Grant Opportunity: Growth fund", "organization": "Enterprise Trust", "deadline": "2027-02-28",
             "funding_amount": "Up to R500,000", "focus_area": "General"}

    def setUp(self):
        FX.db.defaults.clear()

    def test_a_tender(self):
        self.assertEqual(m.about(self.ITEM), {
            "about": "Supply and deliver ICT desks to 12 schools in Polokwane until June 2030", "issuer": "Capricorn District Municipality",
            "where": "Polokwane, Limpopo", "closes": "2027-01-26 11:00", "briefing": "2027-01-11 10:00", "must_attend": True})

    def test_only_what_the_list_says(self):
        bare = {"description": "Supply of pumps", "institution": "N/A", "place_required": "See Documents", "province": "National",
                "closing_date": "See Documents", "is_there_a_briefing_session": "Yes", "briefing_date_and_time": "N/A", "is_it_compulsory": "Yes"}
        self.assertEqual(m.about(bare), {"about": "Supply of pumps", "where": "National"})
        self.assertEqual(m.about({}), {})
        self.assertEqual(m.about(self.GRANT, "grant"), {"issuer": "Enterprise Trust", "amount": "Up to R500,000", "closes": "2027-02-28"})
        self.assertEqual(m.about({"organization": "In the business world, transparency", "funding_amount": "EUR", "deadline": "Ongoing"}, "grant"), {})

    def test_long_words_are_cut_at_a_word(self):
        text = m.about({"description": "Supply of pumps " * 40})["about"]
        self.assertLessEqual(len(text), m.ABOUT_MAX)
        self.assertRegex(text, "(Supply|of|pumps)…$")

    def test_kept_for_projects_only_and_once(self):
        FX.db.defaults["sticks_tender_projects"] = json.dumps({"s1": "PROJ-1", "closed": "PROJ-2"})
        other = dict(self.ITEM, slug="s2")
        self.assertEqual(m._keep_about("tender", [self.ITEM, other]), 1)
        self.assertEqual(list(json.loads(FX.db.defaults["sticks_tender_about"])), ["s1"])
        self.assertEqual(m._keep_about("tender", [dict(self.ITEM, description="Changed words"), other]), 0)
        self.assertIn("ICT desks", json.loads(FX.db.defaults["sticks_tender_about"])["s1"]["about"])

    def test_the_accept_and_the_next_look_keep_it(self):
        old = m._feed, m._make_project
        m._feed, m._make_project = lambda kind: [self.ITEM, dict(self.ITEM, slug="s0", category="Other")], lambda brief, kind: "PROJ-9"
        try:
            m.tender_answer("s1", "accept")
            self.assertEqual(list(json.loads(FX.db.defaults["sticks_tender_about"])), ["s1"])
            # one opened before this was kept
            FX.db.defaults["sticks_tender_projects"] = json.dumps({"s1": "PROJ-9", "s0": "PROJ-1"})
            FX.db.defaults["sticks_tender_prefs"] = json.dumps({"categories": [], "provinces": ["Limpopo"], "keywords": []})
            m.tender_matches("tender")
            self.assertEqual(sorted(json.loads(FX.db.defaults["sticks_tender_about"])), ["s0", "s1"])
        finally:
            m._feed, m._make_project = old


class GrantCategoryTest(unittest.TestCase):
    def test_general_grants_get_a_topic_from_their_words(self):
        g = m._with_category({"title": "Accelerator for agritech startups", "category": "General"})
        self.assertEqual(g["category"], "Agriculture & food")
        self.assertEqual(m._with_category({"title": "Film fund", "category": ""})["category"], "Arts, media & culture")
        self.assertEqual(m._with_category({"title": "Partnership call", "category": "General"})["category"], "Other")

    def test_real_categories_are_kept(self):
        self.assertEqual(m._with_category({"title": "Water", "category": "Construction"})["category"], "Construction")


class PackTest(unittest.TestCase):
    """What the engine's pack is made from: the buyer's files, the business's own facts and its papers."""

    LISTED = {"slug": "wire", "title": "Tender Opportunity: E100", "tender_number": "ocds-1", "institution": "ESKOM", "status": "ACTIVE",
              "description": "Fibre to twelve substations", "closing_date": "2027-01-18 10:00", "place_required": "1 Main Road, Rustenburg",
              "esubmission": "No", "is_there_a_briefing_session": "Yes", "is_it_compulsory": "No", "briefing_date_and_time": "2026-12-05 10:00",
              "briefing_venue": "N/A", "contact_person": "Buyer", "email": "N/A", "tender_documents": "",
              "documents": [{"title": "Invitation.pdf", "url": "https://www.buyer.example/a?file=1.pdf"},
                            {"title": "Returnables.docx", "url": "https://www.buyer.example/a?file=2.docx"},
                            {"title": "Twice", "url": "https://www.buyer.example/a?file=1.pdf"},
                            {"title": "Plain http", "url": "http://www.buyer.example/x.pdf"},
                            {"title": "With a name in it", "url": "https://me@10.0.0.1/x.pdf"}, "not a file"]}

    def setUp(self):
        FX.db.defaults.clear()
        FX.session.user = "owner@example.test"
        STICK["user"] = None
        FX.conf.clear()
        self.rows = [dict(self.LISTED)]
        access = types.SimpleNamespace(is_owner=lambda users, who: who == "owner@example.test", MANAGER_ROLES={"Business Admin"})
        people = types.SimpleNamespace(roles=lambda who: {"manager@example.test": ["Business Admin"]}.get(who, ["Employee"]))
        for name, new in (("_feed", lambda kind: self.rows), ("_people", lambda: (access, people)), ("_company", lambda: "Acme")):
            self.addCleanup(setattr, m, name, getattr(m, name))
            setattr(m, name, new)
        FX.db.set_default("sticks_tender_answers", json.dumps({"wire": "accept", "no": "decline"}))

    def test_the_brief_names_every_file_and_the_project_too(self):
        """2026-12-28: it named none, and its link was the first file only."""
        brief = m.project_brief(self.LISTED)
        self.assertEqual(brief["documents"], ["Invitation.pdf", "Returnables.docx"])
        notes = m.project_docs(brief)[0]["notes"]
        self.assertIn("Documents:\n- Invitation.pdf\n- Returnables.docx", notes)
        self.assertEqual(m.project_brief({"slug": "x", "title": "t"})["documents"], [])

    def test_the_files_of_an_accepted_tender_and_what_the_list_says_of_handing_in(self):
        got = m.tender_files("wire")
        self.assertEqual([f["title"] for f in got["files"]], ["Invitation.pdf", "Returnables.docx"])
        self.assertEqual((got["facts"]["closes"], got["facts"]["online"], got["listed"]), ("2027-01-18 10:00", False, True))
        self.assertEqual(got["facts"]["briefing"], {"when": "2026-12-05 10:00", "where": "", "compulsory": False})
        self.assertEqual(got["facts"]["contact"], "Buyer")  # "N/A" is no email address
        for slug in ("no", "never"):
            self.assertIn("Only an accepted", m.tender_files(slug)["message"])

    def test_a_file_added_later_is_there_and_a_closed_listing_keeps_its_files(self):
        m.tender_files("wire")
        self.rows[0]["documents"] = self.LISTED["documents"][:2] + [{"title": "Addendum 1.pdf", "url": "https://www.buyer.example/3.pdf"}]
        self.assertEqual(m.tender_files("wire")["files"][-1]["title"], "Addendum 1.pdf")
        self.rows.clear()
        kept = m.tender_files("wire")
        self.assertEqual((len(kept["files"]), kept["listed"]), (3, False))

    def test_what_the_business_has_on_record_and_no_more(self):
        row = {"company_name": "Acme (Pty) Ltd", "registration_details": "Reg no 2019 / 123456 / 07", "vat_number": None,
               "phone_no": "015 534 0000", "email": "info@acme.example", "website": None}
        FX.db.get_value = lambda doctype, name, fields, as_dict=False: row
        self.addCleanup(lambda: delattr(FX.db, "get_value"))
        tables = {"Dynamic Link": [{"parent": "Shop"}, {"parent": "Head"}],
                  "Address": [{"name": "Shop", "address_line1": "9 Side St"},
                              {"name": "Head", "is_your_company_address": 1, "address_line1": "1 Main Rd", "city": "Musina", "pincode": "0900"}]}
        FX.get_all = lambda doctype, **k: tables[doctype]
        FX.db.set_default("sticks_tender_compliance", json.dumps({
            "csd": {"held": True, "note": "maaa 0123456"}, "bbbee": {"held": True, "expires": "2020-01-01", "file": "b.pdf", "file_id": "F-9"},
            "tax_clearance": {"held": True, "note": "PIN 12345"}}))
        got = m.tender_business()
        self.assertEqual(got["facts"], {"name": "Acme (Pty) Ltd", "registration_number": "2019/123456/07", "telephone": "015 534 0000",
                                        "email": "info@acme.example", "street_address": "1 Main Rd, Musina, 0900", "csd_number": "MAAA0123456"})
        self.assertEqual((got["papers"]["bbbee"]["expired"], got["papers"]["bbbee"]["file"], got["papers"]["csd"]["file"]), (True, "b.pdf", ""))

    def test_the_papers_open_for_who_runs_the_business_and_a_stick_they_asked(self):
        FX.db.set_default("sticks_tender_compliance", json.dumps({"csd": {"held": True, "file": "csd.pdf", "file_id": "F-1"}}))
        no_file = type("NoFile", (ValueError,), {})
        opened = []

        def finished(reg, names):
            opened.append(names)
            if names == ["F-1"]:
                return [{"fname": "csd.pdf", "fcontent": b"%PDF-1"}]
            raise no_file("gone")
        self.addCleanup(lambda had: [setattr(_pulsar, k, v) if v is not None else delattr(_pulsar, k) for k, v in had.items()],
                        {k: getattr(_pulsar, k, None) for k in ("http_api", "mail_files")})
        _pulsar.http_api = types.SimpleNamespace(session_registry=lambda: "reg")
        _pulsar.mail_files = types.SimpleNamespace(finished=finished, NoFile=no_file)
        good = {"name": "csd.pdf", "content": "JVBERi0x"}
        for user, asked in (("owner@example.test", None), ("manager@example.test", None), ("stick", "owner@example.test")):
            FX.session.user, STICK["user"] = user, asked
            self.assertEqual(m.tender_paper("csd", "wire"), good, user)
        opened.clear()
        for user, asked in (("worker@example.test", None), ("stick", "worker@example.test"), ("stick", ""), ("customer@example.test", None), ("Guest", None)):
            FX.session.user, STICK["user"] = user, asked
            self.assertEqual(m.tender_paper("csd", "wire")["status"], "error", (user, asked))
        FX.session.user, STICK["user"] = "owner@example.test", None
        self.assertIn("Only an accepted", m.tender_paper("csd", "no")["message"])
        self.assertIn("no copy", m.tender_paper("bbbee", "wire")["message"])
        self.assertEqual(opened, [])  # nothing was read for anybody who may not

    def test_a_bid_is_won_with_its_amount_and_counts_as_handed_in(self):
        got = m.tender_result("wire", "Won", value="R 1 250 000,50", note="  Twelve\nsubstations ")
        self.assertEqual(got, {"status": "saved", "result": {"result": "won", "at": m._today(), "note": "Twelve substations", "value": 1250000.5}})
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_submissions"]), {"wire": {"reference": "", "at": "", "how": "owner"}})
        self.assertEqual(m.tender_result("wire", "lost", value="7")["result"], {"result": "lost", "at": m._today(), "note": ""})
        self.assertEqual(m.tender_result("wire")["result"], None)  # taken back
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_results"]), {})

    def test_a_withdrawn_bid_was_not_handed_in_and_a_portals_record_stays(self):
        self.assertEqual(m.tender_result("wire", "withdrawn")["result"]["result"], "withdrawn")
        self.assertNotIn("sticks_tender_submissions", FX.db.defaults)
        sent = m.tender_submitted("wire", "REF1")["submission"]
        m.tender_result("wire", "won")
        self.assertEqual(json.loads(FX.db.defaults["sticks_tender_submissions"]), {"wire": sent})

    def test_a_result_that_is_none_changes_nothing(self):
        for slug, result, value in (("no", "won", None), ("never", "won", None), ("wire", "maybe", None), ("wire", "won", "a lot"),
                                    ("wire", "won", "-5"), ("wire", "won", "0"), ("wire", "won", "1.2.3")):
            self.assertEqual(m.tender_result(slug, result, value=value)["status"], "error", (slug, result, value))
        self.assertNotIn("sticks_tender_results", FX.db.defaults)

    def test_who_may_say_how_a_bid_ended(self):
        for user, asked in (("worker@example.test", None), ("customer@example.test", None), ("Guest", None), ("stick", "owner@example.test")):
            FX.session.user, STICK["user"] = user, asked
            self.assertEqual(m.tender_result("wire", "won")["status"], "error", (user, asked))
        # The owner's tap on "Did you win this tender?": the engine sends it for the owner, and for nobody else.
        for asked in ("worker@example.test", "manager@example.test", ""):
            STICK["user"] = asked
            self.assertEqual(m.tender_result("wire", "won", tapped=1)["status"], "error", asked)
        STICK["user"] = "owner@example.test"
        self.assertEqual(m.tender_result("wire", "won", tapped=1)["status"], "saved")
        m.tender_result("wire", tapped=1)
        FX.db.defaults.pop("sticks_tender_results")
        FX.session.user, STICK["user"] = "owner@example.test", None
        self.assertEqual(m.tender_result("wire", "won", space="locked")["message"], "You do not manage that space.")
        self.assertEqual(m.tender_result("wire", "won", space="other")["status"], "error")  # another business never accepted it
        self.assertNotIn("sticks_tender_results", FX.db.defaults)
        FX.session.user = "manager@example.test"
        self.assertEqual(m.tender_result("wire", "won")["status"], "saved")

    def test_staff_and_customers_see_neither_files_nor_facts(self):
        for user in ("worker@example.test", "customer@example.test", "Guest"):
            FX.session.user = user
            self.assertEqual(m.tender_files("wire")["status"], "error", user)
            self.assertEqual(m.tender_business()["status"], "error", user)


class NothingLostTest(unittest.TestCase):
    """What the older tender app did and Sticks had lost (Ray 2026-12-28: "Verify we didn't lose anything"): reminders
    before a bid closes and before a paper runs out, the grade check, the papers that only some tenders ask for, and who
    wins at a buyer."""

    OWNER = "owner@example.test"

    def setUp(self):
        FX.db.defaults.clear()
        FX.conf.clear()
        FX.session.user = "chief@sticks.local"
        STICK["user"] = self.OWNER
        self.projects = {"P-1": {"project_name": "Fibre in Musina", "status": "Open", "expected_end_date": "2027-01-08"}}
        self.tasks = [{"project": "P-1", "subject": s, "status": st} for s, st in (
            ("Price schedule", "Open"), ("Read the documents", "Completed"), ("Method statement", "Open"), ("Sign", "Open"), ("Copies", "Overdue"))]
        self.listed = [{"slug": "fibre", "institution": "Transnet"}]
        access = types.SimpleNamespace(is_owner=lambda users, who: who == self.OWNER, MANAGER_ROLES={"Business Admin"})
        people = types.SimpleNamespace(roles=lambda who: ["Employee"])
        fakes = [(FX.db, "exists", lambda *a: True), (FX.db, "get_value", lambda d, name, f, as_dict=False: self.projects.get(name)),
                 (FX, "get_all", lambda d, filters=None, fields=None, **k: [t for t in self.tasks if t["project"] == filters["project"]]),
                 (m, "_people", lambda: (access, people)), (m, "_feed", lambda kind: self.listed if kind == "tender" else [])]
        for on, name, fake in fakes:
            self.addCleanup(lambda on=on, name=name, had=getattr(on, name, None): setattr(on, name, had) if had else delattr(on, name))
            setattr(on, name, fake)
        FX.db.set_default("sticks_tender_answers", json.dumps({"fibre": "accept"}))
        FX.db.set_default("sticks_tender_projects", json.dumps({"fibre": "P-1"}))

    def closing(self, now):
        got = m.tender_reminders(now)
        self.assertNotIn("message", got, got)
        return got["closing"]

    def test_a_bid_that_closes_with_work_open_is_named_at_seven_three_and_one_day_once_each(self):
        self.assertEqual(self.closing("2026-12-31 09:00"), [])  # eight days before
        (one,) = self.closing("2027-01-01 09:00")
        self.assertEqual((one["title"], one["left"], one["open"], one["more"]),
                         ("Fibre in Musina", 7, ["Price schedule", "Method statement", "Sign"], 1))
        self.assertEqual(self.closing("2027-01-01 10:00"), [])
        self.assertEqual(self.closing("2027-01-03 09:00"), [])
        self.assertEqual([c["left"] for d in ("05", "06", "07", "08") for c in self.closing("2027-01-%s 09:00" % d)], [3, 1])
        self.assertEqual(self.closing("2027-01-09 09:00"), [])  # closed

    def test_a_day_that_was_missed_is_said_at_the_next_look(self):
        self.assertEqual([c["left"] for c in self.closing("2027-01-06 09:00")], [2])

    def test_a_closing_date_that_moved_counts_again(self):
        self.closing("2027-01-05 09:00")
        self.projects["P-1"]["expected_end_date"] = "2027-01-22"
        self.assertEqual([c["left"] for c in self.closing("2027-01-15 09:00")], [7])

    def test_nothing_is_said_of_a_bid_that_went_in_ended_or_was_put_away(self):
        for key, value in (("sticks_tender_submissions", {"fibre": {}}), ("sticks_tender_results", {"fibre": {"result": "withdrawn"}})):
            FX.db.set_default(key, json.dumps(value))
            self.assertEqual(self.closing("2027-01-07 09:00"), [])
            del FX.db.defaults[key]
        self.projects["P-1"]["status"] = "Cancelled"
        self.assertEqual(self.closing("2027-01-07 09:00"), [])

    def test_with_nothing_open_only_the_last_day_asks_whether_it_went_in(self):
        for t in self.tasks:
            t["status"] = "Completed"
        self.assertEqual(self.closing("2027-01-01 09:00"), [])
        (one,) = self.closing("2027-01-07 09:00")
        self.assertEqual(one["open"], [])

    def test_a_paper_is_named_a_month_and_a_week_before_and_when_it_ran_out(self):
        FX.db.set_default("sticks_tender_compliance", json.dumps({
            "tax_clearance": {"held": True, "expires": "2027-03-31"}, "coida": {"held": True, "expires": "2027-04-30"},
            "csd": {"held": True}, "bbbee": {"held": False, "expires": "2027-03-31"}, "cidb": {"held": True, "expires": "2026-01-01"}}))
        said = lambda day: [(p["key"], p["left"]) for p in m.tender_reminders(day + " 09:00")["papers"]]  # noqa: E731
        self.assertEqual(said("2027-02-20"), [])
        self.assertEqual(said("2027-03-01"), [("tax_clearance", 30)])
        self.assertEqual(said("2027-03-02"), [])
        self.assertEqual(said("2027-03-24"), [("tax_clearance", 7)])
        self.assertEqual(said("2027-04-01"), [("tax_clearance", -1), ("coida", 29)])
        self.assertEqual(said("2027-04-02"), [])

    def test_nothing_at_night_and_only_for_the_owner(self):
        self.assertEqual(self.closing("2027-01-07 03:00"), [])
        self.assertEqual(len(self.closing("2027-01-07 07:00")), 1)
        for who in (None, "", "clerk@example.test"):
            STICK["user"] = who
            self.assertEqual(m.tender_reminders("2027-01-07 09:00")["status"], "error")
        FX.session.user = "Guest"
        self.assertEqual(m.tender_reminders("2027-01-07 09:00")["status"], "error")

    def test_the_card_says_when_the_listing_asks_a_grade_the_business_has_not_got(self):
        held = lambda note: {"cidb": {"held": True, "note": note}}  # noqa: E731
        asks = {"category": "Construction", "description": "Upgrade of the road. Bidders need a CIDB grading of 6CE or 5CE PE or higher; closes soon."}
        line = lambda item, note: [g for g in m.compliance_gaps(item, held(note), "2026-12-01") if "It asks" in g]  # noqa: E731
        self.assertEqual(line(asks, "3ce"), ["It asks for CIDB 6CE or 5CE, and yours is 3CE"])
        self.assertEqual(line(asks, "7GB"), ["It asks for CIDB 6CE or 5CE, and yours is 7GB"])
        for fine in ("5CE", "8 CE", "3GB and 6CE", "", "registered"):  # enough, another class beside it, or not readable
            self.assertEqual(line(asks, fine), [], fine)
        for words in ("Supply of 16 laptops, 8 GB each", "Grade 5 so that learners can read", "CIDB registration is needed"):
            self.assertEqual(line({"description": words}, "1GB"), [], words)

    def test_the_card_says_when_a_compulsory_briefing_is_over(self):
        item = {"title": "x", "is_there_a_briefing_session": "Yes", "is_it_compulsory": "Yes", "briefing_date_and_time": "2026-12-04 10:00"}
        over = lambda item, today: [g for g in m.compliance_gaps(item, {}, today) if "briefing" in g]  # noqa: E731
        self.assertEqual(over(item, "2026-12-05"), ["Its compulsory briefing was on Fri 4 Dec"])
        self.assertEqual(over(item, "2026-12-04"), [])
        self.assertEqual(over(dict(item, is_it_compulsory="No"), "2026-12-05"), [])
        self.assertEqual(over(dict(item, briefing_date_and_time="0001-01-01 00:00"), "2026-12-05"), [])  # the list's word for unknown

    def test_the_papers_that_only_some_tenders_ask_for_are_kept_and_never_called_missing(self):
        FX.session.user, STICK["user"] = self.OWNER, None
        m.tender_compliance_set({"coida": {"held": True, "expires": "2027-04-30"}})
        got = m.tender_compliance_get()
        self.assertEqual((got["documents"]["coida"]["expires"], got["labels"]["coida"]), ("2027-04-30", "Letter of good standing (COIDA)"))
        # An app from before them sends its four and takes nothing away.
        m.tender_compliance_set({"csd": {"held": True}})
        docs = m._compliance()
        self.assertEqual((docs["coida"]["held"], docs["csd"]["held"]), (True, True))
        m.tender_compliance_set({"coida": {"held": False}})
        self.assertFalse(m._compliance()["coida"]["held"])
        self.assertNotIn("COIDA", " ".join(m.compliance_gaps({"category": "Construction"}, m._compliance(), "2026-12-01")))

    def test_who_wins_at_a_buyer_and_never_a_price(self):
        got = m.tender_market("fibre")
        self.assertEqual((got["known"], got["buyer"], got["own"]), (True, "Transnet SOC Ltd", {"handed_in": 0, "won": 0, "lost": 0}))
        self.assertIn("once only", got["says"])
        self.assertEqual({k for r in m.market._table()["buyers"].values() for k in r} - {"top"},
                         {"buyer", "awards", "read", "winners", "once", "top_share"})
        self.listed[0]["institution"] = "A buyer nobody knows"
        self.assertFalse(m.tender_market("fibre")["known"])
        FX.db.set_default("sticks_tender_results", json.dumps({"x": {"result": "won"}, "y": {"result": "lost"}, "z": {"result": "lost"}}))
        self.assertEqual(m.tender_market("fibre")["own"], {"handed_in": 0, "won": 1, "lost": 2})
        self.assertIn("no longer listed", m.tender_market("gone")["message"])
        FX.session.user, STICK["user"] = "clerk@example.test", None
        self.assertEqual(m.tender_market("fibre")["status"], "error")
        FX.session.user = "Guest"
        self.assertEqual(m.tender_market("fibre")["status"], "error")

    def test_no_winner_with_a_persons_name_stands_in_the_table(self):
        tops = [r["top"] for r in m.market._table()["buyers"].values() if "top" in r]
        self.assertTrue(tops)
        self.assertEqual([t for t in tops if not m.re.search(r"\b(consult|service|solution|construct|project|group|holding|trading|enterprise|"
                                                             r"security|technolog|system|engineer|civil|attorney|ltd|limited|cc)", t, m.re.I)], [])


class ComplianceUploadTest(unittest.TestCase):
    def setUp(self):
        import base64
        FX.db.defaults.clear()
        STICK["user"] = None
        FX.session.user = "owner@example.test"
        self.saved = []
        sys.modules["pulsar.http_api"] = _pulsar.http_api = _stub("pulsar.http_api", session_registry=lambda: "reg")
        sys.modules["pulsar.platform_api_v16"] = _pulsar.platform_api_v16 = _stub(
            "pulsar.platform_api_v16",
            save_file=lambda reg, name, data, is_private=0, user=None: self.saved.append((name, data, is_private)) or {"name": "F-1"})
        self.b64 = base64.b64encode(b"%PDF-1").decode()

    def test_upload_keeps_the_file_private_and_on_the_document(self):
        r = m.tender_compliance_upload("tax_clearance", "Tax 2026.pdf", self.b64)
        self.assertEqual(r["status"], "saved")
        self.assertEqual(self.saved, [("Tax 2026.pdf", b"%PDF-1", 1)])
        doc = m._compliance()["tax_clearance"]
        self.assertEqual((doc["held"], doc["file"], doc["file_id"]), (True, "Tax 2026.pdf", "F-1"))
        # Saving the sheet with the same name keeps the stored file.
        m.tender_compliance_set({"tax_clearance": {"held": True, "file": "Tax 2026.pdf"}})
        self.assertEqual(m._compliance()["tax_clearance"]["file_id"], "F-1")

    def test_each_space_keeps_its_own_documents(self):
        for v in SPACES.values():
            v.clear()
        r = m.tender_compliance_upload("tax_clearance", "Acme tax.pdf", self.b64, space="other")
        self.assertEqual((r["status"], r["space"]), ("saved", "other"))
        self.assertIn("sticks_tender_compliance", SPACES["other"])
        self.assertNotIn("sticks_tender_compliance", FX.db.defaults)  # the signed-in business has none
        self.assertFalse(m.tender_compliance_get()["documents"]["tax_clearance"]["held"])
        got = m.tender_compliance_get(space="other")
        self.assertEqual((got["space"], got["documents"]["tax_clearance"]["file_id"]), ("other", "F-1"))
        self.assertNotIn("space", m.tender_compliance_get())
        saved = m.tender_compliance_set({"bbbee": {"held": True}}, space="other")
        self.assertEqual((saved["status"], saved["space"]), ("saved", "other"))
        self.assertTrue(m.tender_compliance_get(space="other")["documents"]["bbbee"]["held"])
        self.assertNotIn("sticks_tender_compliance", FX.db.defaults)
        self.assertIs(FX.db.defaults, _HOME)

    def test_documents_of_a_space_not_managed_are_refused(self):
        self.assertEqual(m.tender_compliance_get(space="locked")["status"], "error")
        self.assertEqual(m.tender_compliance_set({"bbbee": {"held": True}}, space="locked")["status"], "error")
        self.assertEqual(m.tender_compliance_upload("tax_clearance", "x.pdf", self.b64, space="locked")["status"], "error")
        self.assertEqual(self.saved, [])  # no file was kept anywhere
        SPACES["read_only"] = True
        try:
            self.assertEqual(m.tender_compliance_set({"bbbee": {"held": True}}, space="other")["status"], "error")
            self.assertEqual(m.tender_compliance_upload("tax_clearance", "x.pdf", self.b64, space="other")["status"], "error")
            self.assertIn("documents", m.tender_compliance_get(space="other"))  # reading a read-only business still works
        finally:
            del SPACES["read_only"]
        STICK["user"] = "stick"
        self.assertEqual(m.tender_compliance_set({"bbbee": {"held": True}}, space="other")["status"], "error")
        self.assertIs(FX.db.defaults, _HOME)

    def test_upload_refuses_sticks_and_other_types(self):
        self.assertEqual(m.tender_compliance_upload("tax_clearance", "x.exe", self.b64)["status"], "error")
        STICK["user"] = "stick"
        self.assertEqual(m.tender_compliance_upload("tax_clearance", "x.pdf", self.b64)["status"], "error")
        self.assertEqual(self.saved, [])

    def test_a_new_affidavit_is_not_held_to_the_old_ones_day(self):
        read, m._read_text = m._read_text, lambda name, data: ""
        try:
            m.tender_compliance_upload("bbbee", "affidavit.pdf", self.b64)
            m.tender_compliance_set({"bbbee": {"held": True, "file": "affidavit.pdf", "sworn": "2025-11-10"}})
            m.tender_compliance_set({"bbbee": {"held": True, "file": "affidavit.pdf", "sworn": "2025-11-10", "note": "1"}})
            old = m.tender_compliance_get()["documents"]["bbbee"]
            self.assertEqual((old["sworn"], old["expires"], old["date_check"]), ("2025-11-10", "2026-11-09", "match"))
            m._read_text = lambda name, data: "AFFIDAVIT Commissioner of Oaths sworn on 12 November 2026"
            up = m.tender_compliance_upload("bbbee", "affidavit.pdf", self.b64)  # next year's, under the same name
            self.assertEqual((up["file_expires"], up["ask_sworn_date"]), ("2027-11-11", False))
            # The app sends the old day along, because the file's name didn't change.
            m.tender_compliance_set({"bbbee": {"held": True, "file": "affidavit.pdf", "sworn": "2025-11-10", "expires": "2026-11-09"}})
        finally:
            m._read_text = read
        new = m.tender_compliance_get()["documents"]["bbbee"]
        self.assertEqual((new["sworn"], new["expires"], new["date_check"]), (None, "2027-11-11", "match"))


class ExpiryReadTest(unittest.TestCase):
    def test_expiry_word_wins_over_other_dates(self):
        t = "Issued 2026-03-01\nTax Compliance Status PIN\nExpiry date: 31 March 2027\nPrinted 01/04/2026"
        self.assertEqual(m.expiry_in_text(t), "2027-03-31")
        self.assertEqual(m.expiry_in_text("Valid until 2027/01/15"), "2027-01-15")
        self.assertIsNone(m.expiry_in_text("no dates here"))

    def test_sworn_date_sets_expiry(self):
        d = m._clean_compliance({"bbbee": {"held": True, "sworn": "2026-03-14"}})["bbbee"]
        self.assertEqual((d["sworn"], d["expires"]), ("2026-03-14", "2027-03-13"))

    def test_bbbee_affidavit_valid_a_year_from_swearing(self):
        t = ("SWORN AFFIDAVIT - B-BBEE EXEMPTED MICRO ENTERPRISE. Financial year end 28 February 2026. "
             "Commissioner of Oaths. Signed and sworn on 14 March 2026 at Johannesburg.")
        self.assertEqual(m.expiry_in_text(t), "2027-03-13")
        # Police-station stamps space the date out ("2026 -03- 14") and the layout differs by station.
        stamp = "AFFIDAVIT ... SOUTH AFRICAN POLICE SERVICE CSC 2026 -03- 14 COMMUNITY SERVICE CENTRE"
        self.assertEqual(m.expiry_in_text(stamp), "2027-03-13")

    def test_affidavit_is_good_until_the_day_before_a_year_on(self):
        # The first pair is the B-BBEE Commission's own example (Practice Guide 01 of 2022). Then the days around 29 February.
        for sworn, last in (("2022-08-12", "2023-08-11"), ("2024-02-29", "2025-02-28"), ("2023-02-28", "2024-02-27"),
                            ("2023-03-01", "2024-02-29"), ("2025-03-01", "2026-02-28"), ("2026-01-01", "2026-12-31")):
            told = m._clean_compliance({"bbbee": {"held": True, "sworn": sworn}})["bbbee"]
            self.assertEqual(told["expires"], last)
            self.assertEqual(m.expiry_in_text("SWORN AFFIDAVIT. Commissioner of Oaths: sworn on %s" % sworn), last)

    def test_affidavit_on_its_last_day_and_the_day_after(self):
        tender = {"slug": "a", "category": "Cleaning", "closing_date": None}
        docs = {k: {"held": True, "file": "x.pdf", "file_id": "F1"} for k in ("tax_clearance", "csd")}
        docs = m._clean_compliance(dict(docs, bbbee={"held": True, "sworn": "2022-08-12", "file": "b.pdf", "file_id": "F2"}))
        for today, closes, good in (("2023-08-11", None, True), ("2023-08-12", None, False),
                                    ("2023-08-01", "2023-08-11", True), ("2023-08-01", "2023-08-12", False)):
            gaps = m.compliance_gaps(dict(tender, closing_date=closes), docs, today)
            tasks = m.document_tasks(tender, docs, today, closes)
            self.assertEqual((not gaps, not tasks), (good, good), (today, closes, gaps, tasks))

    def test_a_paper_that_states_its_own_last_day_keeps_it(self):
        t = "B-BBEE VERIFICATION CERTIFICATE Issue date: 7 October 2021 Expiry date: 6 October 2022"
        self.assertEqual(m.expiry_in_text(t), "2022-10-06")

    def test_a_day_that_does_not_exist_is_not_read(self):
        self.assertIsNone(m.expiry_in_text("AFFIDAVIT sworn on 31 February 2026"))
        self.assertIsNone(m._clean_compliance({"bbbee": {"held": True, "sworn": "2026-02-31"}})["bbbee"]["sworn"])

    def test_what_was_kept_with_the_old_day_reads_right_and_still_matches(self):
        kept = {"held": True, "file": "b.pdf", "file_id": "F2", "sworn": "2026-03-14",
                "expires": "2027-03-14", "file_expires": "2027-03-14"}
        d = m._clean_compliance({"bbbee": kept})["bbbee"]
        self.assertEqual((d["expires"], d["file_expires"], d["date_check"]), ("2027-03-13", "2027-03-13", "match"))

    def test_typed_date_is_checked_against_the_file(self):
        self.assertEqual(m._date_check({"file": "a.pdf", "expires": "2027-03-31", "file_expires": "2027-03-31"}), "match")
        self.assertEqual(m._date_check({"file": "a.pdf", "expires": "2027-04-30", "file_expires": "2027-03-31"}), "mismatch")
        self.assertEqual(m._date_check({"file": "a.pdf", "expires": "2027-04-30", "file_expires": None}), "unread")
