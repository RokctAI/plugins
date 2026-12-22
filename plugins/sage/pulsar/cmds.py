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

"""Sage accounting connector, shared by every module and Sticks (Ray 2026-12-09: "Yes sage was planned"; app
catalog 2026-11-29 row 13 "Sage (SA)"). Built like the Email connector (connectors_email.py): core Pulsar, one
connection a person makes once on the shared Connectors screen, used by ERP-only tenants and by Sticks alike.

Which Sage: Sage Business Cloud Accounting for South Africa (accounting.sageone.co.za, API 2.0.0). Sage staff say
the SA product is a different codebase from the developer.sage.com v3.1 API, which does not serve SA companies.
The SA API takes:
- one platform API key, issued by Sage to us as a partner, sent as the apikey query value. It is ours, not the
  tenant's: kept in the site config (sage_za_api_key) or env SAGE_ZA_API_KEY, never shown to anyone;
- the person's own Sage login (email + password) as HTTP Basic auth;
- CompanyId on every company call. A login can see several companies; one is chosen and remembered.

Rules carried over from Email:
- The password is stored encrypted in the Pulsar password store and is never returned by any cmd.
- Only the person connects or disconnects, on their screen. A Stick uses the connection only when a person asks.
- Nothing polls or copies the books: every read is live.
- Writes (create_customer, create_invoice) are POST and are marked as writes by the Sticks plugin, so the
  Approve/Decline card shows first. Nothing is ever deleted in Sage from here.
"""

import base64
import inspect as _inspect
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from pulsar import sdk_fx_v16 as fx
from pulsar import connector_access
from pulsar.connector_access import stick_requester as _stick_requester

STORE = "Sage Accounting Account"  # password-store key only
connector_access.keeps(STORE)  # a person's Sage login goes with their account
BASE = os.environ.get("SAGE_ZA_BASE_URL") or "https://resellers.accounting.sageone.co.za/api/2.0.0/"
TIMEOUT = 25
MAX_TOP = 100  # Sage returns at most 100 rows per list call


class SageError(Exception):
    """A friendly, user-safe line; detail goes to the log."""


def api_key():
    key = (fx.conf.get("sage_za_api_key") if fx.conf else None) or os.environ.get("SAGE_ZA_API_KEY")
    if not key:
        raise SageError("Sage is not switched on for this platform yet.")
    return key.strip()


def _user():
    user = fx.session.user
    if not user or user == "Guest":
        raise SageError("Please sign in first.")
    if _stick_requester(user) is not None:
        raise SageError("Only you can connect or disconnect Sage.")
    return connector_access.kept_under(user)


def _owner():
    try:
        person = connector_access.mailbox_owner(SageError)
    except Exception as e:  # EmailError text is user-safe; reword for Sage
        raise SageError(str(e).replace("reads or sends mail", "uses Sage").replace("mailbox", "Sage account"))
    return connector_access.kept_under(person)  # the name their Sage login is kept under


def _load(user):
    raw = fx.get_password(STORE, user, "config", raise_exception=False)
    password = fx.get_password(STORE, user, "password", raise_exception=False)
    if not raw or not password:
        return None, None
    return json.loads(raw), password


def _need():
    cfg, password = _load(_owner())
    if not cfg:
        raise SageError("Sage is not connected. Connect it in Settings, Connectors.")
    if not cfg.get("company_id"):
        raise SageError("Choose which Sage company to use first.")
    return cfg, password


def call(path, username, password, company_id=None, params=None, body=None):
    """One request to the SA API. Path like 'Customer/Get'. Returns parsed JSON."""
    q = {"apikey": api_key()}
    if company_id:
        q["companyid"] = str(company_id)
    for k, v in (params or {}).items():
        if v not in (None, ""):
            q[k] = v
    url = BASE + path.strip("/") + "?" + urllib.parse.urlencode(q)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    token = base64.b64encode(("%s:%s" % (username, password)).encode()).decode()
    req.add_header("Authorization", "Basic " + token)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise SageError("Sage did not accept the login.")
        if e.code == 429:
            raise SageError("Sage's daily limit for this company is used up. Try again tomorrow.")
        fx.log_error("sage connector", "%s %s: %s" % (e.code, path, e.read()[:500]))
        raise SageError("Sage refused that request.")
    return json.loads(raw or b"null")


def _call(cfg, password, path, params=None, body=None):
    return call(path, cfg["username"], password, cfg["company_id"], params, body)


def _results(payload):
    if isinstance(payload, dict):
        return payload.get("Results") or [], payload.get("TotalResults")
    return payload or [], None


def odata_text(text):
    return (text or "").replace("'", "''")


def _friendly(fn):
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except SageError as e:
            return {"status": "error", "message": str(e)}
        except Exception:
            fx.log_error("sage connector", fx.get_traceback())
            return {"status": "error", "message": "We could not reach Sage. Please try again."}
    run.__name__ = fn.__name__
    run.__wrapped__ = fn
    return run


def _companies(username, password):
    rows, _ = _results(call("Company/Get", username, password))
    return [{"id": c.get("ID"), "name": c.get("Name")} for c in rows]


def _save(user, cfg, password=None):
    if password is not None:
        fx.set_password(STORE, user, "password", password)
    fx.set_password(STORE, user, "config", json.dumps(cfg))
    fx.db.commit()


# -- cmds -----------------------------------------------------------------------------------------------------

@_friendly
def connect(username, password, company_id=None):
    """Checks the Sage login, lists its companies, and stores the account. With one company it is chosen."""
    user = _user()
    username = (username or "").strip()
    if not username or not password:
        raise SageError("Type your Sage email and password.")
    companies = _companies(username, password)
    if not companies:
        raise SageError("This Sage login has no companies.")
    chosen = None
    if company_id:
        chosen = next((c for c in companies if str(c["id"]) == str(company_id)), None)
        if not chosen:
            raise SageError("That company is not on this Sage login.")
    elif len(companies) == 1:
        chosen = companies[0]
    cfg = {"username": username, "company_id": chosen and chosen["id"], "company_name": chosen and chosen["name"]}
    _save(user, cfg, password)
    out = {"status": "connected" if chosen else "choose_company", "username": username, "companies": companies}
    if chosen:
        out["company"] = chosen
    return out


@_friendly
def companies():
    cfg, password = _load(_owner())
    if not cfg:
        raise SageError("Sage is not connected.")
    return {"status": "ok", "companies": _companies(cfg["username"], password), "company_id": cfg.get("company_id")}


@_friendly
def select_company(company_id):
    user = _user()
    cfg, password = _load(user)
    if not cfg:
        raise SageError("Sage is not connected.")
    chosen = next((c for c in _companies(cfg["username"], password) if str(c["id"]) == str(company_id)), None)
    if not chosen:
        raise SageError("That company is not on this Sage login.")
    cfg.update(company_id=chosen["id"], company_name=chosen["name"])
    _save(user, cfg)
    return {"status": "connected", "company": chosen}


@_friendly
def status():
    cfg, _ = _load(_owner())
    if not cfg:
        return {"status": "not_connected"}
    return {"status": "connected" if cfg.get("company_id") else "choose_company", "username": cfg["username"],
            "company": {"id": cfg.get("company_id"), "name": cfg.get("company_name")}}


@_friendly
def disconnect():
    user = _user()
    fx.set_password(STORE, user, "password", "")
    fx.set_password(STORE, user, "config", "")
    fx.db.commit()
    return {"status": "disconnected"}


def _list(path, search_field, query, limit, extra_filter=None):
    cfg, password = _need()
    filters = []
    if query:
        filters.append("substringof('%s',%s)" % (odata_text(query), search_field))
    if extra_filter:
        filters.append(extra_filter)
    params = {"$top": max(1, min(int(limit or 20), MAX_TOP))}
    if filters:
        params["$filter"] = " and ".join(filters)
    rows, total = _results(_call(cfg, password, path, params))
    return {"status": "ok", "results": rows, "total": total}


@_friendly
def customers(query=None, limit=20):
    return _list("Customer/Get", "Name", query, limit)


@_friendly
def suppliers(query=None, limit=20):
    return _list("Supplier/Get", "Name", query, limit)


@_friendly
def items(query=None, limit=20):
    return _list("Item/Get", "Description", query, limit)


@_friendly
def invoices(query=None, customer_id=None, unpaid_only=0, limit=20):
    """Sales (tax) invoices, newest first. query matches the customer name."""
    extra = []
    if customer_id:
        extra.append("CustomerId eq %d" % int(customer_id))
    if int(unpaid_only or 0):
        extra.append("AmountDue gt 0")
    res = _list("TaxInvoice/Get", "CustomerName", query, limit, " and ".join(extra) or None)
    res["results"] = sorted(res["results"], key=lambda r: r.get("Date") or "", reverse=True)
    return res


@_friendly
def invoice(invoice_id):
    cfg, password = _need()
    return {"status": "ok", "invoice": _call(cfg, password, "TaxInvoice/Get/%d" % int(invoice_id))}


@_friendly
def create_customer(name, email=None, mobile=None, tax_reference=None):
    """A write: asks first."""
    if not (name or "").strip():
        raise SageError("Give the customer a name.")
    cfg, password = _need()
    body = {"Name": name.strip(), "Email": email, "Mobile": mobile, "TaxReference": tax_reference}
    saved = _call(cfg, password, "Customer/Save", body={k: v for k, v in body.items() if v})
    return {"status": "created", "customer": saved}


def invoice_body(customer_id, lines, date=None, due_date=None, reference=None, message=None):
    """Builds TaxInvoice/Save's body. lines: [{description, quantity, unit_price, item_id?, tax_type_id?}]."""
    if isinstance(lines, str):
        lines = json.loads(lines)
    if not customer_id or not lines:
        raise SageError("Say which customer and what to invoice.")
    out = []
    for ln in lines:
        qty = float(ln.get("quantity") or 1)
        price = float(ln.get("unit_price") or 0)
        row = {"Description": ln.get("description") or "", "Quantity": qty, "UnitPriceExclusive": price}
        if ln.get("item_id"):
            row["SelectionId"] = int(ln["item_id"])
            row["LineType"] = 0  # item
        if ln.get("tax_type_id"):
            row["TaxTypeId"] = int(ln["tax_type_id"])
        out.append(row)
    body = {"CustomerId": int(customer_id), "Lines": out}
    for k, v in (("Date", date), ("DueDate", due_date), ("Reference", reference), ("Message", message)):
        if v:
            body[k] = v
    return body


@_friendly
def create_invoice(customer_id, lines, date=None, due_date=None, reference=None, message=None):
    """Creates a sales (tax) invoice in Sage. A write: asks first. It is not emailed from here."""
    body = invoice_body(customer_id, lines, date, due_date, reference, message)
    cfg, password = _need()
    saved = _call(cfg, password, "TaxInvoice/Save", body=body)
    return {"status": "created", "invoice": saved}


_R = _inspect.Parameter.empty

_SAGE_CMDS = [
    ("connect", connect, [("username", _R), ("password", _R), ("company_id", None)], ("POST",)),
    ("status", status, [], None),
    ("disconnect", disconnect, [], ("POST",)),
    ("companies", companies, [], None),
    ("select_company", select_company, [("company_id", _R)], ("POST",)),
    ("customers", customers, [("query", None), ("limit", 20)], None),
    ("suppliers", suppliers, [("query", None), ("limit", 20)], None),
    ("items", items, [("query", None), ("limit", 20)], None),
    ("invoices", invoices, [("query", None), ("customer_id", None), ("unpaid_only", 0), ("limit", 20)], None),
    ("invoice", invoice, [("invoice_id", _R)], None),
    ("create_customer", create_customer, [("name", _R), ("email", None), ("mobile", None),
                                          ("tax_reference", None)], ("POST",)),
    ("create_invoice", create_invoice, [("customer_id", _R), ("lines", _R), ("date", None), ("due_date", None),
                                        ("reference", None), ("message", None)], ("POST",)),
]

_CMDS = [("api.connectors.sage." + name, fn, params, methods) for name, fn, params, methods in _SAGE_CMDS]

from pulsar import sdk_cmds_v16 as sc  # noqa: E402

for _path, _fn, _params, _methods in _CMDS:
    sc.fn(_path, _params, _fn, guest=False, methods=_methods or ("GET", "POST"))
