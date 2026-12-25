# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, version 3.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""When a Stick may suggest equity (an investor who gets a share of the business). The rules, in plain code.

Ray 2026-12-24, "Yes, build equity", on these terms: only rarely; only when the owner has switched on "open to
investors", which is off until then; only when the need is more than tenders, grants or a loan can bring; only when the
business has real sales and books. Nothing goes to an investor without the owner's yes.

A Stick names the need and what the other money could bring. Everything else is worked out here from the business's own
books, so a Stick cannot talk its way past a rule, and no figure from the books is ever told to it: it hears yes or no
and why. cmds.py holds the calls. equity_funders.json holds who funds South African small businesses, each with the
pages it was read from and the day.
"""

import datetime as dt
import json
import os

LOOK_BACK_MONTHS = 12
MIN_SALES_MONTHS = 6     # months with sales in the last twelve
RECENT_DAYS = 90         # the last sale is not older than this
MIN_BOOK_MONTHS = 6      # months in which costs were written down too, so that a profit means something
LOAN_YEARS = 3           # what the business can pay back from its own profit in this many years is a loan, not a share
QUIET_DAYS = 180         # one suggestion in half a year, whatever came of it
QUIET_AFTER_NO_DAYS = 365
MAX_FUNDERS = 3
CURRENCY = "ZAR"

FIELDS = ("manufacturing", "consumer goods", "farming", "health", "technology", "energy", "tourism", "services", "other")

# What the Stick hears for each rule that says no. It never says a figure from the books.
WHY = {
    "closed": "The owner is not open to investors.",
    "waiting": "The owner has an open question about investors already.",
    "quiet": "Investors were suggested not long ago.",
    "need": "Name what the money is for and how much it takes, in rand.",
    "other": "Say what tenders, grants and a loan could each bring, in rand, 0 for nothing.",
    "country": "We only know funders for businesses in South Africa.",
    "sales": "The books don't show enough months of sales yet.",
    "stale": "The books show no recent sales.",
    "books": "Costs are not written down for enough months yet.",
    "loan": "Tenders, grants or a loan can bring this. A loan costs the owner no share of the business.",
    "funder": "No funder we know puts in this amount for this kind of business.",
}


def funders(path=None):
    with open(path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "equity_funders.json"), encoding="utf-8") as fh:
        return json.load(fh)["funders"]


def rand(value):
    """An amount in whole rand from what a Stick sends (2000000, "2 000 000", "R2,000,000"), or None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip().lstrip("Rr").replace(" ", "").replace("\u00a0", "").replace(",", "")
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return int(round(n)) if 0 <= n < 1e12 else None  # nan fails both comparisons


def money(n):
    """R2.5 million, R850,000."""
    if n >= 1_000_000:
        return "R%s million" % ("%.1f" % (n / 1_000_000)).rstrip("0").rstrip(".")
    return "R" + format(int(n), ",")


def _day(value):
    try:
        return dt.date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def since(today):
    """The first day of the twelve months that are looked at."""
    d = _day(today)
    return dt.date(d.year - 1, d.month, 1).isoformat()


def books(invoices, entries, root_of, today):
    """What the rules need from the books: months with sales, the last sale, months with costs, sales and profit.
    invoices: submitted sales invoices; a return is one below zero, and an opening invoice is an old debt, not a sale.
    entries: the ledger; root_of: {account: "Income" or "Expense"}. A year-end closing entry is no income or cost."""
    by_month, last = {}, None
    for r in invoices:
        day = _day(r.get("posting_date"))
        amount = float(r.get("base_grand_total") or 0)
        if day is None or r.get("is_opening") == "Yes":
            continue
        by_month[(day.year, day.month)] = by_month.get((day.year, day.month), 0.0) + amount
        if amount > 0 and (last is None or day > last):
            last = day
    cost_by_month, profit = {}, 0.0
    for g in entries:
        root = root_of.get(g.get("account"))
        day = _day(g.get("posting_date"))
        if root is None or day is None or g.get("is_cancelled") or g.get("voucher_type") == "Period Closing Voucher":
            continue
        net = float(g.get("credit") or 0) - float(g.get("debit") or 0)
        profit += net
        if root == "Expense":
            cost_by_month[(day.year, day.month)] = cost_by_month.get((day.year, day.month), 0.0) - net
    now = _day(today)
    return {"sales_months": sum(1 for v in by_month.values() if v > 0), "sales": sum(by_month.values()),
            "days_since_sale": (now - last).days if last else None,
            "book_months": sum(1 for v in cost_by_month.values() if v > 0), "profit": profit}


def quiet(state, today):
    """True while it is too soon to suggest investors again."""
    asked = _day((state or {}).get("asked"))
    if asked is None:
        return False
    wait = QUIET_AFTER_NO_DAYS if state.get("answer") == "decline" else QUIET_DAYS
    return (_day(today) - asked).days < wait


def need_of(purpose, amount, field, from_tenders, from_grants, from_loan):
    """(the need, None) or (None, the rule that says no). Cheap: nothing is read from the books for it."""
    purpose = " ".join(str(purpose or "").split())[:140]
    total = rand(amount)
    if not purpose or not total:
        return None, "need"
    others = [rand(v) for v in (from_tenders, from_grants, from_loan)]
    if any(v is None for v in others):
        return None, "other"
    field = str(field or "").strip().lower()
    return {"purpose": purpose, "amount": total, "field": field if field in FIELDS else "other",
            "tenders": others[0], "grants": others[1], "loan": others[2]}, None


def gap(need, facts=None):
    """What is left after the money that costs no share. A loan counts for what the Stick says or for what the business
    could pay back from its own profit, whichever is more."""
    can_repay = max(0.0, (facts or {}).get("profit") or 0.0) * LOAN_YEARS
    return int(max(0, need["amount"] - need["tenders"] - need["grants"] - max(need["loan"], can_repay)))


def fitting(all_funders, need, left, sales):
    """The funders that put in what is left for this kind of business, those who ask the least first."""
    out = [f for f in all_funders
           if left >= f["min"] and (f.get("max") is None or left <= f["max"])
           and (not f["fields"] or need["field"] in f["fields"]) and sales >= f["min_sales"]]
    # a fund for just this kind of business first, then the one whose smallest amount is nearest
    out.sort(key=lambda f: (len(f["fields"]) or 99, -f["min"]))
    return out[:MAX_FUNDERS]


def decide(need, facts, all_funders):
    """(the suggestion, None) or (None, the rule that says no)."""
    if facts["sales_months"] < MIN_SALES_MONTHS:
        return None, "sales"
    if facts["days_since_sale"] is None or facts["days_since_sale"] > RECENT_DAYS:
        return None, "stale"
    if facts["book_months"] < MIN_BOOK_MONTHS:
        return None, "books"
    left = gap(need, facts)
    if left <= 0:
        return None, "loan"
    who = fitting(all_funders, need, left, facts["sales"])
    if not who:
        return None, "funder"
    return card(need, left, who, facts), None


def card(need, left, who, facts):
    """What the owner reads before they answer. Figures from the books stay out: the card stands in a chat."""
    others = [(need["tenders"], "tenders"), (need["grants"], "grants"), (need["loan"], "a loan")]
    brings = [name for n, name in others if n > 0]
    fit = ["You're open to investors", "Your books show sales in %d of the last 12 months" % min(12, facts["sales_months"])]
    short = " and ".join([", ".join(brings[:-1]), brings[-1]] if len(brings) > 1 else brings)
    fit.append("%s won't cover it: about %s is short" % (short[0].upper() + short[1:], money(left)) if brings
               else "Tenders, grants or a loan won't bring it")
    return {"title": need["purpose"], "amount": money(need["amount"]), "short": money(left),
            "funders": [{k: f[k] for k in ("key", "name", "short", "about", "asks", "website")} for f in who], "fit": fit}


# The project a yes opens: getting ready, by the business itself. Nothing in it goes out.
TASKS = (
    ("Get the last 12 months of books ready to show", "Sales, costs, what customers owe and what the business owes, from the books."),
    ("Write the business's story on one page", "What it does, who buys, what the money is for and what it brings in."),
    ("Check the company papers", "Registration, who owns which share, tax status, B-BBEE and the big contracts."),
    ("Ask your accountant or attorney what a share is worth", "A person has to do this before any share is offered. A Stick never sets a price for a share."),
    ("Choose which funders to approach", "Your choice. Nothing goes to any of them until you say yes to that message."),
)


def brief(offer, slug):
    """The offer as the project the tenders plugin makes (cmds.project_docs)."""
    return {"title": "Get ready for investors: %s" % offer["title"], "source": slug, "deadline": None, "link": None,
            "documents": None, "tasks": [{"title": t, "when": None, "where": why} for t, why in TASKS]}
