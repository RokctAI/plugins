# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
# SPDX-License-Identifier: AGPL-3.0-only
"""Investors are suggested rarely (Ray 2026-12-24: "Yes, build equity"): made-up businesses that should get the
suggestion and ones that should not, who may switch it on, and what a yes does. No network, nothing real."""

import datetime as dt
import json
import types
import unittest

from tests import test_cmds as base  # the stand-in for Pulsar, and cmds.py loaded over it

m, FX, STICK, SPACES = base.m, base.FX, base.STICK, base.SPACES
E = m.equity
TODAY = "2026-12-01"
OWNER, MANAGER, WORKER, CUSTOMER, BOT = "owner@example.test", "manager@example.test", "worker@example.test", "shopper@example.test", "bot-1"
ROLES = {OWNER: {"Sticks Owner"}, MANAGER: {"Business Admin"}, WORKER: {"Employee"}, CUSTOMER: {"Customer"}}
NEED = {"purpose": "A second water plant in Louis Trichardt", "amount": 4_000_000, "field": "manufacturing", "from_tenders": 0,
        "from_grants": 500_000, "from_loan": 800_000}


def month(back):
    d = dt.date(2026, 11, 15)
    y, mo = divmod(d.year * 12 + d.month - 1 - back, 12)
    return "%04d-%02d-15" % (y, mo + 1)


def shop(sales=200_000, costs=190_000, months=12, cost_months=None, last=0):
    """A business's books: the same sales and costs every month, the newest `last` months ago."""
    invoices = [{"posting_date": month(i), "base_grand_total": sales, "is_opening": "No"} for i in range(last, last + months)]
    entries = [{"account": "Sales", "credit": sales, "debit": 0, "posting_date": month(i)} for i in range(last, last + months)]
    entries += [{"account": "Rent", "credit": 0, "debit": costs, "posting_date": month(i)}
                for i in range(last, last + (months if cost_months is None else cost_months))]
    return {"Sales Invoice": invoices, "GL Entry": entries,
            "Account": [{"name": "Sales", "root_type": "Income"}, {"name": "Rent", "root_type": "Expense"}]}


def facts(**kw):
    b = shop(**kw)
    return E.books(b["Sales Invoice"], b["GL Entry"], {a["name"]: a["root_type"] for a in b["Account"]}, TODAY)


def need(**kw):
    n, rule = E.need_of(**dict(NEED, **kw))
    assert rule is None, rule
    return n


class Rules(unittest.TestCase):
    """Which business gets the suggestion."""

    def says(self, rule, need_kw=None, **books):
        offer, got = E.decide(need(**(need_kw or {})), facts(**books), E.funders())
        self.assertEqual((offer, got), (None, rule))

    def test_a_trading_business_that_needs_more_than_other_money_brings_gets_it(self):
        offer, rule = E.decide(need(), facts(), E.funders())
        self.assertIsNone(rule)
        self.assertEqual((offer["amount"], offer["title"]), ("R4 million", NEED["purpose"]))
        self.assertEqual(offer["short"], "R2.7 million")  # 4m less a 500,000 grant and an 800,000 loan
        self.assertEqual([f["key"] for f in offer["funders"]], ["idc", "business_partners", "vumela"])
        self.assertEqual(offer["fit"], ["You're open to investors", "Your books show sales in 12 of the last 12 months",
                                        "Grants and a loan won't cover it: about R2.7 million is short"])

    def test_a_new_business_does_not(self):
        self.says("sales", months=3)

    def test_a_business_without_any_books_does_not(self):
        self.says("sales", months=0)

    def test_a_business_that_stopped_selling_does_not(self):
        self.says("stale", months=8, last=4)

    def test_a_business_that_writes_down_no_costs_does_not(self):
        self.says("books", cost_months=2)

    def test_a_business_that_can_pay_a_loan_back_from_its_profit_does_not(self):
        # 100,000 a month is 3.6 million in three years; with the grant that covers the 4 million
        self.says("loan", costs=100_000)

    def test_a_loss_never_counts_against_the_other_money(self):
        self.assertEqual(E.gap(need(), {"profit": -9_000_000}), 2_700_000)

    def test_an_amount_or_a_kind_of_business_nobody_funds_does_not(self):
        self.says("funder", {"amount": 200_000, "from_grants": 0, "from_loan": 0}, costs=200_000)
        self.says("funder", {"amount": 90_000_000_000})

    def test_money_from_elsewhere_that_covers_it_ends_it_without_the_books(self):
        self.assertEqual(E.gap(need(from_tenders=1_000_000, from_grants=1_000_000, from_loan=2_000_000)), 0)

    def test_opening_and_returned_invoices_are_no_sales(self):
        rows = [{"posting_date": month(i), "base_grand_total": 1000, "is_opening": "Yes"} for i in range(12)]
        rows += [{"posting_date": month(0), "base_grand_total": 500}, {"posting_date": month(0), "base_grand_total": -500}]
        self.assertEqual(E.books(rows, [], {}, TODAY)["sales_months"], 0)

    def test_the_year_end_closing_and_cancelled_entries_change_no_profit(self):
        roots = {"Sales": "Income"}
        rows = [{"account": "Sales", "credit": 100, "posting_date": month(0)},
                {"account": "Sales", "debit": 100, "posting_date": month(0), "voucher_type": "Period Closing Voucher"},
                {"account": "Sales", "credit": 900, "posting_date": month(0), "is_cancelled": 1},
                {"account": "Bank", "debit": 100, "posting_date": month(0)}]
        self.assertEqual(E.books([], rows, roots, TODAY)["profit"], 100)

    def test_the_stick_must_name_the_need_and_the_other_money(self):
        for bad, rule in (({"purpose": " "}, "need"), ({"amount": "a lot"}, "need"), ({"amount": 0}, "need"),
                          ({"amount": float("nan")}, "need"), ({"from_loan": None}, "other"), ({"from_grants": -5}, "other")):
            self.assertEqual(E.need_of(**dict(NEED, **bad)), (None, rule), bad)
        self.assertEqual(need(amount="R 4 000 000")["amount"], 4_000_000)
        self.assertEqual(need(field="Rockets")["field"], "other")

    def test_quiet_for_half_a_year_and_a_year_after_a_no(self):
        asked = lambda days, **k: dict({"asked": (dt.date.fromisoformat(TODAY) - dt.timedelta(days=days)).isoformat()}, **k)
        self.assertFalse(E.quiet({}, TODAY))
        self.assertTrue(E.quiet(asked(179), TODAY))
        self.assertFalse(E.quiet(asked(180, answer="accept"), TODAY))
        self.assertTrue(E.quiet(asked(364, answer="decline"), TODAY))
        self.assertFalse(E.quiet(asked(365, answer="decline"), TODAY))


class Funders(unittest.TestCase):
    def test_each_says_where_it_was_read_and_what_it_asks(self):
        rows = E.funders()
        self.assertGreaterEqual(len(rows), 5)
        self.assertEqual(len({f["key"] for f in rows}), len(rows))
        for f in rows:
            for address in [f["website"], *f["sources"]]:
                self.assertRegex(address, r"^https://[^\s@]+$")
            self.assertTrue(f["asks"] and f["about"] and f["sources"], f["key"])
            self.assertTrue(set(f["fields"]) <= set(E.FIELDS), f["key"])
            self.assertTrue(f["max"] is None or f["max"] > f["min"] > 0, f["key"])

    def test_the_card_is_short_and_shows_no_figure_from_the_books(self):
        offer, _ = E.decide(need(), facts(sales=213_457), E.funders())
        text = json.dumps(offer)
        self.assertLessEqual(len(offer["funders"]), 3)
        for figure in ("213", "2561484", "2,561,484"):
            self.assertNotIn(figure, text)


class Calls(unittest.TestCase):
    """The switch, who may touch it, and what a yes does."""

    def setUp(self):
        FX.db.defaults.clear()
        for v in SPACES.values():
            v.clear()
        FX.session.user, STICK["user"], self.books, self.made = OWNER, None, shop(), []
        people = types.SimpleNamespace(roles=lambda u: ROLES.get(u, set()))
        access = types.SimpleNamespace(MANAGER_ROLES={"System Manager", "Business Admin"},
                                       is_owner=lambda users, u: "Sticks Owner" in users.roles(u))

        class Doc(dict):
            def insert(doc, **_):
                self.made.append(dict(doc))
                return types.SimpleNamespace(name="%s-%d" % (doc["doctype"], len(self.made)))
        for where, name, new in ((m, "_people", lambda: (access, people)), (m, "_company", lambda: "Acme"),
                                 (m, "_today", lambda: self.today), (FX, "get_doc", Doc),
                                 (FX, "get_all", lambda doctype, **_: self.books.get(doctype, [])),
                                 (FX.db, "exists", lambda *a: a[0] == "DocType"),
                                 (FX.db, "get_value", lambda *a, **_: self.currency)):
            old = getattr(where, name, None)
            setattr(where, name, new)
            self.addCleanup(setattr, where, name, old)
        self.today, self.currency = TODAY, "ZAR"

    def as_stick(self):
        FX.session.user, STICK["user"] = BOT, OWNER

    def check(self, **kw):
        self.as_stick()
        return m.equity_check(**dict(NEED, **kw))

    def suggested(self):
        m.equity_set(True)
        got = self.check()
        self.assertEqual(got["status"], "fits", got)
        self.assertEqual(m.equity_shown(got["slug"]), {"status": "saved"})
        return got["slug"]

    def test_it_is_off_until_the_owner_switches_it_on(self):
        self.assertEqual(m.equity_get(), {"open": False, "can_change": True})
        self.assertEqual(self.check(), {"status": "no", "rule": "closed", "why": E.WHY["closed"]})
        self.assertNotIn(m.EQUITY_STATE, FX.db.defaults)

    def test_with_it_off_the_books_are_not_even_read(self):
        FX.get_all = lambda *a, **k: self.fail("the books were read")
        self.assertEqual(self.check()["rule"], "closed")

    def test_only_the_owner_switches_it(self):
        for user in (MANAGER, WORKER, CUSTOMER, "Guest"):
            FX.session.user = user
            self.assertEqual(m.equity_set(True)["status"], "error", user)
        self.as_stick()
        self.assertEqual(m.equity_set(True)["message"], m.OWNER_ONLY)
        self.assertNotIn(m.EQUITY_OPEN, FX.db.defaults)
        FX.session.user, STICK["user"] = OWNER, None
        self.assertEqual(m.equity_set("1"), {"status": "saved", "open": True, "can_change": True})
        self.assertEqual(m.equity_set("false")["open"], False)
        self.assertEqual(m.equity_set("maybe")["open"], False)

    def test_who_manages_the_business_may_look_and_a_customer_or_staff_may_not(self):
        FX.session.user = MANAGER
        self.assertEqual(m.equity_get(), {"open": False, "can_change": False})
        for user in (WORKER, CUSTOMER, "Guest"):
            FX.session.user = user
            for got in (m.equity_get(), m.equity_check(**NEED), m.equity_shown("x"), m.equity_answer("x", "accept")):
                self.assertEqual(got["status"], "error", user)

    def test_each_business_has_its_own_switch(self):
        self.assertEqual(m.equity_set(True, space="other")["space"], "other")
        self.assertFalse(m.equity_get()["open"])
        self.assertTrue(m.equity_get(space="other")["open"])
        self.assertEqual(m.equity_set(True, space="locked")["status"], "error")

    def test_it_is_suggested_once_and_then_it_is_quiet(self):
        self.suggested()
        self.assertEqual(self.check()["rule"], "waiting")
        m.equity_answer("equity-" + TODAY, "decline")
        self.assertEqual(self.check()["rule"], "quiet")
        self.today = "2027-09-01"
        self.assertEqual(self.check()["rule"], "quiet")  # nine months after a no
        self.today = "2027-12-02"
        self.assertNotEqual(self.check()["rule"], "quiet")

    def test_a_card_that_never_showed_does_not_start_the_quiet_time(self):
        m.equity_set(True)
        self.assertEqual(self.check()["status"], "fits")
        self.assertEqual(self.check()["status"], "fits")

    def test_a_no_is_kept_and_makes_nothing(self):
        slug = self.suggested()
        self.assertEqual(m.equity_answer(slug, "decline"), {"status": "declined", "project": None})
        self.assertEqual(m.equity_answer(slug, "accept"), {"status": "already", "answer": "decline"})
        self.assertEqual(self.made, [])

    def test_a_yes_opens_a_project_to_get_ready_in_and_approaches_nobody(self):
        slug = self.suggested()
        got = m.equity_answer(slug, "accept")
        self.assertEqual((got["status"], got["project"]["name"]), ("accepted", "Project-1"))
        self.assertEqual({d["doctype"] for d in self.made}, {"Project", "Task"})  # no email, no message
        self.assertEqual(self.made[0]["project_name"], "Get ready for investors: " + NEED["purpose"])
        self.assertEqual([t["subject"] for t in self.made[1:]], [t for t, _ in E.TASKS])
        self.assertIn("until you say yes", self.made[-1]["description"])

    def test_a_yes_after_the_switch_went_off_opens_nothing(self):
        slug = self.suggested()
        FX.session.user, STICK["user"] = OWNER, None
        m.equity_set(False)
        self.as_stick()
        self.assertEqual(m.equity_answer(slug, "accept")["rule"], "closed")
        self.assertEqual(self.made, [])

    def test_an_answer_to_something_else_is_refused(self):
        self.suggested()
        self.assertEqual(m.equity_answer("equity-2020-01-01", "accept")["status"], "error")
        self.assertEqual(m.equity_answer("equity-" + TODAY, "perhaps")["status"], "error")
        self.assertEqual(m.equity_shown("equity-2020-01-01")["status"], "error")

    def test_a_business_outside_south_africa_gets_none(self):
        m.equity_set(True)
        self.currency = "USD"
        self.assertEqual(self.check()["rule"], "country")


if __name__ == "__main__":
    unittest.main()
