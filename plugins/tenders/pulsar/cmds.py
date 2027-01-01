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

"""Tenders and grants plugin, Pulsar side. Moved unchanged from the agent SDK (agent/pulsar/cmds.py, 2026-12-10).

Commands keep their names (api.sticks.tenders.*): the Sticks app's Tenders screen and the engine's tenders plugin
call them by those names. The Sticks side (tenders_* tools, portal Submit lock) stays in the Sticks engine.

Ray's rules carried here:
- Only the owner sets what to look for and records compliance documents; a Stick may not.
- Accepting a match is a POST (a write), so it runs only after the owner taps Approve.
- A bid is never sent from our platform email: only the owner's own connected mailbox or the portal, each after
  the owner's Approve (Ray 2026-12-07).
"""

import contextlib
import datetime as _dt
import importlib.util as _import_util
import inspect as _inspect
import json
import os as _os
import re
import uuid

from pulsar import sdk_fx_v16 as fx
from pulsar.connector_access import stick_requester as _stick_requester

_R = _inspect.Parameter.empty
TIMEOUT = 25

# -- tender and grant matching (Ray, 29 Nov 2026) ------------------------------------------------------------
# The owner picks categories, provinces and keywords once. The Sticks engine (tender-asks.ts, no model) reads
# tender_matches once a day and posts the best few as the lead Stick's Accept/Decline cards (Ray 2026-12-11: no Stick
# work until Accept, and no flood); the owner's answer comes back through tender_answer. Accept returns a project brief (deadline, briefing reminder, documents). Grants use the same flow.
# Preferences and answers are site defaults (JSON); no new doctype. The feed is the opportunities registry JSON
# (site config opportunities_tenders_url / opportunities_grants_url).

KINDS = ("tender", "grant")
MAX_MATCHES = 20
# Too soon to bid on: closing in fewer days than this is left out (Ray 2026-12-11).
MIN_DAYS_TO_BID = 3
# Closing within this many days marks a match urgent; the engine may raise it outside the daily round.
URGENT_DAYS = 7


class TenderError(Exception):
    """A friendly, user-safe line."""


def _beside(name):
    """A module next to this file: Pulsar loads cmds.py by its path, so a plain import finds none of its neighbours."""
    path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), name + ".py")
    spec = _import_util.spec_from_file_location("sticks_tenders_" + name, path)
    module = _import_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


equity = _beside("equity")
places = _beside("places")
market = _beside("market")


def _kind(kind):
    kind = (kind or "tender").strip().lower()
    if kind not in KINDS:
        raise TenderError("Pick tenders or grants.")
    return kind


def _clean_list(value):
    if isinstance(value, str):
        value = json.loads(value) if value.strip().startswith("[") else value.split(",")
    return sorted({str(v).strip() for v in (value or []) if str(v).strip()})


_PICKS = ("categories", "provinces", "keywords")


def _picks_of(prefs):
    """The picks without the off switch; None when nothing is picked. Every group empty is nothing picked, unless the
    person chose everything (Ray 2026-12-28: "I picked province then removed so they now coming unrestricted"): the
    whole country comes only when somebody chooses it. An off switch alone saves no picks."""
    if not isinstance(prefs, dict) or not any(k in prefs for k in _PICKS):
        return None
    picks = {k: v for k, v in prefs.items() if k != "off"}
    if not any(picks.get(k) for k in _PICKS) and picks.get("everything") is not True:
        return None
    return picks


def _off(prefs):
    """Ray 2026-12-28 (coordinator): an owner turns tenders, or grants, off for one business; the picks are kept."""
    return isinstance(prefs, dict) and prefs.get("off") is True


def _get_json(key, empty):
    raw = fx.db.get_default(key)
    try:
        return json.loads(raw) if raw else empty
    except ValueError:
        return empty


# Where an owner's words are looked for. Most buyers' titles are only a reference number ("Tender Opportunity:
# GT/GDE/045/2026"); what the tender is for stands in its description (Claude Duet, 2026-12-28: on that day's list eight
# telecoms words in three provinces found 1 tender in the titles and 23 with the description).
_WORDS_IN = ("title", "focus_area", "description", "about")


def _word_rule(word):
    """A whole word or phrase, also with s or es after it: "radio" finds "radios" but not "radiographic", "ict" not
    "district", "mast" not "masterclass" (the same list: reading the description by plain substrings found 120 for four
    IT words, whole words 40)."""
    return re.compile(r"(?<![a-z0-9])" + re.escape(word) + r"(?:s|es)?(?![a-z0-9])")


def matches(items, prefs, answered=()):
    """Items that fit the preferences and are not answered yet. Empty filters match all; keywords match any of them as
    a whole word in the title, focus area or description. Closed items are left out."""
    cats = {c.lower() for c in prefs.get("categories") or []}
    provs = {p.lower() for p in prefs.get("provinces") or []}
    words = [_word_rule(w.lower()) for w in prefs.get("keywords") or [] if str(w).strip()]
    out = []
    for it in items or []:
        slug = it.get("slug")
        if not slug or slug in answered or str(it.get("status", "ACTIVE")).upper() not in ("ACTIVE", "OPEN", ""):
            continue
        if cats and str(it.get("category", "")).lower() not in cats:
            continue
        prov = str(it.get("province", "")).lower()
        if provs and prov not in provs and prov != "national":
            continue
        text = " ".join(str(it.get(k) or "") for k in _WORDS_IN).lower()
        if words and not any(w.search(text) for w in words):
            continue
        out.append(it)
    return out


# The buyers' list also carries letters about a tender that is over or under way: regret letters, the names of the bidders,
# awards, cancellations, a longer validity period. Nobody can bid on those, though they have a closing date still ahead. A
# new closing date, an addendum or a re-advert stays: that tender is open. usesticks.com/funding goes by the same words
# (isNotice in agent lib/agent-opportunity-cards.ts), so a change here goes there too.
NOTICE_TITLE = re.compile(
    r"regret|cancel(?:l?ed|l?ation)?\b|validity|names of bidders|\bnames$|bidders(?:\s?list)?$|^publication\b|bids received"
    r"|award(?:ed)?$", re.I)
NOTICE_ABOUT = re.compile("|".join((
    r"\bregret letter", r"^cancel", r"[-–:(]\s*cancel(?:l?ed|l?ation)?\)?[.\s]*$",
    r"^publication of (?:bidders?|names|the names|awards?)\b", r"^bidders list", r"^(?:tender |bid )?validity (?:period )?exten",
    r"^(?:letter to extend|extension of)(?: the)?(?: tender| bid)? validity",
    r"^(?:notice|notification|letter) of (?:the )?(?:intention to |intent to )?awards?\b", r"^award (?:letter|notice)",
    r"^notice of (?:un)?successful", r"^bids received", r"^call for public comments?")), re.I)


def is_notice(item):
    """A row of the tender list that tells about a tender and isn't one (agent queue items 824 and 921)."""
    title = re.sub(r"^(?:#\s*)?(?:Tender Opportunity:)?\s*", "", str(item.get("title") or ""), flags=re.I).strip()
    return bool(NOTICE_TITLE.search(title) or NOTICE_ABOUT.search(str(item.get("about") or "").strip()))


DOCUMENT_LEAD_DAYS = 7  # a document task is due this many days before the closing date, when that is still ahead


def document_tasks(item, profile, today, deadline=None):
    """The platform's own tasks for an accepted tender or grant (Ray 2026-12-18): one "Get <document> ready" for
    each compliance document that is not on file, is out of date by the closing date, or has no copy uploaded yet.
    The Stick plans every other task itself. CIDB counts only for construction, as in compliance_gaps."""
    due = None
    if deadline:
        try:
            lead = _dt.date.fromisoformat(deadline[:10]) - _dt.timedelta(days=DOCUMENT_LEAD_DAYS)
            due = lead.isoformat() if lead.isoformat() >= today else deadline[:10]
        except ValueError:
            due = None
    tasks = []
    for key, label in COMPLIANCE_DOCS:
        if key == "cidb" and "construction" not in str(item.get("category", "")).lower():
            continue
        d = (profile or {}).get(key) or {}
        if not d.get("held"):
            why = "Not on file yet."
        elif d.get("expires") and d["expires"] < today:
            why = "Expired on %s." % d["expires"]
        elif d.get("expires") and deadline and d["expires"] < deadline[:10]:
            why = "Expires on %s, before the closing date." % d["expires"]
        elif not d.get("file_id"):
            why = "No copy uploaded yet. Add it on Your documents."
        else:
            continue
        tasks.append({"title": "Get %s ready" % label, "when": due, "where": why, "document": key})
    return tasks


def project_brief(item, profile=None, today=None, kind="tender"):
    """What an accepted tender or grant becomes: a project with a deadline, a briefing reminder, a task for each
    document still to get ready (when the owner's documents are given) and the listing's documents. The Stick plans
    the rest of the tasks after accept (Ray 2026-12-18: the fixed "Check compliance" and "Prepare and submit the
    pack" tasks are gone). The documents to get ready are a tender's only: a grant's listing names no papers, and
    the tender ones (SARS, CSD, B-BBEE, CIDB) are not what a grant asks for (Ray 2026-12-19: a grant's project showed
    "what is needed for tenders"), so the Stick reads the grant's page and plans its tasks."""
    deadline = item.get("closing_date") or item.get("deadline")
    if not re.match(r"^\d{4}-\d{2}-\d{2}", str(deadline or "")):
        deadline = None
    tasks = []
    if str(item.get("is_there_a_briefing_session", "")).lower() == "yes":
        must = str(item.get("is_it_compulsory", "")).lower() == "yes"
        tasks.append({"title": ("Attend compulsory briefing" if must else "Attend briefing"),
                      "when": item.get("briefing_date_and_time"), "where": item.get("briefing_venue")})
    if profile is not None and _kind(kind) == "tender":
        tasks.extend(document_tasks(item, profile, today or "", deadline))
    return {"title": str(item.get("title", "")).replace("Tender Opportunity: ", "").replace("Grant Opportunity: ", ""),
            "deadline": deadline, "link": item.get("direct_link") or item.get("applying_link"),
            "documents": [f["title"] for f in published_files(item)], "tasks": tasks, "source": item.get("slug")}


# What the buyer published for a tender (2026-12-28: after an accept the Stick was told of the first file only. The brief
# read "tender_documents", which the public list leaves empty; the files are in "documents"). The Stick gets their names
# here and opens them with the engine's tenders_read, which fetches from these addresses and from nowhere else.
MAX_FILES, NAME_MAX = 60, 160


def published_files(item):
    """The files of one listing: [{"title", "url"}], https only, each address once, in the list's own order."""
    files, seen = [], set()
    for f in item.get("documents") if isinstance(item.get("documents"), list) else []:
        url = str(f.get("url") or "").strip() if isinstance(f, dict) else ""
        if not re.match(r"^https://[^\s/@]+/\S+$", url) or len(url) > 2000 or url in seen:
            continue
        seen.add(url)
        files.append({"title": _clip(_known(f.get("title")) or "Document %d" % (len(files) + 1), NAME_MAX), "url": url})
    return files[:MAX_FILES]


def listing_facts(item):
    """What the public list itself says about handing in: shown on the pack beside what the documents say."""
    yes = lambda key: _known(item.get(key)).lower() == "yes"  # noqa: E731
    out = {"title": _known(re.sub(r"^(Tender|Grant) Opportunity:\s*", "", str(item.get("title") or ""), flags=re.I)),
           "about": _clip(_known(item.get("description")) or _known(item.get("about")), 600),
           "number": _known(item.get("tender_number")), "buyer": _known(item.get("institution")),
           "closes": _known(item.get("closing_date")), "place": _known(item.get("place_required")),
           "online": yes("esubmission"), "two_envelopes": yes("two_envelope_submission"),
           "validity_days": _known(item.get("validity_days")),
           "contact": ", ".join(x for x in (_known(item.get(k)) for k in ("contact_person", "telephone", "email")) if x)}
    if yes("is_there_a_briefing_session"):
        out["briefing"] = {"when": _known(item.get("briefing_date_and_time")), "where": _known(item.get("briefing_venue")),
                           "compulsory": yes("is_it_compulsory")}
    return {k: v for k, v in out.items() if v not in ("", None)}


# What a project's page says its tender or grant is about (Ray 2026-12-24: "from inside project a brief of what the
# tender or grant is about should be there"). Taken from the public list as it stands, no model: words in capitals are
# set in small letters, nothing is added. Kept beside the project, because a closed listing leaves the list.
UNKNOWN = frozenset({"", "n/a", "na", "none", "null", "blank", "tbc", "unknown", "unspecified", "general", "not specified"})
ABOUT_MAX, FACT_MAX = 300, 160
CAPITALS = frozenset("AC AI BBBEE CCTV CIDB CNC CSD EIA EPC EPWP ERP GIS GPS HDPE HIV HR HVAC ICT ID IP ISO IT KV KVA LAN LED "
                     "LPG LV MV MW OEM OHS PC PPE PVC QS RFID SABS SANS SAP SCADA SCM SEZ SLA SMS TB TV UPS UPVC USB UV "
                     "VAT VIP VPN WAN".split())
PLACES = ("Bloemfontein Burgersfort Centurion Durban Ekurhuleni Ermelo Gqeberha Johannesburg Kimberley Limpopo Mahikeng Mbombela "
          "Midrand Mpumalanga Mthatha Musina Nelspruit Pietermaritzburg Polokwane Pretoria Rustenburg Sandton Soweto "
          "Thohoyandou Tshwane Vhembe Gauteng Eskom Transnet January February March April June July August September October "
          "November December").split()
NO_TOWN = re.compile(r"\b(see|refer|various|national|region|all|document|tender\w*|site|stations?|institutions?|bid)\b", re.I)


def _known(value):
    """The list's value as one line, or "" when it says nothing ("N/A", "Unspecified")."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return "" if text.lower().strip(".") in UNKNOWN else text


def _clip(text, most):
    return text if len(text) <= most else text[:most - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def _shouts(text):
    letters = re.sub(r"[^A-Za-z]", "", text)
    return len(letters) > 3 and sum(c.isupper() for c in letters) / len(letters) > 0.6


def _calm(text, names=()):
    """A text in capitals in small letters; short names (ICT, PPE), places and [names] keep their capitals."""
    if not _shouts(text):
        return text
    known = {w.lower(): w for n in tuple(names) + tuple(PLACES) for w in re.findall(r"[A-Za-z]{4,}", n) if not n.isupper()}

    def word(m):
        w = m.group(0)
        if w.upper() in CAPITALS or re.search(r"\d", w) or (len(w) > 1 and not re.search(r"[AEIOUY]", w.upper())):
            return w.upper() if w.upper() != "KV" else "kV"
        return known.get(w.lower(), w.lower())
    out = re.sub(r"[A-Za-z0-9][A-Za-z0-9'’]*", word, text)
    return out[:1].upper() + out[1:]


def _town(item):
    """Where the work is: the last name in the listing's address and its province ("Polokwane, Limpopo")."""
    province = _known(item.get("province"))
    parts = [x.strip(" .") for x in _known(item.get("place_required")).split(",")]
    while parts and not re.search(r"[A-Za-z]{3}", parts[-1]):  # the postal code
        parts.pop()
    town = parts[-1] if parts else ""
    if len(town) > 30 or re.search(r"\d", town) or NO_TOWN.search(town) or town.lower() in UNKNOWN | {province.lower(), "kzn", "north end"}:
        town = ""
    if _shouts(town):
        town = town.title()
    return ", ".join(x for x in (town, "" if town and province == "National" else province) if x)


def about(item, kind="tender"):
    """What the project keeps of its listing: {field: text}, only what the list says. ``closes`` and ``briefing`` are
    yyyy-mm-dd with a time where the list has one."""
    def day(value):
        m = re.match(r"\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2})?", str(value or ""))
        return m.group(0) if m else ""
    if _kind(kind) == "grant":
        amount, issuer = _known(item.get("funding_amount")), _known(item.get("organization"))
        if re.match(r"(?:In|To|With|As|When|For|From) (?:[a-z]|the )", issuer):  # the start of an article, not a name
            issuer = ""
        out = {"about": _known(item.get("about") or item.get("description") or item.get("focus_area")),
               "issuer": issuer, "amount": amount if re.search(r"\d", amount) else "",
               "closes": day(item.get("deadline"))}
    else:
        issuer = _known(item.get("institution"))
        where = _town(item)
        words = re.sub(r"^(?:[A-Za-z]+ )?(?=\S*\d)[\w./-]+(?: \d{4})?\s*[:–]\s+", "", _known(item.get("description") or item.get("about")))
        out = {"about": _calm(words, (issuer, where)), "issuer": issuer.title() if _shouts(issuer) and " " in issuer else issuer, "where": where,
               "closes": day(item.get("closing_date"))}
        if str(item.get("is_there_a_briefing_session", "")).lower() == "yes":
            out["briefing"] = day(item.get("briefing_date_and_time"))
            out["must_attend"] = bool(out["briefing"]) and str(item.get("is_it_compulsory", "")).lower() == "yes"
    out = {k: _clip(v, ABOUT_MAX if k == "about" else FACT_MAX) if isinstance(v, str) else v for k, v in out.items()}
    return {k: v for k, v in out.items() if v}


def _keep_about(kind, items, projects=None):
    """Keeps what each project's listing says, for the projects that have none yet: at the accept, and for the ones
    opened before this was kept the next time the list is read. A listing that has closed is gone from the list, so
    such a project stays without. Returns how many were added."""
    projects = _get_json("sticks_%s_projects" % kind, {}) if projects is None else projects
    kept = _get_json("sticks_%s_about" % kind, {})
    new = {i["slug"]: about(i, kind) for i in items if projects.get(i.get("slug")) and i["slug"] not in kept}
    if new:
        fx.db.set_default("sticks_%s_about" % kind, json.dumps(dict(kept, **new)))
    return len(new)


COMPLIANCE_DOCS = (
    ("tax_clearance", "Tax clearance (SARS tax compliance PIN)"),
    ("csd", "CSD registration"),
    ("bbbee", "B-BBEE certificate or affidavit"),
    ("cidb", "CIDB grading"),
)
# What only some tenders ask for (Ray 2026-12-28: "Verify we didn't lose anything"; the older tender app kept these too).
# Kept, handed out for a pack and watched like the others, but never named as missing: a tender that asks for one says so
# in its own documents, and the bid pack's checklist holds it against these.
EXTRA_DOCS = (
    ("coida", "Letter of good standing (COIDA)"),
    ("cipc", "CIPC registration papers"),
    ("rates", "Municipal account"),
    ("financials", "Financial statements"),
    ("bank_letter", "Letter from the bank"),
)
ALL_DOCS = COMPLIANCE_DOCS + EXTRA_DOCS


def _clean_compliance(raw):
    """The owner's documents on file: for each, held (bool), expires (YYYY-MM-DD or none) and an optional note
    such as the CIDB grade or B-BBEE level. Unknown keys are dropped."""
    if isinstance(raw, str):
        raw = json.loads(raw or "{}")
    out = {}
    for key, _label in ALL_DOCS:
        v = (raw if isinstance(raw, dict) else {}).get(key)
        v = v if isinstance(v, dict) else {}
        exp = str(v.get("expires") or "")[:10]
        out[key] = {"held": bool(v.get("held")),
                    "expires": exp if re.match(r"^\d{4}-\d{2}-\d{2}$", exp) else None,
                    "note": str(v.get("note") or "").strip()[:60],
                    "file": str(v.get("file") or "").strip()[:120],
                    "file_id": str(v.get("file_id") or "").strip()[:40],
                    "file_expires": _iso(v.get("file_expires")),
                    "sworn": _iso(v.get("sworn"))}
        if out[key]["sworn"]:  # Ray 2026-12-13: an affidavit we could not read; the owner told us the sworn date
            out[key]["expires"] = _sworn_until(out[key]["sworn"])
            if out[key]["file_expires"]:  # it was worked out from the same day, never read in the file
                out[key]["file_expires"] = out[key]["expires"]
        out[key]["date_check"] = _date_check(out[key])
    return out


def _iso(v):
    """A real day as YYYY-MM-DD, or None (31 February is no day)."""
    v = str(v or "")[:10]
    try:
        return _dt.date.fromisoformat(v).isoformat() if re.match(r"^\d{4}-\d{2}-\d{2}$", v) else None
    except ValueError:
        return None


def _date_check(d):
    """Ray 2026-12-11: the owner types the expiry date, and it is checked against the file read by OCR.
    "match", "mismatch" (the file says file_expires), or "unread" (no date found in the file)."""
    if not d.get("file"):
        return ""
    if not d.get("file_expires"):
        return "unread"
    return "match" if d.get("expires") == d["file_expires"] else "mismatch"


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
_DATE = re.compile(r"(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})|(\d{1,2})[-/. ]([A-Za-z]{3,9}|\d{1,2})[-/., ]+(\d{4})")
_EXPIRY_WORDS = re.compile(r"expir|valid\s*(until|to|till)|valid\s*thru|end\s*date|date\s*of\s*expiry", re.I)


def _dates(text):
    out = []
    for m in _DATE.finditer(text or ""):
        try:
            if m.group(1):
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                d, mon, y = int(m.group(4)), m.group(5), int(m.group(6))
                mo = int(mon) if mon.isdigit() else _MONTHS.get(mon[:3].lower(), 0)
            if 1 <= mo <= 12 and 1 <= d <= 31 and 2000 <= y <= 2100:
                out.append((m.start(), _dt.date(y, mo, d).isoformat()))
        except ValueError:
            continue
    return out


def expiry_in_text(text):
    """The expiry date a document states: the date nearest after an expiry word, else the latest date."""
    found = _dates(text)
    if not found:
        return None
    for w in _EXPIRY_WORDS.finditer(text):
        after = [d for pos, d in found if 0 <= pos - w.end() <= 80]
        if after:
            return after[0]
    if _AFFIDAVIT.search(text):
        return _sworn_until(_sworn_date(text, found))
    return max(d for _pos, d in found)


# Ray 2026-12-13: a B-BBEE sworn affidavit states no expiry. It is valid 12 months from the day it was
# sworn before a commissioner of oaths, so read that date and count from there (_sworn_until).
_AFFIDAVIT = re.compile(r"affidavit|commissioner\s*of\s*oaths|sworn", re.I)
_SWORN_WORDS = re.compile(r"commissioner|sworn|signed|thus\s*done|date", re.I)


def _sworn_date(text, found):
    """The commissioning date: the first date shortly after the last swearing words, else the latest date."""
    best = None
    for w in _SWORN_WORDS.finditer(text):
        after = [d for pos, d in found if 0 <= pos - w.end() <= 120]
        if after:
            best = after[0]
    return best or max(d for _pos, d in found)


def _sworn_until(day):
    """The last day an affidavit sworn on this day is good: a year on, less a day. The B-BBEE Commission's Practice
    Guide 01 of 2022: sworn on 12 August 2022, it expires on 11 August 2023. Only for affidavits; any other paper
    states its own last day."""
    sworn = _dt.date.fromisoformat(day)
    try:
        year_on = sworn.replace(year=sworn.year + 1)
    except ValueError:  # 29 February
        year_on = _dt.date(sworn.year + 1, 3, 1)
    return (year_on - _dt.timedelta(days=1)).isoformat()


def _read_text(name, data):
    """Text of an uploaded PDF, or of a photo through our OCR service. Empty when it cannot be read."""
    try:
        if name.lower().endswith(".pdf"):
            from pulsar.parsers.statement.pdf import extract_pdf_text
            return extract_pdf_text(data) or ""
        from pulsar import parsers
        reader = parsers._OCR["reader"]
        read = reader(data) if reader else ""
        return (read.get("text") if isinstance(read, dict) else read) or ""
    except Exception:
        return ""


# The grant list also carries articles of the site it is read from: answers to questions ("How do I find grants for women
# entrepreneurs?") and example proposals. On 2026-12-26 they were 276 of its 1,060 rows, and most of those without a
# closing date, so they were raised as grants too.
ARTICLE_PAGE = re.compile(r"^https?://[^/]+/(?:questions-and-answers|sample-proposals)/", re.I)


def is_article(item):
    """A row of the grant list that is something to read, not money to apply for."""
    return str(item.get("title") or "").strip().endswith("?") or bool(ARTICLE_PAGE.match(str(item.get("source") or "")))


def _our_country():
    """Two letters of the business's own country, or "" when its records don't say."""
    try:
        company = _company()
        return places.code_of(fx.db.get_value("Company", company, "country") if company else fx.db.get_default("country"))
    except Exception:  # then only what is open to everybody, or names no country, is offered (places.open_to)
        fx.log_error("grant country", fx.get_traceback())
        return ""


ONLY_HERE = "We only know public tenders in South Africa for now. Grants are for other countries too."


NO_COUNTRY = "This business's records don't name its country, so only grants that are open to every country, or name none, are shown."


def _tenders_for_us():
    """Whether the tender list is any use to this business: all of it is South African public work. One whose records
    don't name its country is served as before."""
    return _our_country() in ("", "ZA")


def for_us(items, country):
    """The grants a business in this country may apply for (Ray 2026-12-26: he was offered grants for Indian and
    Portuguese startups). One for another place is left out. One whose listing names no country counts as
    open to all, in its own place in the list, and carries open_to "unclear", so that its card can say so."""
    said = [dict(i, open_to=places.open_to(i, country)) for i in items if not is_article(i)]
    name = places.name_of(country)
    if name:  # on the card, in the owner's sight, beside why it fits their picks
        said = [dict(i, fit_reasons=["Open to businesses in %s" % name] + (
            ["Matches your work in %s" % str(i["category"]).lower()] if i.get("category") else [])) if i["open_to"] == "yes" else i
                for i in said]
    return [i for i in said if i["open_to"] != "no"]


def compliance_gaps(item, profile, today, kind="tender"):
    """Step 4: what the owner is missing for one tender, as short lines. CIDB counts only for construction. A
    document that lapses before the closing date (or is already lapsed) counts as missing. Empty list means ready.
    A grant has none: these are tender papers, and a grant's listing names none of its own (Ray 2026-12-19)."""
    if _kind(kind) != "tender":
        return []
    deadline = item.get("closing_date") or item.get("deadline")
    deadline = str(deadline)[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", str(deadline or "")) else None
    gaps = []
    for key, label in COMPLIANCE_DOCS:
        if key == "cidb" and "construction" not in str(item.get("category", "")).lower():
            continue
        d = (profile or {}).get(key) or {}
        if not d.get("held"):
            gaps.append("No %s on file" % label)
        elif d.get("expires") and d["expires"] < today:
            gaps.append("%s expired on %s" % (label, d["expires"]))
        elif d.get("expires") and deadline and d["expires"] < deadline:
            gaps.append("%s expires on %s, before the closing date" % (label, d["expires"]))
    return gaps + not_for_us(item, profile, today)


# The classes of work of the Construction Industry Development Board, as they stand behind a grade ("7GB", "3CE PE").
_GRADE = re.compile(r"\b([1-9])\s*(CE|GB|ME|EP|EB|SB|SC|SD|SE|SF|SG|SH|SI|SJ|SK|SL|SM|SN|SO|SQ)\b")  # capitals: "grade 5 so"


def _grades(text):
    return [(int(n), c) for n, c in _GRADE.findall(str(text or ""))]


def not_for_us(item, profile, today):
    """What the listing's own words ask and the business hasn't got, for the card's "Missing" line (the older tender app
    held a find against the business before anybody spent time on it; Ray 2026-12-28). Only what stands there:
    - a CIDB grade, against the grade the owner wrote beside "CIDB grading". A list of grades is met by any of them;
    - a compulsory briefing that is over: only for the brief of a tender accepted late, since one like that is no
      longer offered (briefing_missed)."""
    out = []
    lines = re.split(r"[\n.;]", " . ".join(str(item.get(k) or "") for k in ("title", "description", "about")))
    asked = [g for line in lines if re.search(r"\bcidb\b|\bgrad(?:e|ing)\b", line, re.I) for g in _grades(line)]
    held = _grades(str(((profile or {}).get("cidb") or {}).get("note") or "").upper())
    if asked and held and not any(have >= want and work == kind for have, work in held for want, kind in asked):
        names = " or ".join(dict.fromkeys("%d%s" % g for g in asked[:4]))
        out.append("It asks for CIDB %s, and yours is %s" % (names, " and ".join("%d%s" % g for g in held)))
    b = briefing_of(item)
    if b and b["must"] and "2000" < str(b.get("when") or "")[:10] < str(today)[:10]:  # the list writes year 1 for "unknown"
        out.append("Its compulsory briefing was on %s" % _day_words(_moment(b["when"]), timed=False))
    return out


def _compliance():
    return _clean_compliance(_get_json("sticks_tender_compliance", {}))


def _today():
    return str(fx.nowdate())[:10]


# The public registry the usesticks.com/funding pages read (Ray 2026-12-08). Site config may point elsewhere;
# without it the sheet still offers every category instead of only the provinces the app knows (Ray 2026-12-09).
FEED_URL = "https://raw.githubusercontent.com/RokctAI/opportunities/main/published/api/%ss.json"


# Ray 2026-12-11: grants arrive as category "General", so the sheet had nothing to offer. The category is worked
# out from the listing's own words (title, focus area, about); the first topic that fits wins.
TOPICS = (
    ("Agriculture & food", ("agri", "farm", "food", "crop", "livestock", "fish", "aqua", "agro", "castor", "bsf")),
    ("Technology & innovation", ("tech", "digital", "innovat", "software", "startup", "start-up", " ai ", "data", "ict", "prototyp", "accelerator", "commerciali", "r/d", "r&d", "challenge")),
    ("Climate & environment", ("climate", "environment", "circular", "waste", "green", "biodivers", "conservation", "marine", "ocean", "seabed", "carbon")),
    ("Energy", ("energy", "solar", "renewable", "electric", "power")),
    ("Water & sanitation", ("water", "sanitation", "wash ")),
    ("Health", ("health", "medical", "clinic", "ebola", "diagnost", "disease", "nutrition", "hiv", "mental")),
    ("Education & skills", ("educat", "school", "skill", "training", "scholar", "learn", "youth employ")),
    ("Arts, media & culture", ("art", "film", "music", "media", "creative", "culture", "animation", "game", "screen", "language", "heritage")),
    ("Women & youth", ("women", "girl", "gender", "youth", "young")),
    ("Research", ("research", "fellowship", "study", "science")),
    ("Community & social impact", ("community", "social", "civil society", "human rights", "democra", "ngo", "reform", "aboriginal", "indigenous")),
    ("Small business growth", ("business", "sme", "msme", "entrepreneur", "enterprise", "trade", "export", "shopfront", "tourism", "hospitality", "manufactur", "town centre", "downtown", "pitch", "investment")),
)


def _topic(item):
    text = " ".join(str(item.get(k) or "") for k in ("title", "focus_area", "about", "description")).lower()
    for name, words in TOPICS:
        if any(re.search(r"\b" + re.escape(w.strip()), text) for w in words):
            return name
    return "Other"


def _with_category(item):
    cat = str(item.get("category") or "").strip()
    if not cat or cat.lower() in ("general", "unspecified", "n/a"):
        item = dict(item, category=_topic(item))
    return item


def _feed(kind):
    url = fx.conf.get("opportunities_%ss_url" % kind) or FEED_URL % kind
    r = fx.requests.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    rows = r.json()
    rows = rows if isinstance(rows, list) else rows.get("items", [])
    return [_with_category(i) for i in rows if isinstance(i, dict)]


def _tender_friendly(fn):
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except TenderError as e:
            return {"status": "error", "message": str(e)}
        except Exception:
            fx.log_error("tender matching", fx.get_traceback())
            return {"status": "error", "message": "We could not load the list. Please try again."}
    run.__name__ = fn.__name__
    run.__wrapped__ = fn
    return run


def _signed_in():
    user = fx.session.user
    if not user or user == "Guest":
        raise TenderError("Please sign in first.")
    return user


def choices(items):
    """What the preference sheet offers: categories most used first, provinces by name (National always matches,
    so it is not offered)."""
    cats, provs = {}, set()
    for it in items or []:
        c = str(it.get("category") or "").strip()
        if c:
            cats[c] = cats.get(c, 0) + 1
        p = str(it.get("province") or "").strip()
        if p and p.lower() != "national":
            provs.add(p)
    return {"categories": sorted(cats, key=lambda c: (-cats[c], c)), "provinces": sorted(provs)}


def _enter_space(stack, space, write=False):
    """Work in the picked space (Ray 2026-12-18: "in tender settings i can make filters for each tenant"): space is
    the key of a business the person manages, from Pulsar's api.sticks.spaces. Pulsar checks they may work there
    (pulsar.space_calls) and the picks are kept in that business's own rows. No space: the business signed in at.

    At the platform address no business is signed in at, so a call without a space is refused there ("Pick a business
    first."), never kept in the platform's own rows. Why fixed (Claude Duet, 2026-12-28, Ray: "Tenders still can't be
    set per business"): the app sent no space when its screen opened, and the picks it saved went to the platform's
    rows, which no business's Stick reads."""
    named = bool(str(space or "").strip())
    try:
        from pulsar import space_calls
    except ImportError:  # a Pulsar without spaces: one business per site
        if not named:
            return None
        raise TenderError("You do not manage that space.") from None
    try:
        return stack.enter_context(space_calls.entered(space, write=write))
    except space_calls.SpaceRefused as e:
        raise TenderError(str(e)) from None


@_tender_friendly
def tender_prefs_get(kind="tender", space=None):
    """The saved picks, and the choices the sheet offers (empty when the list is not set up or cannot load)."""
    _signed_in()
    kind = _kind(kind)
    with contextlib.ExitStack() as stack:
        key = _enter_space(stack, space)
        stored = _get_json("sticks_%s_prefs" % kind, {})
    try:
        offered = choices([i for i in _feed(kind) if not (kind == "grant" and is_article(i))])
    except Exception:
        offered = {"categories": [], "provinces": []}
    out = {"kind": kind, "prefs": _picks_of(stored) or {}, "choices": offered, "off": _off(stored)}
    return dict(out, space=key) if key else out


@_tender_friendly
def tender_prefs_set(kind="tender", categories=None, provinces=None, keywords=None, space=None, off=None,
                     everything=None):
    """Only the person sets preferences, on their screen; a Stick may not. off alone switches the kind off or on for
    the business and keeps the picks; picks alone keep the switch as it is. With every group empty nothing comes,
    unless everything is chosen; a pick in any group drops everything."""
    user = _signed_in()
    if _stick_requester(user) is not None:
        raise TenderError("Only you can change what to look for.")
    kind = _kind(kind)
    only_switch = off is not None and categories is None and provinces is None and keywords is None
    with contextlib.ExitStack() as stack:
        key = _enter_space(stack, space, write=True)
        stored = _get_json("sticks_%s_prefs" % kind, {})
        if only_switch:
            prefs = dict(_picks_of(stored) or {})
        else:
            prefs = {"categories": _clean_list(categories), "provinces": _clean_list(provinces),
                     "keywords": _clean_list(keywords)}
            if kind == "tender" and any(prefs.values()) and not _tenders_for_us():
                raise TenderError(ONLY_HERE)
            if not any(prefs.values()) and str(everything).strip().lower() in ("1", "true", "yes", "on"):
                prefs["everything"] = True
        now_off = _off(stored) if off is None else str(off).strip().lower() in ("1", "true", "yes", "on")
        fx.db.set_default("sticks_%s_prefs" % kind, json.dumps(dict(prefs, off=True) if now_off else prefs))
    out = {"status": "saved", "kind": kind, "prefs": _picks_of(prefs) or {}, "off": now_off}
    return dict(out, space=key) if key else out


def _days_left(item, today):
    """Whole days from today to the closing date, or None when the item has no readable date."""
    d = str(item.get("closing_date") or item.get("deadline") or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        return None
    try:
        return (_dt.date.fromisoformat(d) - _dt.date.fromisoformat(today[:10])).days
    except ValueError:
        return None


def ranked(found, feedback, today):
    """Best first (Ray 2026-12-11): drops what closes too soon to bid on, then ranks by fit (categories the owner
    keeps declining sink; accepted ones rise) and closing date (soonest that can still be bid on first; no date last).
    Each kept item gets days_left and urgent."""
    out = []
    for it in found:
        left = _days_left(it, today)
        if left is not None and left < MIN_DAYS_TO_BID:
            continue
        cat = str(it.get("category", "")).lower()
        fit = (feedback.get(cat) or {}).get("accept", 0) - (feedback.get(cat) or {}).get("decline", 0)
        out.append((-fit, left if left is not None else 10 ** 6, dict(it, days_left=left, urgent=left is not None and left <= URGENT_DAYS)))
    out.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in out]


GRANT_TIDY_FLAG = "sticks_grant_document_tasks_tidied"


def _tidy_grant_projects():
    """Grant projects opened before 2026-12-19 got the tender papers as "Get <document> ready" tasks. Once per
    business, each such task that is still open on a grant's project is set to Cancelled: the record stays, and the
    app leaves cancelled tasks out. A task the owner or a Stick moved on (Working, Completed) is left alone. Returns
    how many were cancelled."""
    if fx.db.get_default(GRANT_TIDY_FLAG) or not fx.db.exists("DocType", "Task"):
        return 0
    projects = [p for p in _get_json("sticks_grant_projects", {}).values() if p]
    subjects = ["Get %s ready" % label for _key, label in COMPLIANCE_DOCS]
    done = 0
    if projects:
        rows = fx.get_all("Task", filters={"project": ["in", projects], "subject": ["in", subjects], "status": "Open"},
                          fields=["name"])
        for r in rows:
            fx.db.set_value("Task", r["name"], "status", "Cancelled")
            done += 1
    fx.db.set_default(GRANT_TIDY_FLAG, "1")
    return done


def _fit_among(kind, prefs, slugs):
    """Which of these finds, already raised as open cards, fit the picks as they are now (Ray 2026-12-28: "Il need the
    app now as now il get flooded with tenders for one business"). The engine takes the unfit ones off the Asks list and
    raises them again once a widened pick fits them while they are open. unfit names only what the picks leave out:
    one that closed, left the list or was answered or declined is in neither list, so its card is left as it is. A
    tender whose compulsory briefing is over is unfit too, and fits again when its listing moves the briefing. With
    no picks saved nothing fits, as nothing is raised then. Without tenders here (ONLY_HERE) neither list is given."""
    if kind == "tender" and not _tenders_for_us():
        return {"kind": kind, "message": ONLY_HERE}
    prefs = None if _off(prefs) else _picks_of(prefs)
    wanted = set(slugs)
    answered = _get_json("sticks_%s_answers" % kind, {})
    numbers = set(_get_json("sticks_%s_declined_numbers" % kind, []))
    listed = [i for i in _feed(kind) if i.get("slug") in wanted] if wanted else []
    still = [i for i in listed if i["slug"] not in answered
             and str(i.get("tender_number") or "").strip().lower() not in numbers
             and not (kind == "tender" and is_notice(i))
             and str(i.get("status", "ACTIVE")).upper() in ("ACTIVE", "OPEN", "")]
    fits = matches(still, prefs, ()) if prefs is not None else []
    if kind == "tender":  # raised while there was still time for its compulsory briefing, which is over now
        wall = fx.wall_now()
        fits = [i for i in fits if not briefing_missed(i, wall)]
    if kind == "grant":  # a card raised before its list named the countries, or an article, goes too
        fits = for_us(fits, _our_country())
    kept = {i["slug"] for i in fits}
    found = ranked(fits, _get_json("sticks_%s_feedback" % kind, {}), _today())
    profile, today = _compliance(), _today()
    return {"kind": kind, "fit": [dict(it, compliance_gaps=compliance_gaps(it, profile, today, kind)) for it in found],
            "unfit": [i["slug"] for i in still if i["slug"] not in kept]}


@_tender_friendly
def tender_matches(kind="tender", among=None):
    """The best new finds for the picks; with among (slugs of open cards), which of those still fit them."""
    _signed_in()
    kind = _kind(kind)
    if among is not None:
        return _fit_among(kind, _get_json("sticks_%s_prefs" % kind, None), _clean_list(among))
    if kind == "grant":
        try:
            _tidy_grant_projects()
        except Exception:  # tidying never stops the look
            fx.log_error("grant project tidy", fx.get_traceback())
    stored = _get_json("sticks_%s_prefs" % kind, None)
    if _off(stored):
        return {"kind": kind, "matches": [], "off": True, "message": "Turned off for this business."}
    prefs = _picks_of(stored)
    if prefs is None:
        return {"kind": kind, "matches": [], "message": "Choose what to look for first."}
    if kind == "tender" and not _tenders_for_us():
        return {"kind": kind, "matches": [], "message": ONLY_HERE}
    answered = _get_json("sticks_%s_answers" % kind, {})
    profile, today = _compliance(), _today()
    numbers = set(_get_json("sticks_%s_declined_numbers" % kind, []))
    wall = fx.wall_now()
    listed = _feed(kind)
    try:
        _keep_about(kind, listed)
    except Exception:  # nor does keeping what the projects are about
        fx.log_error("project about", fx.get_traceback())
    fresh = [i for i in listed if str(i.get("tender_number") or "").strip().lower() not in numbers
             and not (kind == "tender" and (is_notice(i) or briefing_missed(i, wall)))]
    found = ranked(matches(fresh, prefs, answered), _get_json("sticks_%s_feedback" % kind, {}), today)
    home = _our_country() if kind == "grant" else ""
    if kind == "grant":
        found = for_us(found, home)
    shown = [dict(it, compliance_gaps=compliance_gaps(it, profile, today, kind)) for it in found[:MAX_MATCHES]]
    out = {"kind": kind, "matches": shown, "more": max(0, len(found) - MAX_MATCHES)}
    return dict(out, message=NO_COUNTRY) if kind == "grant" and not home else out


@_tender_friendly
def tender_compliance_get(space=None):
    """The owner's compliance documents on file (step 4). With space, the documents of that business, which a
    platform admin picks on the same screen as its picks (Ray 2026-12-18: settings belong to each business)."""
    _signed_in()
    with contextlib.ExitStack() as stack:
        key = _enter_space(stack, space)
        out = {"documents": _compliance(), "labels": dict(ALL_DOCS)}
    return dict(out, space=key) if key else out


@_tender_friendly
def tender_compliance_set(documents=None, space=None):
    """Only the person records their documents, on their screen; a Stick may not. With space, that business's."""
    user = _signed_in()
    if _stick_requester(user) is not None:
        raise TenderError("Only you can change your documents.")
    with contextlib.ExitStack() as stack:
        key = _enter_space(stack, space, write=True)
        docs = _save_compliance(documents)
    out = {"status": "saved", "documents": docs}
    return dict(out, space=key) if key else out


def _save_compliance(documents):
    sent = json.loads(documents or "{}") if isinstance(documents, str) else documents
    docs = _clean_compliance(sent)
    old = _compliance()
    for key, _label in EXTRA_DOCS:  # an app from before these sends the first four only: the others stay as they are
        if not (isinstance(sent, dict) and key in sent):
            docs[key] = dict(old[key])
    for key, d in docs.items():  # the app sends the file name; the stored file id stays with it
        prev = old.get(key) or {}
        same = d["file"] and d["file"] == prev.get("file")
        d["file_id"] = prev.get("file_id", "") if same else ""
        d["file_expires"] = prev.get("file_expires") if same else None
        if d["sworn"] and d["file_expires"] and not prev.get("sworn"):
            # The app sends the old affidavit's day along with a newer file of the same name, whose date was read.
            d["sworn"], d["expires"] = None, d["file_expires"]
        if d["sworn"] and same:  # the owner's sworn date stands in for the date we could not read
            d["file_expires"] = d["expires"]
        if not d["file_id"]:
            d["file"] = ""
        d["date_check"] = _date_check(d)
    fx.db.set_default("sticks_tender_compliance", json.dumps(docs))
    return docs


@_tender_friendly
def tender_answer(slug, answer, kind="tender"):
    """accept or decline one match. Accept creates the Project with its Tasks and returns the brief with its name."""
    _signed_in()
    kind = _kind(kind)
    answer = (answer or "").strip().lower()
    if answer not in ("accept", "decline"):
        raise TenderError("Answer accept or decline.")
    answers = _get_json("sticks_%s_answers" % kind, {})
    if slug in answers:
        return {"status": "already", "answer": answers[slug]}
    item = next((i for i in _feed(kind) if i.get("slug") == slug), None)
    if answer == "decline":  # remembered for good by tender number too, so a re-published one never comes back
        number = str((item or {}).get("tender_number") or "").strip().lower()
        if number:
            declined = _get_json("sticks_%s_declined_numbers" % kind, [])
            if number not in declined:
                declined.append(number)
                fx.db.set_default("sticks_%s_declined_numbers" % kind, json.dumps(declined))
    if item is not None:  # every answer is feedback: categories the owner keeps declining sink in the ranking
        feedback = _get_json("sticks_%s_feedback" % kind, {})
        cat = str(item.get("category", "")).lower()
        counts = feedback.setdefault(cat, {})
        counts[answer] = counts.get(answer, 0) + 1
        fx.db.set_default("sticks_%s_feedback" % kind, json.dumps(feedback))
    if answer == "accept" and item is None:
        raise TenderError("That %s is no longer listed." % kind)
    if answer == "decline":
        answers[slug] = answer
        fx.db.set_default("sticks_%s_answers" % kind, json.dumps(answers))
        return {"status": "declined", "project": None}
    return {"status": "accepted", "project": _open_project(item, slug, kind)}


def _open_project(item, slug, kind):
    """Records the accept and opens its Project with the platform's tasks. Returns the brief, whose name is the
    Project's (None when no project could be made: the accept is kept either way)."""
    profile, today = _compliance(), _today()
    brief = project_brief(item, profile, today, kind)
    brief["compliance_gaps"] = compliance_gaps(item, profile, today, kind)
    name = _make_project(brief, kind)
    answers = _get_json("sticks_%s_answers" % kind, {})
    answers[slug] = "accept"
    fx.db.set_default("sticks_%s_answers" % kind, json.dumps(answers))
    brief["name"] = name
    if name:
        projects = _get_json("sticks_%s_projects" % kind, {})
        projects[slug] = name
        fx.db.set_default("sticks_%s_projects" % kind, json.dumps(projects))
        _keep_about(kind, [item], projects)
    return brief


@_tender_friendly
def tender_open_project(slug, kind="tender"):
    """Opens the project of a tender or grant the owner accepted earlier but that has none (Ray 2026-12-18: "all
    tenders and grants I accepted"). Accepts made before 2026-12-18 failed and made no project; the engine keeps
    each accept and sends it here once. Safe to call again: a project that exists is kept, one that the owner deleted
    stays away (gone), a declined one is refused, and feedback is not counted twice. One that has left the feed
    (closed) answers gone."""
    _signed_in()
    kind = _kind(kind)
    if _get_json("sticks_%s_answers" % kind, {}).get(slug) == "decline":
        raise TenderError("That %s was declined." % kind)
    have = _get_json("sticks_%s_projects" % kind, {}).get(slug)
    if have and fx.db.exists("Project", have):
        return {"status": "already", "name": have}
    if have:  # there was one, and its owner deleted it (api.projects.delete_project)
        return {"status": "gone", "name": None}
    item = next((i for i in _feed(kind) if i.get("slug") == slug), None)
    if item is None:
        return {"status": "gone", "name": None}
    brief = _open_project(item, slug, kind)
    return {"status": "opened" if brief["name"] else "no_project", "name": brief["name"], "title": brief.get("title")}


# -- a tender's briefing is for a person ------------------------------------------------------------------------
# Ray 2026-12-24: "If tender has briefing can't that task go to mine?" A person has to be there, so the project's own
# briefing task becomes the owner's: with a client_id and the owner's name it is one of their personal tasks
# (productivity's list_personal_tasks) and stays in the project too, so it is ticked once for both. The Sticks engine
# calls tender_briefings right after an accept and at each hourly look, in the owner's name. That one call also gives
# the owner the briefings still ahead of tenders accepted before, follows a listing that moves its briefing, and says
# once when a reminder is due.

BRIEFING_SUBJECTS = ("Attend compulsory briefing", "Attend briefing")  # what project_brief names it
BRIEFING_ID = "briefing-"  # how a briefing's client_id starts; productivity sends these at every pull while ahead
# "Link on the tender document" and "Meeting ID: 322 190 ..." are online too; "12 Link Road" is a street.
ONLINE = re.compile(r"\b(?:teams|zoom|webex|google meet|online|virtual(?:ly)?|meeting id|passcode|join (?:the )?meeting"
                    r"|link(?!\s+(?:road|rd|street|str|st|ave|avenue|drive|dr|lane|way|building|house|centre|center)\b))\b", re.I)
JOIN_ID = re.compile(r"\b(?:meeting|teams) id\b\W*\d[\d ]{7,}", re.I)  # enough to join with, without a link
MEETING = re.compile(r"https://(?:[\w-]+\.)*(?:teams\.microsoft\.com|teams\.live\.com|zoom\.us|meet\.google\.com|webex\.com)/[^\s<>\"]+", re.I)
OVER = ("Completed", "Cancelled")


def _moment(value):
    """A listing's or a task's time as a datetime, or None. A bare date is that day at 00:00."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?", str(value or ""))
    try:
        return _dt.datetime.fromisoformat("%s %s" % (m.group(1), m.group(2) or "00:00")) if m else None
    except ValueError:
        return None


def _day_words(at, timed=True):
    """Thu 14 Jan, 10:00"""
    return "%s %d %s" % (at.strftime("%a"), at.day, at.strftime("%b")) + (at.strftime(", %H:%M") if timed else "")


def briefing_of(item):
    """The listing's briefing: {when, where, link, online, must, title}, or None when it has none. ``when`` is
    "yyyy-mm-dd hh:mm", a bare date, or "" when the listing gives no date. ``link`` is a meeting's own address only.
    ``no_link`` says what an online one without it has: "id" (a meeting ID to join with), "web" (an address that is no
    known meeting's, which is never passed on) or "none"."""
    if str(item.get("is_there_a_briefing_session", "")).lower() != "yes":
        return None
    at = _moment(item.get("briefing_date_and_time"))
    venue = _known(item.get("briefing_venue"))
    found = MEETING.search("%s %s" % (_known(item.get("briefing_teams_link")), venue))
    where = _clip(re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", venue)).strip(" ,;:-"), FACT_MAX)
    title = about(item).get("about") or _known(item.get("title")).replace("Tender Opportunity: ", "")
    web = bool(re.search(r"https?://", venue, re.I))
    online = bool(found or ONLINE.search(venue) or (web and not where))
    no_link = "" if found or not online else "id" if JOIN_ID.search(venue) else "web" if web else "none"
    return {"when": str(item.get("briefing_date_and_time")).strip()[:16].replace("T", " ") if at else "", "where": where,
            "link": found.group(0) if found else "", "online": online, "no_link": no_link,
            "must": str(item.get("is_it_compulsory", "")).lower() == "yes", "title": _clip(title, 80)}


def _remind_at(when, now):
    """The morning before, or two hours before when that has passed. None when both have, or there is no date."""
    at = _moment(when)
    if at is None:
        return None
    choices = [_dt.datetime.combine(at.date() - _dt.timedelta(days=1), _dt.time(9))]
    if len(when) > 10:
        choices.append(at - _dt.timedelta(hours=2))
    return next((c for c in choices if c > now), None)


def _ahead(when, now):
    """Whether a briefing is still to come. One without a time counts until its day is over, one without a date always."""
    at = _moment(when)
    return at is None or (at > now if len(when) > 10 else at.date() >= now.date())


def briefing_missed(item, now):
    """A tender nobody can bid on any more though it is still open: its compulsory briefing is over (Ray 2027-01-01: "when
    tender is not closed yet but its compulsary briefing is passed, it should not be offered"). now is the business's
    wall time (fx.wall_now), as the listing's times are. A briefing whose day the listing doesn't give (N/A, or the
    list's year 1) is never over, and one at 00:00 has a day only."""
    b = briefing_of(item)
    if not b or not b["must"] or b["when"] < "2000":
        return False
    return not _ahead(b["when"][:10] if b["when"].endswith(" 00:00") else b["when"], now)


def _buyer(item):
    """Whom the listing names for questions: "Jane Buyer, 015 555 0100, jane@buyer.example", or ""."""
    return _clip(", ".join(x for x in (_known(item.get(k)) for k in ("contact_person", "telephone", "email")) if x), FACT_MAX)


def _not_on_the_listing(b, item):
    """What the listing leaves out that somebody needs to be at the briefing, and where to get it; "" when nothing."""
    ask = "ask the buyer" + (": " + _buyer(item) if _buyer(item) else "")
    look = ("look in the tender's documents or " if published_files(item) else "") + ask
    if not b["when"]:
        return "The listing gives no date%s, so %s." % (" and no link" if b["no_link"] in ("none", "web") else "", look)
    if b["no_link"] == "id":
        return "The listing gives no link. Join with the meeting ID and passcode, in the meeting's own app."
    if b["no_link"] == "web":
        return "The listing's link isn't a meeting address we know, so check it with the buyer before you open it. To get the right one, %s." % look
    return "The listing gives no link. To get it, %s." % look if b["no_link"] else ""


def briefing_task(b, now, item):
    """The fields of the owner's task. The list on the phone shows the title only and the page its steps, so the date
    is in the title, and the place, and whether they must be there, in the one step. An online briefing without a link
    says so, and where to get it (Ray 2027-01-01: "briefings that are online how are they being handled?")."""
    closes = str(item.get("closing_date") or "")
    at, timed = _moment(b["when"]), len(b["when"]) > 10
    must = "Compulsory" if b["must"] else "Optional"
    subject = "%s briefing, %s: %s" % (must, _day_words(at, timed) if at else "no date given", b["title"])
    where = b["where"] or ("the link is below" if b["link"] else "check the listing's link first" if b["no_link"] == "web" else "the listing doesn't say where")
    if at is None:
        step = "Find out when it is. Where: %s" % where
    else:
        step = "%s%s: %s" % ("Join online" if b["online"] else "Be there", at.strftime(" at %H:%M") if timed else "", where)
    notes = ["The listing says you must attend. A bid can be refused when nobody from the business was there."
             if b["must"] else "You may skip this one: the listing says it isn't compulsory."]
    if _not_on_the_listing(b, item):
        notes.append(_not_on_the_listing(b, item))
    if b["link"]:
        notes.append("Join at %s" % b["link"])
    # A task may not end after its project, so a date the listing sets past its own closing date stays in the title only.
    remind = _remind_at(b["when"], now)
    fits = at is not None and not (closes and str(at.date()) > closes[:10])
    return {"subject": subject[:140], "description": " ".join([step + "."] + notes), "priority": "High" if b["must"] else "Medium",
            "exp_end_date": at.strftime("%Y-%m-%d %H:%M:00") if fits else None, "remind_at": remind and str(remind),
            "reminder_fired": 0, "is_private": 0,
            "subtasks": [{"subject": step[:140], "is_done": 0, "duration_seconds": 0, "instruction": " ".join(notes)}]}


def _owner_account(email):
    """The account name the owner's own tasks are kept under: the one their app signs in with."""
    from pulsar import account_email, connector_access, tenancy
    if not connector_access.works_here(email):
        raise TenderError("That person no longer works here.")
    own = email if tenancy.enabled() else connector_access.kept_under(email)
    return account_email.find(fx._reg().store, own) or own


def _put(doc, fields):
    for key, value in fields.items():
        if key == "subtasks":
            doc.set(key, value)
        else:
            setattr(doc, key, value)


def _give_briefing(slug, item, project, owner, now):
    """Makes the project's briefing task the owner's, or makes the task when the project has none. Returns what to
    keep, or None when there is nothing to give: no briefing, one that is over, or a tender whose project is gone."""
    b = briefing_of(item)
    if b is None or not _ahead(b["when"], now) or (project and not fx.db.exists("Project", project)):
        return None
    rows = fx.get_all("Task", filters={"project": project, "subject": ["in", list(BRIEFING_SUBJECTS)]},
                      fields=["name", "status"]) if project else []
    if any(r.get("status") in OVER for r in rows):
        return None
    fields = briefing_task(b, now, item)
    mine = {"owner": owner, "client_id": BRIEFING_ID + uuid.uuid4().hex}
    if rows:
        doc = fx.get_doc("Task", rows[0]["name"])
        _put(doc, dict(fields, **mine))
        doc.save(ignore_permissions=True)
    else:
        new = dict(fields, doctype="Task", status="Open", **mine)
        if project:
            new.update(project=project, company=fx.db.get_value("Project", project, "company"))
        doc = fx.get_doc(new).insert(ignore_permissions=True)
    return dict(b, task=doc.name, told="")


def _still_here(person):
    """Whether person, whose briefing it is, can go: they have an account in this business, and it isn't switched off."""
    from pulsar import connector_access
    return bool(person) and connector_access.works_here(person)


def _look_at_briefing(row, item, now, owner):
    """What happened to a briefing somebody has: "changed" when the listing moved it, "reminder" when it is time to
    say so, "given" when the person who had it has left and it is the owner's now, else "". A task that they ticked or
    deleted is left alone."""
    task = next(iter(fx.get_all("Task", filters={"name": row["task"]}, fields=["name", "owner", "status", "remind_at"], limit=1)), None)
    if task is None or task.get("status") in OVER:
        return ""
    b = briefing_of(item) if item else None
    if task.get("owner") != owner and not _still_here(task.get("owner")) and _ahead(row.get("when"), now):
        doc = fx.get_doc("Task", row["task"])
        _put(doc, {"owner": owner, "client_id": BRIEFING_ID + uuid.uuid4().hex})
        doc.save(ignore_permissions=True)
        row.pop("who", None)
        row["told"] = ""
        return "given"
    if b and b["when"] and _ahead(b["when"], now) and any(b[k] != row.get(k) for k in ("when", "where", "link", "must")):
        doc = fx.get_doc("Task", row["task"])
        _put(doc, briefing_task(b, now, item))
        doc.save(ignore_permissions=True)
        row.update(b, told="")
        return "changed"
    due = _moment(task.get("remind_at"))  # the owner may have moved it
    if due is None or due > now or str(due) == row.get("told") or not row.get("when") or not _ahead(row["when"], now):
        return ""
    row["told"] = str(due)
    fx.db.set_value("Task", row["task"], "reminder_fired", 1)
    return "reminder"


@_tender_friendly
def tender_briefings(now=None):
    """The briefings of this business's accepted tenders, given to its owner (see above). Only the engine's own code
    calls it, as the business's chief of staff and signed for the owner. ``now`` is the business's own time. Returns
    {briefings: [{slug, state, title, when, where, link, online, must, no_link}]}: state is "given", "changed" or "reminder", and
    a briefing with nothing new is left out."""
    asked = _stick_requester(_signed_in())
    if not asked:
        raise TenderError("Only a tender's owner is given its briefing.")
    if not fx.db.exists("DocType", "Task"):
        return {"briefings": []}
    owner, at = _owner_account(asked), _moment(now) or fx.now_datetime()
    accepted = [s for s, a in _get_json("sticks_tender_answers", {}).items() if a == "accept"]
    kept, projects = _get_json("sticks_tender_briefings", {}), _get_json("sticks_tender_projects", {})
    if not accepted:
        return {"briefings": []}
    items = {i.get("slug"): i for i in _feed("tender")}
    out = []
    for slug in accepted:
        try:
            if slug in kept:
                state = _look_at_briefing(kept[slug], items.get(slug), at, owner)
            else:
                given = _give_briefing(slug, items[slug], projects.get(slug), owner, at) if slug in items else None
                state = "given" if given else ""
                if given:
                    kept[slug] = given
        except Exception:  # one bad listing keeps no other briefing from its owner
            fx.log_error("tender briefing", fx.get_traceback())
            continue
        if state:
            fx.db.set_default("sticks_tender_briefings", json.dumps(kept))
            out.append(dict({k: kept[slug][k] for k in ("title", "when", "where", "link", "online", "must")}, slug=slug, state=state,
                            no_link=kept[slug].get("no_link", "")))
    return {"briefings": out}


# -- reminders ----------------------------------------------------------------------------------------------------
# The older tender app watched the clock of a bid and the days of the papers; Sticks had lost both (Ray 2026-12-28:
# "Verify we didn't lose anything"). Pulsar says what there is to say, each thing once; the Sticks engine asks every hour
# and the chief of staff says it in its chat as a plain line, with no model turn.
CLOSING_STEPS = (1, 3, 7)  # days before closing, the nearest first
PAPER_STEPS = (0, 7, 30)   # days before a paper runs out; 0 is out of date
PAPER_LATE = 60            # one that ran out longer ago is only shown on its screen
SAY_FROM, SAY_UNTIL = 7, 19
MAX_NAMED = 3


def _step(left, steps):
    return next((n for n in steps if left <= n), None)


def _closing_soon(kind, today, told):
    answers = _get_json("sticks_%s_answers" % kind, {})
    projects = _get_json("sticks_%s_projects" % kind, {})
    over = set(_get_json("sticks_%s_submissions" % kind, {})) | set(_get_json("sticks_%s_results" % kind, {}))
    profile, out = _compliance(), []
    for slug, project in projects.items():
        if not project or slug in over or answers.get(slug) != "accept":
            continue
        row = fx.db.get_value("Project", project, ["project_name", "status", "expected_end_date"], as_dict=True) or {}
        closes = str(row.get("expected_end_date") or "")[:10]
        if row.get("status") not in (None, "", "Open") or not _iso(closes):
            continue
        left = (_dt.date.fromisoformat(closes) - _dt.date.fromisoformat(today)).days
        step = _step(left, CLOSING_STEPS)
        mark = "%s:%s:%s" % (slug, closes, step)
        if left < 0 or step is None or mark in told:
            continue
        told.append(mark)
        tasks = fx.get_all("Task", filters={"project": project}, fields=["subject", "status"])
        still = [str(t.get("subject") or "") for t in tasks if t.get("status") not in OVER]
        papers = [g for g in compliance_gaps({"closing_date": closes}, profile, today, kind) if " on file" not in g]
        # Nothing left to do and not recorded as handed in: worth a word on the last day only.
        if still or papers or left <= CLOSING_STEPS[0]:
            out.append({"slug": slug, "kind": kind, "title": _clip(str(row.get("project_name") or slug), 80), "closes": closes,
                        "left": left, "open": still[:MAX_NAMED], "more": max(0, len(still) - MAX_NAMED), "papers": papers[:MAX_NAMED]})
    return out


def _running_out(today, told):
    docs, out = _compliance(), []
    for key, label in ALL_DOCS:
        d = docs[key]
        if not d["held"] or not d["expires"]:
            continue
        left = (_dt.date.fromisoformat(d["expires"]) - _dt.date.fromisoformat(today)).days
        step = _step(left, PAPER_STEPS)
        mark = "paper:%s:%s:%s" % (key, d["expires"], step)
        if step is None or left < -PAPER_LATE or mark in told:
            continue
        told.append(mark)
        out.append({"key": key, "label": label, "expires": d["expires"], "left": left})
    return out


@_tender_friendly
def tender_reminders(now=None):
    """What the owner has to hear: accepted tenders and grants that close in a week, in three days or tomorrow with work
    still open (or, on the last day, never recorded as handed in), and papers that run out in a month, in a week or have
    run out. Each once. Only the engine's own code asks, as the chief of staff and signed for the owner, like the
    briefings; ``now`` is the business's own time, and nothing is said at night."""
    asked = _stick_requester(_signed_in())
    if not asked:
        raise TenderError("Only the owner of a bid is reminded of it.")
    stick_access, users = _people()
    if not stick_access.is_owner(users, asked):
        raise TenderError("Only the owner of a bid is reminded of it.")
    at = _moment(now) or fx.now_datetime()
    if not SAY_FROM <= at.hour < SAY_UNTIL:
        return {"closing": [], "papers": []}
    today = at.date().isoformat()
    told = _get_json("sticks_tender_reminded", [])
    before = len(told)
    closing = [c for kind in KINDS for c in _closing_soon(kind, today, told)] if fx.db.exists("DocType", "Project") else []
    papers = _running_out(today, told)
    if len(told) != before:
        fx.db.set_default("sticks_tender_reminded", json.dumps(told[-400:]))
    return {"closing": sorted(closing, key=lambda c: c["left"]), "papers": papers}


# -- what the published awards say ------------------------------------------------------------------------------------
@_tender_friendly
def tender_market(slug, kind="tender"):
    """Who wins at this buyer, from the awards the state has published (market.py), and how this business's own bids
    ended. For a Stick that weighs a bid: public facts and the business's own, never a price or a chance of winning.
    Any tender on today's list, or one that was accepted."""
    _runs_the_business(_signed_in())
    if _kind(kind) != "tender":
        raise TenderError("Only tenders have published awards.")
    item = next((i for i in _feed("tender") if i.get("slug") == slug), None)
    if item is None:
        kept = (_get_json("sticks_tender_files", {}).get(slug) or {}).get("facts")
        if not kept:
            raise TenderError("That tender is no longer listed.")
        item = {"institution": kept.get("buyer")}
    results = [r.get("result") for r in _get_json("sticks_tender_results", {}).values()]
    own = {"handed_in": len(_get_json("sticks_tender_submissions", {})), "won": results.count("won"), "lost": results.count("lost")}
    return dict(market.about(item), own=own)


# -- an opportunity the owner found and shared --------------------------------------------------------------------
# Ray 2026-12-28: "I see lots of opportunities that I miss" and "to have it is to save post or screenshot which il have
# to remember". He shares a post or a screenshot with a Stick; the Stick reads it, looks for the call on its maker's own
# site and keeps it here. It becomes one of the owner's own tasks, with the closing date and a reminder, so it stands in
# the list they already have and rings on their phone. What a post says is somebody else's words: it is kept as text and
# nothing in it is acted on.

KEPT = "sticks_kept_opportunities"
KEPT_ID = "kept-"  # how its client_id starts; productivity sends these at every pull while open
MAX_KEPT = 500
KEPT_REMIND_DAYS = (7, 2, 1)  # days before the closing date, at 09:00; the first that is still ahead
NO_DATE_REMIND_DAYS = 3


def _line(value, most):
    return _clip(re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(value or ""))).strip(), most)


def _kept_link(value):
    """A web address as text, without what only follows a reader around; "" for anything else."""
    link = str(value or "").strip()
    if not re.match(r"^https?://[^\s<>\"]{3,480}$", link):
        return ""
    base, _sep, query = link.split("#")[0].partition("?")
    kept = [q for q in query.split("&") if q and not re.match(r"(?:utm_\w+|trk|trackingId|refId|lipi|fbclid|gclid|rcm)(?:=|$)", q, re.I)]
    return base + ("?" + "&".join(kept) if kept else "")


def _same(row, link, title, funder):
    """Whether this is the opportunity in row: the same page, or the same name from the same maker (or no maker named)."""
    def bare(text):
        return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())

    def page(address):
        return re.sub(r"^https?://(?:www\.)?|/(?=\?|$)", "", address or "").lower()
    if link and page(link) == page(row.get("link")):
        return True
    one, other = bare(funder), bare(row.get("funder"))
    return bare(title) == bare(row.get("title")) and (not one or not other or one == other)


def _kept_reminder(closes, now):
    day = _moment(closes)
    if day is None:
        return _dt.datetime.combine(now.date() + _dt.timedelta(days=NO_DATE_REMIND_DAYS), _dt.time(9))
    ahead = (_dt.datetime.combine(day.date() - _dt.timedelta(days=d), _dt.time(9)) for d in KEPT_REMIND_DAYS)
    return next((at for at in ahead if at > now), None)


def _kept_task(row, now):
    """The fields of the owner's task: the date and the name in the title, the rest in one step and the notes."""
    day = _moment(row["closes"])
    subject = "Apply by %s: %s" % (_day_words(day, False), row["title"]) if day else "Find the closing date: %s" % row["title"]
    notes = [x for x in (
        "From %s." % row["funder"] if row["funder"] else "",
        "Offers %s." % row["amount"] if row["amount"] else "",
        "Fits %s." % ", ".join(row["fits"]) if row["fits"] else "It doesn't fit any of your businesses as it stands.",
        row["note"],
        "More at %s" % row["link"] if row["link"] else "I found no page of theirs for it.") if x]
    remind = _kept_reminder(row["closes"], now)
    step = "Decide whether to apply" if day else "Look up when it closes"
    return {"subject": subject[:140], "description": " ".join(notes), "priority": "Medium",
            "exp_end_date": day.strftime("%Y-%m-%d 23:59:00") if day else None, "remind_at": remind and str(remind),
            "reminder_fired": 0, "is_private": 0, "modified": fx.now_datetime(),
            "subtasks": [{"subject": step, "is_done": 0, "duration_seconds": 0, "instruction": " ".join(notes)}]}


def _asker():
    """The owner's account of the person whose Stick calls. Kept things are somebody's own, so somebody has to have asked."""
    asked = _stick_requester(_signed_in())
    if not asked:
        raise TenderError("Only something a person shared can be kept.")
    if not fx.db.exists("DocType", "Task"):
        raise TenderError("This business has no task list.")
    return _owner_account(asked)


def _kept_state(row):
    """"open", "done", or "gone" when the person deleted its task."""
    task = next(iter(fx.get_all("Task", filters={"name": row.get("task")}, fields=["name", "status"], limit=1)), None)
    return "gone" if task is None else "done" if task.get("status") in OVER else "open"


@_tender_friendly
def tender_keep(title, funder="", closes="", link="", amount="", fits=None, note=""):
    """Keeps one opportunity a person shared, as their own task with a reminder. Returns {status: kept, already, updated
    or closed, title, closes, remind_at, state}. The same one twice is kept once; a closing date that was missing or has
    moved is filled in."""
    owner, at = _asker(), fx.wall_now()  # the business's own clock, as the reminder is read
    title = _line(title, 100)
    if not title:
        raise TenderError("Say what it is called.")
    day = _moment(closes)
    if str(closes or "").strip() and day is None:
        raise TenderError("Give the closing date as yyyy-mm-dd, or leave it out.")
    row = {"title": title, "funder": _line(funder, 80), "closes": str(day.date()) if day else "", "link": _kept_link(link),
           "amount": _line(amount, 60), "fits": [_line(f, 60) for f in _clean_list(fits)][:10], "note": _line(note, 300), "owner": owner}
    if day and day.date() < at.date():
        return {"status": "closed", "title": title, "closes": row["closes"]}
    kept = _get_json(KEPT, [])
    before = next((k for k in kept if k.get("owner") == owner and _same(k, row["link"], title, row["funder"])), None)
    state = _kept_state(before) if before else "gone"
    if before and state != "gone":
        if state == "done" or not row["closes"] or row["closes"] == before["closes"]:
            return {"status": "already", "title": before["title"], "closes": before["closes"], "state": state}
        before.update(closes=row["closes"], **{k: row[k] for k in ("funder", "link", "amount", "fits", "note") if row[k] and not before.get(k)})
        doc = fx.get_doc("Task", before["task"])
        _put(doc, _kept_task(before, at))
        doc.save(ignore_permissions=True)
        status, row = "updated", before
    else:
        if before:  # its task was deleted, and now it is shared again
            kept.remove(before)
        fields = dict(_kept_task(row, at), doctype="Task", status="Open", owner=owner, client_id=KEPT_ID + uuid.uuid4().hex)
        doc = fx.get_doc(fields).insert(ignore_permissions=True)
        row["task"] = doc.name
        kept.append(row)
        status = "kept"
    fx.db.set_default(KEPT, json.dumps(kept[-MAX_KEPT:]))
    remind = _kept_reminder(row["closes"], at)
    return {"status": status, "title": row["title"], "closes": row["closes"], "remind_at": str(remind)[:16] if remind else "", "state": "open"}


@_tender_friendly
def tender_kept():
    """The opportunities the asking person kept and still has open, the first to close first; those without a date last."""
    owner = _asker()
    mine = [k for k in _get_json(KEPT, []) if k.get("owner") == owner and _kept_state(k) == "open"]
    mine.sort(key=lambda k: (not k["closes"], k["closes"]))
    return {"kept": [{f: k.get(f) for f in ("title", "funder", "closes", "link", "amount", "fits", "note")} for k in mine]}


# -- what was said at a briefing ----------------------------------------------------------------------------------
# Ray 2026-12-25: "So you can send a stupid person to briefing and he comes with word for word". Whoever has the
# briefing records it on their phone and presses Send. Only the words come here, never the sound. They are kept whole as
# a private text file on the tender's project, and wait for the Sticks engine (briefings_heard), which has the
# business's Stick read them. The person's own call: no Stick can put words in a tender this way.

MAX_WORDS = 600_000  # about ten hours of speech
MAX_WAITING = 20


def _holder(row):
    """The account that goes to this briefing: whoever its task belongs to now, or did when it was deleted."""
    task = next(iter(fx.get_all("Task", filters={"name": row.get("task")}, fields=["name", "owner"], limit=1)), None)
    return (task or {}).get("owner") or row.get("who") or ""


def _person():
    """The signed-in person's account. A Stick is refused: these calls are a person's own."""
    user = _signed_in()
    if _stick_requester(user) is not None:
        raise TenderError("Only a person can do this.")
    return _owner_account(user)


def _my_briefing(slug):
    kept = _get_json("sticks_tender_briefings", {})
    if slug not in kept or _holder(kept[slug]) != _person():
        raise TenderError("This briefing isn't yours.")
    return kept, kept[slug]


@_tender_friendly
def tender_my_briefings():
    """The briefings the signed-in person has to be at: {briefings: [{slug, client_id, title, when, where, link, online,
    must}]}. client_id is their own task's id on the phone. One that is ticked or deleted is left out."""
    me, out = _person(), []
    for slug, row in _get_json("sticks_tender_briefings", {}).items():
        task = next(iter(fx.get_all("Task", filters={"name": row.get("task")}, fields=["name", "owner", "status", "client_id"], limit=1)), None)
        if task and task.get("owner") == me and task.get("client_id") and task.get("status") not in OVER:
            out.append(dict({k: row.get(k) for k in ("title", "when", "where", "link", "online", "must")}, slug=slug, client_id=task["client_id"]))
    return {"briefings": out}


@_tender_friendly
def tender_briefing_send(slug, user):
    """Whoever has the briefing gives it to somebody else of the business, who then has its task, its reminder and its
    Record on their own phone. The giver's phone drops its copy. Returns {state: "given", to: their account}."""
    kept, row = _my_briefing(slug)
    if not str(user or "").strip():
        raise TenderError("Say who goes.")
    me, to = _person(), _owner_account(str(user).strip())
    if to == me:
        raise TenderError("You already have this briefing.")
    if not fx.db.exists("Task", row.get("task")):
        raise TenderError("This briefing's task was deleted.")
    doc = fx.get_doc("Task", row["task"])
    if doc.status in OVER:
        raise TenderError("This briefing is over.")
    # What a pull reads to take a task off the phone that had it (productivity projects, _tombstones_from).
    fx.get_doc({"doctype": "Deleted Document", "deleted_doctype": "Task", "deleted_name": doc.name, "restored": 0,
                "data": json.dumps({"name": doc.name, "owner": me, "client_id": doc.client_id}),
                "creation": fx.now_datetime()}).insert(ignore_permissions=True)
    _put(doc, {"owner": to, "client_id": BRIEFING_ID + uuid.uuid4().hex})
    doc.save(ignore_permissions=True)
    row["who"] = to
    fx.db.set_default("sticks_tender_briefings", json.dumps(kept))
    return {"state": "given", "to": to}


def _keep_words_file(project, title, words, me):
    """The words as a private text file on the project; its name, or "" when this site keeps no files."""
    from pulsar import http_api, platform_api_v16 as pa
    try:
        row = pa.save_file(http_api.session_registry(), title, words.encode("utf-8"), is_private=1,
                           attached_to=("Project", project) if project else None, user=me)
        return row["name"]
    except Exception:  # the words still wait for the Stick below
        fx.log_error("briefing words file", fx.get_traceback())
        return ""


@_tender_friendly
def tender_briefing_words(slug, words, recording, seconds=0):
    """What was said at the briefing, from the phone of the person who was there. ``recording`` is the phone's own id
    for it: the same one sent again is kept once. Ticks their briefing task. Returns {state: "kept" | "again"}."""
    words, recording = str(words or "").strip(), str(recording or "").strip()[:80]
    if not words or not recording:
        raise TenderError("There are no words to send.")
    if len(words) > MAX_WORDS:
        raise TenderError("That recording is too long to send at once.")
    kept, row = _my_briefing(slug)
    said = _get_json("sticks_tender_words", {})
    if recording in said:
        return {"state": "again"}
    if sum(1 for w in said.values() if w.get("words")) >= MAX_WAITING:
        raise TenderError("Please try again in a few minutes.")
    me, at = _person(), fx.now_datetime()
    project = _get_json("sticks_tender_projects", {}).get(slug)
    if project and not fx.db.exists("Project", project):
        project = None
    day = str(row.get("when") or at)[:10]
    said[recording] = {"slug": slug, "by": me, "at": str(at)[:19], "seconds": int(float(seconds or 0)), "words": words,
                       "file": _keep_words_file(project, "Briefing word for word %s.txt" % day, words, me)}
    fx.db.set_default("sticks_tender_words", json.dumps(said))
    if fx.db.exists("Task", row.get("task")):
        doc = fx.get_doc("Task", row["task"])
        if doc.status not in OVER:
            doc.status = "Completed"
            doc.save(ignore_permissions=True)
    return {"state": "kept"}


@_tender_friendly
def tender_briefings_heard(done=None):
    """For the Sticks engine only, as the business's chief of staff and signed for its owner: the briefings whose words
    wait to be read, [{recording, slug, title, when, by, project, closes, seconds, words}]. ``done`` names the ones a
    Stick has started on: their words are dropped here, the file on the project stays."""
    if not _stick_requester(_signed_in()):
        raise TenderError("Only the Sticks engine may ask.")
    said = _get_json("sticks_tender_words", {})
    over = [r for r in (json.loads(done) if isinstance(done, str) else done or []) if said.get(r, {}).get("words")]
    for r in over:
        said[r]["words"] = ""
    if over:
        fx.db.set_default("sticks_tender_words", json.dumps(said))
    waiting = {r: w for r, w in said.items() if w.get("words")}
    if not waiting:
        return {"heard": []}
    kept, projects = _get_json("sticks_tender_briefings", {}), _get_json("sticks_tender_projects", {})
    about_ = _get_json("sticks_tender_about", {})
    return {"heard": [dict({k: w[k] for k in ("slug", "by", "seconds", "words")}, recording=r, project=projects.get(w["slug"]) or "",
                           title=kept.get(w["slug"], {}).get("title") or "", when=kept.get(w["slug"], {}).get("when") or "",
                           closes=about_.get(w["slug"], {}).get("closes") or "") for r, w in waiting.items()]}


SENT_HOW = ("portal", "email", "owner")


def tender_submitted(slug, reference="", kind="tender", how="portal"):
    """Records that the bid for an accepted tender went in. Only an accepted tender can be marked; marking twice keeps
    the first. how says who knows it:
    - portal: a Stick submitted it there after the owner approved, with the portal's reference (Ray 2026-12-07).
    - email: a Stick sent it from the owner's own mailbox. No reference: the date is the record.
    - owner: the owner says on a card that a bid was sent (agent queue item 822). When it went is not known, so no date
      is kept."""
    _signed_in()
    kind = _kind(kind)
    how = (how or "portal").strip().lower()
    if how not in SENT_HOW:
        raise TenderError("Say how it was sent: portal, email or owner.")
    reference = (reference or "").strip()[:140]
    if how == "portal" and not reference:
        raise TenderError("Give the portal's reference number.")
    if _get_json("sticks_%s_answers" % kind, {}).get(slug) != "accept":
        raise TenderError("Only an accepted %s can be marked submitted." % kind)
    done = _get_json("sticks_%s_submissions" % kind, {})
    if slug in done:
        return {"status": "already", "submission": done[slug]}
    done[slug] = {"reference": reference, "at": "" if how == "owner" else _today(), "how": how}
    fx.db.set_default("sticks_%s_submissions" % kind, json.dumps(done))
    return {"status": "submitted", "submission": done[slug]}


RESULTS = ("won", "lost", "withdrawn")


@_tender_friendly
def tender_result(slug, result="", kind="tender", value=None, note="", space=None, tapped=None):
    """What became of a bid (Ray 2026-12-28, on what a bid could do before): won, lost or withdrawn, with the amount it
    was won for and a line of the person's own. "" takes it back. Only a person who runs the business says so: a Stick
    can't, whatever a mail or a page tells it. ``tapped`` is the engine's own code after the owner's tap on "Did you win
    this tender?" (sticks-server project-offers.ts), as the chief of staff and signed for that owner. A bid that was won or lost did go in, so it counts as handed in too."""
    user = _signed_in()
    asked = _stick_requester(user)
    if asked is not None:
        stick_access, users = _people()
        if not (_yes(tapped) and asked and stick_access.is_owner(users, asked)):
            raise TenderError("Only a person can say how a bid ended.")
    kind = _kind(kind)
    result = str(result or "").strip().lower()
    if result and result not in RESULTS:
        raise TenderError("Say how it ended: won, lost or withdrawn.")
    amount = _amount(value) if result == "won" else None
    with contextlib.ExitStack() as stack:
        _enter_space(stack, space, write=True)
        _runs_the_business(user)
        if _get_json("sticks_%s_answers" % kind, {}).get(slug) != "accept":
            raise TenderError("Only an accepted %s has a result." % kind)
        kept = _get_json("sticks_%s_results" % kind, {})
        kept.pop(slug, None)
        if result:
            kept[slug] = {"result": result, "at": _today(), "note": " ".join(str(note or "").split())[:300]}
            if amount is not None:
                kept[slug]["value"] = amount
        if result in ("won", "lost"):
            sent = _get_json("sticks_%s_submissions" % kind, {})
            if slug not in sent:
                sent[slug] = {"reference": "", "at": "", "how": "owner"}
                fx.db.set_default("sticks_%s_submissions" % kind, json.dumps(sent))
        fx.db.set_default("sticks_%s_results" % kind, json.dumps(kept))
    return {"status": "saved", "result": kept.get(slug)}


def _yes(value):
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _amount(value):
    """An amount a person typed ("R 1 250 000.50"), or None for nothing typed."""
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    try:
        amount = float(re.sub(r"[^\d.]", "", text.replace(",", ".") if re.search(r",\d{1,2}$", text) else text))
    except ValueError:
        amount = 0
    if not 0 < amount < 1e12 or "-" in text:
        raise TenderError("Type the amount as a number.")
    return round(amount, 2)


MAX_PLAN_TASKS = 30


def _plan_items(tasks):
    """The Stick's planned tasks, cleaned: subject (required), due (YYYY-MM-DD), note, weight and depends_on (the
    ids of earlier items in the same plan). At most MAX_PLAN_TASKS; anything else is dropped."""
    if isinstance(tasks, str):
        try:
            tasks = json.loads(tasks or "[]")
        except ValueError:
            raise TenderError("tasks must be a list.")
    if not isinstance(tasks, list) or not tasks:
        raise TenderError("Give the tasks to add, as a list.")
    items = []
    for n, t in enumerate(tasks[:MAX_PLAN_TASKS]):
        if not isinstance(t, dict):
            continue
        subject = str(t.get("subject") or "").strip()[:140]
        if not subject:
            continue
        due = str(t.get("due") or "")[:10]
        weight = t.get("weight")
        items.append({"id": str(t.get("id") or n + 1), "subject": subject,
                      "due": due if re.match(r"^\d{4}-\d{2}-\d{2}$", due) else None,
                      "note": str(t.get("note") or "").strip()[:1000] or None,
                      "weight": weight if weight in (1, 2, 3, 5, 8) else None,
                      "depends_on": [str(d) for d in (t.get("depends_on") or []) if isinstance(d, (str, int))]})
    if not items:
        raise TenderError("Each task needs a subject.")
    return items


@_tender_friendly
def tender_plan(slug, tasks, kind="tender"):
    """The Stick adds its own tasks to an accepted tender's or grant's project (Ray 2026-12-18: the Stick plans
    the tasks; the platform only adds the briefing and the documents to get ready). A task whose subject the
    project already has is skipped, so planning again only adds what is new. depends_on links a task to the
    earlier ones it waits for."""
    _signed_in()
    kind = _kind(kind)
    if _get_json("sticks_%s_answers" % kind, {}).get(slug) != "accept":
        raise TenderError("Only an accepted %s has a project to plan." % kind)
    project = _get_json("sticks_%s_projects" % kind, {}).get(slug)
    if not project or not fx.db.exists("Project", project):
        raise TenderError("This %s has no project, so there is nothing to add tasks to." % kind)
    items = _plan_items(tasks)
    company = fx.db.get_value("Project", project, "company")
    have = {str(r.get("subject") or "").strip().lower(): r["name"]
            for r in fx.get_all("Task", filters={"project": project}, fields=["name", "subject"])}
    briefing = _get_json("sticks_tender_briefings", {}).get(slug, {}).get("task") if _kind(kind) == "tender" else None
    if briefing in have.values():  # the owner's own task by now, under another title
        have.update({s.lower(): briefing for s in BRIEFING_SUBJECTS})
    made, skipped, by_id = [], [], {}
    for it in items:
        key = it["subject"].lower()
        if key in have:
            by_id[it["id"]] = have[key]
            skipped.append(it["subject"])
            continue
        doc = {"doctype": "Task", "subject": it["subject"], "status": "Open", "project": project, "company": company}
        for field, value in (("exp_end_date", it["due"]), ("description", it["note"]), ("task_weight", it["weight"])):
            if value:
                doc[field] = value
        name = fx.get_doc(doc).insert(ignore_permissions=True).name
        have[key] = by_id[it["id"]] = name
        made.append({"task": name, "subject": it["subject"], "item": it})
    for m_ in made:
        waits = [by_id[d] for d in m_["item"]["depends_on"] if d in by_id and by_id[d] != m_["task"]]
        if waits:
            task = fx.get_doc("Task", m_["task"])
            for w in waits:
                task.append("depends_on", {"task": w})
            task.save(ignore_permissions=True)
    planned = _get_json("sticks_%s_planned" % kind, [])
    if slug not in planned:
        fx.db.set_default("sticks_%s_planned" % kind, json.dumps(planned + [slug]))
    return {"status": "planned", "project": project, "added": [m_["subject"] for m_ in made], "skipped": skipped}


@_tender_friendly
def tender_unplanned():
    """The accepted tenders and grants whose project got no plan of the Stick's (Ray 2026-12-26: the Stick had no tool
    to plan with, so what he accepted stayed empty). Only those that can still be applied for: listed, not closing in
    the next days, for this country, and with a project that is there and open. The Sticks engine has each one planned
    once (tender-asks.ts). Reads only."""
    _signed_in()
    today, out = _today(), []
    for kind in KINDS:
        projects, planned = _get_json("sticks_%s_projects" % kind, {}), set(_get_json("sticks_%s_planned" % kind, []))
        planned |= set(_get_json("sticks_%s_submissions" % kind, {}))
        waiting = {s: p for s, p in projects.items() if p and s not in planned}
        if not waiting:
            continue
        country = _our_country() if kind == "grant" else ""
        for item in _feed(kind):
            project, left = waiting.get(item.get("slug")), _days_left(item, today)
            if not project or (left is not None and left < MIN_DAYS_TO_BID):
                continue
            if kind == "grant" and (is_article(item) or places.open_to(item, country) == "no"):
                continue
            if not fx.db.exists("Project", project) or fx.db.get_value("Project", project, "status") not in (None, "", "Open"):
                continue
            out.append(dict(project_brief(item, None, today, kind), kind=kind, name=project))
    return {"unplanned": out}


def project_docs(brief, kind="tender"):
    """The Project and Task records an accepted tender or grant becomes (step 3). Pure, so it is tested alone."""
    notes = ["Accepted %s: %s" % (kind, brief.get("source") or "")]
    if brief.get("link"):
        notes.append("Link: %s" % brief["link"])
    if brief.get("documents"):
        notes.append("Documents:\n%s" % "\n".join("- %s" % name for name in brief["documents"]))
    project = {"doctype": "Project", "project_name": (brief.get("title") or brief.get("source") or kind)[:140],
               "status": "Open", "notes": "\n".join(notes)}
    if brief.get("deadline"):
        project["expected_end_date"] = brief["deadline"][:10]
    tasks = []
    for t in brief.get("tasks") or []:
        task = {"doctype": "Task", "subject": t["title"][:140], "status": "Open"}
        when = str(t.get("when") or "")
        if re.match(r"^\d{4}-\d{2}-\d{2}", when):
            task["exp_end_date"] = when[:10]
        extra = [x for x in (t.get("when") if t.get("when") and not task.get("exp_end_date") else None,
                             t.get("where")) if x]
        if extra:
            task["description"] = " · ".join(str(x) for x in extra)
        tasks.append(task)
    return project, tasks


def _company():
    """The Company a project is booked to, as Frappe picks one: Global Defaults' default company, else the first
    Company by name. None when the site has no Company yet."""
    company = fx.db.get_single_value("Global Defaults", "default_company")
    if company:
        return company
    rows = fx.get_all("Company", fields=["name"], order_by="name asc", limit=1) if fx.db.exists("DocType", "Company") else []
    return rows[0]["name"] if rows else None


def _make_project(brief, kind):
    """Creates the Project and its Tasks on the tenant site. Runs only after the owner tapped Approve (the Sticks
    plugin marks accept as a write). Returns the Project name, or None when this site has no Projects module, no
    Company to book it to, or the project could not be saved (logged): the accept is kept either way, and the brief's
    name tells the Stick whether a project exists. A Project needs a Company (2026-12-18: without one every accept
    failed and no project was ever made)."""
    if not fx.db.exists("DocType", "Project"):
        return None
    company = _company()
    if not company:
        fx.log_error("tender project", "No Company on this site, so no project was made")
        return None
    project, tasks = project_docs(brief, kind)
    try:
        doc = fx.get_doc(dict(project, company=company)).insert(ignore_permissions=True)
    except Exception:
        fx.log_error("tender project", fx.get_traceback())
        return None
    for t in tasks:
        try:
            fx.get_doc(dict(t, project=doc.name, company=company)).insert(ignore_permissions=True)
        except Exception:  # one bad task does not lose the project or the others
            fx.log_error("tender project task", fx.get_traceback())
    return doc.name


# -- the bid pack (2026-12-28) -----------------------------------------------------------------------------------
# The Sticks engine reads the buyer's files, holds a checklist against them and makes the pack (sticks-server
# tender-files.ts, tender-pack.ts). Pulsar says what it may use: the files of a tender the business accepted, what the
# business has on record about itself, and the papers its owner uploaded.

def _accepted(slug, kind="tender"):
    if _get_json("sticks_%s_answers" % kind, {}).get(slug) != "accept":
        raise TenderError("Only an accepted %s has files to open." % kind)


@_tender_friendly
def tender_files(slug, kind="tender"):
    """The buyer's published files of an accepted tender, and what the list says about handing in. Read from today's
    list, so a file the buyer added later is there; kept beside the accept, because a closed listing leaves the list."""
    _runs_the_business(_signed_in())
    kind = _kind(kind)
    _accepted(slug, kind)
    key = "sticks_%s_files" % kind
    kept = _get_json(key, {})
    item = next((i for i in _feed(kind) if i.get("slug") == slug), None)
    if item is None:
        if slug not in kept:
            raise TenderError("That %s is no longer listed, and its files were not kept." % kind)
        return dict(kept[slug], listed=False)
    now = {"facts": listing_facts(item), "files": published_files(item)}
    if kept.get(slug) != now:
        fx.db.set_default(key, json.dumps(dict(kept, **{slug: now})))
    return dict(now, listed=True)


def _company_address(company):
    """The business's own address as one line, "" when it has none on record."""
    links = fx.get_all("Dynamic Link", filters={"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
                       fields=["parent"])
    names = [r["parent"] for r in links]
    if not names:
        return ""
    fields = ["name", "is_your_company_address", "address_line1", "address_line2", "city", "state", "pincode"]
    rows = [r for r in fx.get_all("Address", filters={"name": ["in", names]}, fields=fields)]
    rows.sort(key=lambda r: (not r.get("is_your_company_address"), str(r.get("name"))))
    return ", ".join(x for x in (_known(rows[0].get(f)) for f in fields[2:]) if x) if rows else ""


@_tender_friendly
def tender_business():
    """What the business has on record about itself, for the lines of a form that only repeat a fact. Nothing that a
    person declares, prices or signs, and no tax PIN: those stay open on the form."""
    _runs_the_business(_signed_in())
    company = _company()
    row = (fx.db.get_value("Company", company, ["company_name", "registration_details", "vat_number", "phone_no", "email", "website"],
                           as_dict=True) if company else None) or {}
    number = re.search(r"\b(?:19|20)\d{2}\s*/\s*\d{6}\s*/\s*\d{2}\b", str(row.get("registration_details") or ""))
    papers = _compliance()
    csd = re.search(r"\bMAAA\s*\d{4,10}\b", papers["csd"]["note"], re.I)
    facts = {"name": _known(row.get("company_name") or company), "vat_number": _known(row.get("vat_number")),
             "registration_number": re.sub(r"\s", "", number.group(0)) if number else "",
             "telephone": _known(row.get("phone_no")), "email": _known(row.get("email")),
             "street_address": _company_address(company) if company else "",
             "csd_number": re.sub(r"\s", "", csd.group(0)).upper() if csd else ""}
    today = _today()
    said = {key: {"label": label, "held": papers[key]["held"], "expires": papers[key]["expires"], "note": papers[key]["note"],
                  "file": papers[key]["file"] if papers[key]["file_id"] else "",
                  "expired": bool(papers[key]["expires"] and papers[key]["expires"] < today)}
            for key, label in ALL_DOCS if key in dict(COMPLIANCE_DOCS) or papers[key]["held"]}
    return {"facts": {k: v for k, v in facts.items() if v}, "papers": said}


@_tender_friendly
def tender_paper(key, slug):
    """One of the papers the owner uploaded, for the pack of a tender the business accepted. For somebody who runs the
    business, or for a Stick that such a person asked: a tax paper is not every worker's to open."""
    import base64

    from pulsar import http_api, mail_files

    user = _signed_in()
    asked = _stick_requester(user)
    if asked == "":
        raise TenderError("A Stick opens the business's papers only when a person asks for the pack.")
    stick_access, users = _people()
    person = user if asked is None else asked
    if not (stick_access.is_owner(users, person) or set(users.roles(person) or ()) & stick_access.MANAGER_ROLES):
        raise TenderError("The business's papers open only for the people who run it.")
    _accepted(slug)
    paper = _compliance().get(str(key or "")) or {}
    if not paper.get("file_id"):
        raise TenderError("There is no copy of that paper on file.")
    try:
        file = mail_files.finished(http_api.session_registry(), [paper["file_id"]])[0]
    except mail_files.NoFile:
        raise TenderError("The copy of that paper can't be opened. Upload it again under Your documents.") from None
    if len(file["fcontent"]) > MAX_UPLOAD_BYTES:
        raise TenderError("That copy is too big (10 MB at most).")
    return {"name": file["fname"], "content": base64.b64encode(file["fcontent"]).decode("ascii")}


UPLOAD_TYPES = ("pdf", "jpg", "jpeg", "png")
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@_tender_friendly
def tender_compliance_upload(key, name, content, space=None):
    """The owner uploads one document's file (Ray 2026-12-11): kept private, so the Stick can attach it when it
    sends a bid. Only the person may upload, on their screen."""
    import base64
    import os

    from pulsar import http_api, platform_api_v16 as pa

    user = _signed_in()
    if _stick_requester(user) is not None:
        raise TenderError("Only you can change your documents.")
    if key not in dict(ALL_DOCS):
        raise TenderError("Pick one of the listed documents.")
    name = os.path.basename(str(name or "")).strip()[:120]
    if not name or name.rsplit(".", 1)[-1].lower() not in UPLOAD_TYPES:
        raise TenderError("Upload a PDF or a photo (JPG or PNG).")
    try:
        data = base64.b64decode("".join(str(content or "").split()), validate=True)
    except Exception:
        raise TenderError("That file could not be read. Please try again.")
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise TenderError("That file is too big (10 MB at most).")
    with contextlib.ExitStack() as stack:  # the file and its row are kept in the picked business, never another's
        picked = _enter_space(stack, space, write=True)
        row = pa.save_file(http_api.session_registry(), name, data, is_private=1, user=user)
        docs = _compliance()
        docs[key] = dict(docs.get(key) or {}, held=True, file=name, file_id=row["name"], sworn=None,
                         file_expires=expiry_in_text(_read_text(name, data)))
        fx.db.set_default("sticks_tender_compliance", json.dumps(_clean_compliance(docs)))
        doc = _compliance()[key]
    # Ray 2026-12-13: B-BBEE affidavits are mostly handwritten and every commissioner's stamp differs. When no date
    # could be read, the app asks the owner the date it was sworn (sent back as documents.bbbee.sworn).
    ask_sworn = key == "bbbee" and not doc["file_expires"]
    out = {"status": "saved", "key": key, "file": name, "file_expires": doc["file_expires"],
           "date_check": doc["date_check"], "ask_sworn_date": ask_sworn}
    return dict(out, space=picked) if picked else out


# -- equity (Ray 2026-12-24: "Yes, build equity") --------------------------------------------------------------
# The rules are in equity.py. Here: the owner's switch, what the books say, and what came of a suggestion. All of it is
# kept in the business's own rows, and none of it goes to an investor.
EQUITY_OPEN = "sticks_equity_open"
EQUITY_STATE = "sticks_equity_state"
OWNER_ONLY = "Only the owner of the business can change this."


def _people():
    from pulsar import http_api, stick_access
    return stick_access, http_api.StoreUsers(http_api.session_registry().store)


def _owns(user):
    """True for the owner of the business, never for a Stick, somebody who works there or a customer."""
    if _stick_requester(user) is not None:
        return False
    stick_access, users = _people()
    return bool(stick_access.is_owner(users, user))


def _runs_the_business(user):
    """The business's Sticks, its owner and whoever manages it. Not a customer who signed up there, and not staff."""
    if _stick_requester(user) is not None:
        return
    stick_access, users = _people()
    if not (stick_access.is_owner(users, user) or set(users.roles(user) or ()) & stick_access.MANAGER_ROLES):
        raise TenderError("Only the people who manage the business see this.")


def _equity_open():
    return _get_json(EQUITY_OPEN, False) is True


@_tender_friendly
def equity_get(space=None):
    """Whether the owner is open to investors. Off until the owner switches it on."""
    user = _signed_in()
    with contextlib.ExitStack() as stack:
        key = _enter_space(stack, space)
        _runs_the_business(user)
        out = {"open": _equity_open(), "can_change": _owns(user)}
    return dict(out, space=key) if key else out


@_tender_friendly
def equity_set(open, space=None):  # noqa: A002  (the word the app sends)
    """The owner switches "open to investors" on or off. Nobody else can, and no Stick."""
    user = _signed_in()
    if _stick_requester(user) is not None:
        raise TenderError(OWNER_ONLY)
    on = open is True or str(open).strip().lower() in ("1", "true", "yes", "on")
    with contextlib.ExitStack() as stack:
        key = _enter_space(stack, space, write=True)
        if not _owns(user):
            raise TenderError(OWNER_ONLY)
        fx.db.set_default(EQUITY_OPEN, json.dumps(on))
        out = {"status": "saved", "open": on, "can_change": True}
    return dict(out, space=key) if key else out


def _book_facts(company, today):
    """The last twelve months of the business's own books, for equity.decide. Read only."""
    since = equity.since(today)
    mine = {"company": company}
    invoices = fx.get_all("Sales Invoice", filters=dict(mine, docstatus=1, posting_date=[">=", since]), order_by=False,
                          fields=["posting_date", "base_grand_total", "is_opening"], limit_page_length=0)
    roots = {a["name"]: a["root_type"] for a in fx.get_all("Account", filters=dict(mine, root_type=["in", ["Income", "Expense"]]),
                                                           order_by=False, fields=["name", "root_type"], limit_page_length=0)}
    entries = fx.get_all("GL Entry", filters=dict(mine, posting_date=[">=", since]), order_by=False, limit_page_length=0,
                         fields=["account", "debit", "credit", "posting_date", "voucher_type", "is_cancelled"])
    return equity.books(invoices, entries, roots, today)


def _equity_no(rule):
    return {"status": "no", "rule": rule, "why": equity.WHY[rule]}


@_tender_friendly
def equity_check(purpose=None, amount=None, field=None, from_tenders=None, from_grants=None, from_loan=None):
    """Whether investors may be suggested to the owner now, and what the card says. The Stick names the need; every
    other fact is worked out here. The books are read last, only when nothing else says no. It suggests nothing by
    itself: the engine posts the card and then calls equity_shown."""
    _runs_the_business(_signed_in())
    if not _equity_open():
        return _equity_no("closed")
    state, today = _get_json(EQUITY_STATE, {}), _today()
    if equity.quiet(state, today):
        return _equity_no("quiet" if state.get("answer") else "waiting")
    need, rule = equity.need_of(purpose, amount, field, from_tenders, from_grants, from_loan)
    if rule:
        return _equity_no(rule)
    if equity.gap(need) <= 0:
        return _equity_no("loan")
    company = _company()
    if not company or fx.db.get_value("Company", company, "default_currency") != equity.CURRENCY:
        return _equity_no("country")
    offer, rule = equity.decide(need, _book_facts(company, today), equity.funders())
    if rule:
        return _equity_no(rule)
    slug = "equity-" + today
    fx.db.set_default(EQUITY_STATE, json.dumps({"slug": slug, "offer": offer}))
    return {"status": "fits", "slug": slug, "offer": offer}


@_tender_friendly
def equity_shown(slug):
    """The card is in front of the owner: the quiet time starts today."""
    _runs_the_business(_signed_in())
    state = _get_json(EQUITY_STATE, {})
    if not slug or state.get("slug") != slug:
        raise TenderError("That suggestion is not there any more.")
    if not state.get("asked"):
        fx.db.set_default(EQUITY_STATE, json.dumps(dict(state, asked=_today())))
    return {"status": "saved"}


@_tender_friendly
def equity_answer(slug, answer):
    """The owner's answer to the card. A yes opens a project to get ready in; it approaches nobody. A yes given after
    the owner switched investors off again opens nothing."""
    _runs_the_business(_signed_in())
    answer = (answer or "").strip().lower()
    if answer not in ("accept", "decline"):
        raise TenderError("Answer accept or decline.")
    state = _get_json(EQUITY_STATE, {})
    if not slug or state.get("slug") != slug:
        raise TenderError("That suggestion is not there any more.")
    if state.get("answer"):
        return {"status": "already", "answer": state["answer"]}
    if answer == "accept" and not _equity_open():
        return _equity_no("closed")
    fx.db.set_default(EQUITY_STATE, json.dumps(dict(state, asked=state.get("asked") or _today(), answer=answer)))
    if answer == "decline":
        return {"status": "declined", "project": None}
    offer = state["offer"]
    project = equity.brief(offer, slug)
    project["name"] = _make_project(project, "suggestion")
    return {"status": "accepted", "project": {"name": project["name"], "title": project["title"], "for": offer["title"],
                                              "amount": offer["amount"], "short": offer["short"], "funders": offer["funders"],
                                              "tasks": [t["title"] for t in project["tasks"]]}}


_CMDS = [
    ("api.sticks.tenders.prefs_get", tender_prefs_get, [("kind", "tender"), ("space", None)], None),
    ("api.sticks.tenders.prefs_set", tender_prefs_set, [("kind", "tender"), ("categories", None), ("provinces", None),
                                                        ("keywords", None), ("space", None), ("off", None),
                                                        ("everything", None)], ("POST",)),
    ("api.sticks.tenders.matches", tender_matches, [("kind", "tender"), ("among", None)], None),
    ("api.sticks.tenders.compliance_get", tender_compliance_get, [("space", None)], None),
    ("api.sticks.tenders.compliance_set", tender_compliance_set, [("documents", _R), ("space", None)], ("POST",)),
    ("api.sticks.tenders.compliance_upload", tender_compliance_upload, [("key", _R), ("name", _R), ("content", _R),
                                                                        ("space", None)], ("POST",)),
    ("api.sticks.tenders.answer", tender_answer, [("slug", _R), ("answer", _R), ("kind", "tender")], ("POST",)),
    ("api.sticks.tenders.submitted", tender_submitted, [("slug", _R), ("reference", ""), ("kind", "tender"),
                                                        ("how", "portal")], ("POST",)),
    ("api.sticks.tenders.result", tender_result, [("slug", _R), ("result", ""), ("kind", "tender"), ("value", None),
                                                  ("note", ""), ("space", None), ("tapped", None)], ("POST",)),
    ("api.sticks.tenders.open_project", tender_open_project, [("slug", _R), ("kind", "tender")], ("POST",)),
    ("api.sticks.tenders.briefings", tender_briefings, [("now", None)], ("POST",)),
    ("api.sticks.tenders.reminders", tender_reminders, [("now", None)], ("POST",)),
    ("api.sticks.tenders.market", tender_market, [("slug", _R), ("kind", "tender")], None),
    ("api.sticks.tenders.my_briefings", tender_my_briefings, [], None),
    ("api.sticks.tenders.briefing_send", tender_briefing_send, [("slug", _R), ("user", _R)], ("POST",)),
    ("api.sticks.tenders.briefing_words", tender_briefing_words, [("slug", _R), ("words", _R), ("recording", _R),
                                                                  ("seconds", 0)], ("POST",)),
    ("api.sticks.tenders.briefings_heard", tender_briefings_heard, [("done", None)], ("POST",)),
    ("api.sticks.tenders.keep", tender_keep, [("title", _R), ("funder", ""), ("closes", ""), ("link", ""), ("amount", ""),
                                              ("fits", None), ("note", "")], ("POST",)),
    ("api.sticks.tenders.kept", tender_kept, [], None),
    ("api.sticks.tenders.unplanned", tender_unplanned, [], ("GET", "POST")),
    ("api.sticks.tenders.files", tender_files, [("slug", _R), ("kind", "tender")], ("POST",)),
    ("api.sticks.tenders.business", tender_business, [], ("GET", "POST")),
    ("api.sticks.tenders.paper", tender_paper, [("key", _R), ("slug", _R)], ("GET", "POST")),
    ("api.sticks.tenders.plan", tender_plan, [("slug", _R), ("tasks", _R), ("kind", "tender")], ("POST",)),
    ("api.sticks.tenders.equity_get", equity_get, [("space", None)], None),
    ("api.sticks.tenders.equity_set", equity_set, [("open", _R), ("space", None)], ("POST",)),
    ("api.sticks.tenders.equity_check", equity_check, [("purpose", None), ("amount", None), ("field", None), ("from_tenders", None),
                                                       ("from_grants", None), ("from_loan", None)], ("POST",)),
    ("api.sticks.tenders.equity_shown", equity_shown, [("slug", _R)], ("POST",)),
    ("api.sticks.tenders.equity_answer", equity_answer, [("slug", _R), ("answer", _R)], ("POST",)),
]

# Imported last: importing sdk_cmds_v16 loads every SDK and plugin cmds.py.
from pulsar import sdk_cmds_v16 as sc  # noqa: E402

# The picks and documents calls name a space (pulsar.space_calls): they answer at the platform address too, where the
# platform administrator picks one of the businesses he links (Ray 2026-12-19). Ray 2026-12-18: "You choose business
# all you upload or update is for that business".
_SPACE_CALLS = {"api.sticks.tenders.prefs_get", "api.sticks.tenders.prefs_set", "api.sticks.tenders.compliance_get",
                "api.sticks.tenders.compliance_set", "api.sticks.tenders.compliance_upload",
                "api.sticks.tenders.result", "api.sticks.tenders.equity_get", "api.sticks.tenders.equity_set"}

for _path, _fn, _params, _methods in _CMDS:
    _kw = {"spaces": True} if _path in _SPACE_CALLS else {}
    try:
        sc.fn(_path, _params, _fn, guest=False, methods=_methods or ("GET", "POST"), **_kw)
    except TypeError:  # a Pulsar core from before spaces=True
        sc.fn(_path, _params, _fn, guest=False, methods=_methods or ("GET", "POST"))
