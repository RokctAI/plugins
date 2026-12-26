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

"""Email connector, shared by ERP and Sticks (Ray, 2026-12-07): "setups for things like emails need to be plugins
that even those not using ai can connect and its connected in both sides ... this way we curate for both sides".

It lives in core Pulsar, not in the Sticks SDK, so an ERP-only tenant (no AI plan) can connect a mailbox, and the
same connection keeps working when they add Sticks, or go hands-on after their credits run out. Moved here from
agent/pulsar/cmds.py. The password-store key is unchanged ("Sticks Email Account"), so mailboxes connected before
the move stay connected. Path: api.connectors.email.* (the old api.sticks.email.* name was dropped 2026-12-07).

Original notes:
Email connector for people without Gmail (Ray, 28 Nov 2026): any mailbox over IMAP (read) and SMTP (send).

Ray's rules:
- One setup: the user types email and password once; IMAP and SMTP servers are found from the address
  (known providers, then imap./smtp./mail. of the domain). Server fields are a fallback only.
- No inbox in the platform. Nothing here stores messages: a Stick reads the mailbox only when asked (search / read),
  live, and keeps nothing.
- Nobody reads along with every email (Ray 2026-12-24: "I don't want sticks to watch every email that comes in it will
  eat budget of my users"). A Stick waits for the answers to the emails it sent and for senders it was told to wait
  for. The engine asks for those with incoming, which looks at the top lines of new mail here and hands out only the
  ones somebody waits for.
- Sticks never see the password. It is stored encrypted in the Pulsar password store (fx.set_password) and is
  never returned by any cmd.
- Sending is a write: the Sticks plugin over these cmds marks send as a write, so the Approve/Decline ask card
  shows before anything leaves.

IMAP over POP3: POP3 only downloads, cannot search on the server, has no folders and cannot send. IMAP + SMTP
covers reading in place and sending with the same login.
"""

import datetime
import email
import email.header
import email.utils
import imaplib
import ipaddress
import os
import json
import re
import smtplib
import socket
import ssl
from email.message import EmailMessage

from pulsar import sdk_fx_v16 as fx
from pulsar import connector_access

STORE = "Sticks Email Account"  # password-store key only; no doctype, no rows of mail
connector_access.keeps(STORE)  # a person's mailbox login goes with their account
TIMEOUT = 20
MAX_LIMIT = 25
BODY_CHARS = 10000  # of one email at once; the engine cuts any tool's answer at 12,000

# Known providers: domain -> (imap host, imap port, smtp host, smtp port). Port 465 = SSL, 587 = STARTTLS.
PROVIDERS = {
    "outlook.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "hotmail.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "live.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "msn.com": ("outlook.office365.com", 993, "smtp.office365.com", 587),
    "yahoo.com": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465),
    "ymail.com": ("imap.mail.yahoo.com", 993, "smtp.mail.yahoo.com", 465),
    "icloud.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587),
    "me.com": ("imap.mail.me.com", 993, "smtp.mail.me.com", 587),
    "aol.com": ("imap.aol.com", 993, "smtp.aol.com", 465),
    "zoho.com": ("imap.zoho.com", 993, "smtp.zoho.com", 465),
    "gmx.com": ("imap.gmx.com", 993, "mail.gmx.com", 587),
    "mail.com": ("imap.mail.com", 993, "smtp.mail.com", 587),
    "webmail.co.za": ("imap.webmail.co.za", 993, "smtp.webmail.co.za", 465),
    "mweb.co.za": ("imap.mweb.co.za", 993, "smtp.mweb.co.za", 465),
    "gmail.com": ("imap.gmail.com", 993, "smtp.gmail.com", 465),
}

EMAIL_RE = re.compile(r"^[^@\s]+@([^@\s]+\.[^@\s]+)$")


class EmailError(Exception):
    """A friendly, user-safe line; detail goes to the log."""


# -- server discovery and connections ----------------------------------------------------------------------

def candidates(address, imap_host=None, imap_port=None, smtp_host=None, smtp_port=None):
    """Server settings to try, best first. Manual fields win; then the known provider; then common names."""
    m = EMAIL_RE.match((address or "").strip())
    if not m:
        raise EmailError("That email address does not look right.")
    domain = m.group(1).lower()
    if imap_host and smtp_host:
        ports = [int(smtp_port)] if smtp_port else [465, 587]
        return [(imap_host, int(imap_port or 993), smtp_host, p) for p in ports]
    out = []
    if domain in PROVIDERS:
        out.append(PROVIDERS[domain])
    for i, s in (("imap", "smtp"), ("mail", "mail"), ("", "")):
        for sp in (465, 587):
            out.append((imap_host or ("%s.%s" % (i, domain) if i else domain), int(imap_port or 993),
                        smtp_host or ("%s.%s" % (s, domain) if s else domain), int(smtp_port or sp)))
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


IMAP_PORTS = (993,)
SMTP_PORTS = (465, 587)


def check_host(host, port, allowed):
    """Refuses ports other than the mail ones and any host that resolves to a non-public address (no reaching
    the platform's own network). Called before any socket to the mailbox is opened."""
    if int(port) not in allowed:
        raise EmailError("Please use the mail ports (IMAP 993, SMTP 465 or 587).")
    try:
        infos = socket.getaddrinfo(host, int(port), proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise OSError("unknown host")
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise EmailError("That mail server address is not allowed.")


def _imap(cfg, password):
    check_host(cfg["imap_host"], cfg["imap_port"], IMAP_PORTS)
    conn = imaplib.IMAP4_SSL(cfg["imap_host"], cfg["imap_port"], ssl_context=ssl.create_default_context(),
                             timeout=TIMEOUT)
    conn.login(cfg["email"], password)
    return conn


def _smtp(cfg, password):
    check_host(cfg["smtp_host"], cfg["smtp_port"], SMTP_PORTS)
    ctx = ssl.create_default_context()
    if int(cfg["smtp_port"]) == 465:
        conn = smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], context=ctx, timeout=TIMEOUT)
    else:
        conn = smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=TIMEOUT)
        conn.starttls(context=ctx)
    conn.login(cfg["email"], password)
    return conn


def _user():
    """The signed-in person, by the name their mailbox is kept under (pulsar.connector_access.kept_under). A Stick may
    not connect or disconnect a mailbox: only the person, on their screen."""
    user = fx.session.user
    if not user or user == "Guest":
        raise EmailError("Please sign in first.")
    if _stick_requester(user) is not None:
        raise EmailError("Only you can connect or disconnect your mailbox.")
    return connector_access.kept_under(user)


def _stick_requester(user):
    """Shared rule, see pulsar.connector_access.stick_requester."""
    return connector_access.stick_requester(user)


def _mailbox_owner():
    """Shared rule, see pulsar.connector_access.mailbox_owner; by the name their mailbox is kept under."""
    return connector_access.kept_under(connector_access.mailbox_owner(EmailError))


def _load(user):
    raw = fx.get_password(STORE, user, "config", raise_exception=False)
    password = fx.get_password(STORE, user, "password", raise_exception=False)
    if not raw or not password:
        return None, None
    return json.loads(raw), password


def _friendly(fn):
    """Wraps a cmd: user-safe lines out, detail to the log; never echoes the password."""
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except EmailError as e:
            return {"status": "error", "message": str(e)}
        except (imaplib.IMAP4.error, smtplib.SMTPAuthenticationError):
            return {"status": "error", "message": "The mailbox did not accept the login."}
        except Exception:
            fx.log_error("email connector", fx.get_traceback())
            return {"status": "error", "message": "We could not reach the mailbox. Please try again."}
    run.__name__ = fn.__name__
    run.__wrapped__ = fn
    return run


# -- cmds -----------------------------------------------------------------------------------------------------

@_friendly
def connect(email_address, password, imap_host=None, imap_port=None, smtp_host=None, smtp_port=None):
    """One setup: finds the servers, checks that both reading and sending log in, then stores the account."""
    user = _user()
    if not password:
        raise EmailError("Please type the mailbox password.")
    address = email_address.strip()
    imap_ok = None
    for ih, ip, sh, sp in candidates(address, imap_host, imap_port, smtp_host, smtp_port):
        cfg = {"email": address, "imap_host": ih, "imap_port": ip, "smtp_host": sh, "smtp_port": sp}
        if imap_ok is None or (imap_ok["imap_host"], imap_ok["imap_port"]) != (ih, ip):
            try:
                _imap(cfg, password).logout()
                imap_ok = cfg
            except EmailError:
                raise
            except imaplib.IMAP4.error:
                raise EmailError("The mailbox did not accept the login. Some providers need an app password.")
            except Exception:
                continue
        cfg.update(imap_host=imap_ok["imap_host"], imap_port=imap_ok["imap_port"])
        try:
            _smtp(cfg, password).quit()
        except EmailError:
            raise
        except smtplib.SMTPAuthenticationError:
            raise EmailError("Reading works but sending was refused. Some providers need an app password.")
        except Exception:
            continue
        fx.set_password(STORE, user, "password", password)
        fx.set_password(STORE, user, "config", json.dumps(cfg))
        fx.db.commit()
        return {"status": "connected", "email": address, "imap_host": cfg["imap_host"],
                "smtp_host": cfg["smtp_host"]}
    return {"status": "needs_servers",
            "message": "We could not find this mailbox's servers. Please add them below."}


@_friendly
def status():
    cfg, _ = _load(_mailbox_owner())
    if not cfg:
        return {"status": "not_connected"}
    return {"status": "connected", "email": cfg["email"], "imap_host": cfg["imap_host"],
            "smtp_host": cfg["smtp_host"]}


@_friendly
def disconnect():
    user = _user()
    fx.set_password(STORE, user, "password", "")
    fx.set_password(STORE, user, "config", "")
    fx.db.commit()
    return {"status": "not_connected"}


def _decode(value):
    parts = []
    for text, enc in email.header.decode_header(value or ""):
        parts.append(text.decode(enc or "utf-8", "replace") if isinstance(text, bytes) else text)
    return "".join(parts)


def _need():
    cfg, password = _load(_mailbox_owner())
    if not cfg:
        raise EmailError("No mailbox is connected yet.")
    return cfg, password


def _imap_quote(text):
    return '"%s"' % str(text).replace("\\", "\\\\").replace('"', '\\"')


def _is_spam(conn, folder):
    """Whether the mailbox itself calls this folder its Junk, whatever its name."""
    if str(folder or "INBOX").upper() == "INBOX":
        return False
    rows = conn.list('""', _imap_quote(folder))[1] or []
    return any(b"\\junk" in (r[0] if isinstance(r, tuple) else r or b"").lower() for r in rows)


TRASH_NAMES = {"trash", "bin", "deleted", "deleted items", "deleted messages", "recycle bin"}


def _all_folders(conn):
    """Every folder of the mailbox: [(name, its marks in lower case, what stands between a folder and one inside it)]."""
    out = []
    for row in conn.list()[1] or []:
        line, name = row if isinstance(row, tuple) else (row, None)  # a name with odd characters comes on its own
        text = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line or "")
        m = re.match(r'\((?P<flags>[^)]*)\) (?P<between>NIL|"(?:\\.|[^"\\])*") (?P<name>.+)$', text, re.S)
        if not m:
            continue
        between = "" if m.group("between") == "NIL" else re.sub(r"\\(.)", r"\1", m.group("between")[1:-1])
        if name is None:
            name = m.group("name").strip()
            if name[:1] == '"':
                name = re.sub(r"\\(.)", r"\1", name[1:-1])
        else:
            name = name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
        out.append((name, m.group("flags").lower().split(), between))
    return out


def _in_marked(every, folder, mark, names=()):
    """Whether folder is the one the mailbox marks so (\\trash, \\junk), or lies inside it. A mailbox that marks no folder
    at all is read by the usual names."""
    marked = [(name, between) for name, flags, between in every if mark in flags]
    if not marked:
        marked = [(name, between) for name, _, between in every
                  if (name.split(between)[-1] if between else name).strip().lower() in names]
    asked = str(folder).strip().lower()
    return any(asked == name.lower() or between and asked.startswith(name.lower() + between) for name, between in marked)


def _for_the_guards(conn, folder, *mails):
    """What the engine's guards need to know (sticks-server patch 0010), one dict per email: what the server that
    received it wrote down about who sent it, and that it lies in Spam. That note is not proof, since a server that checks
    nothing leaves standing whatever the sender wrote there: the engine only ever makes a warning of it."""
    spam = {"labels": ["Junk"]} if _is_spam(conn, folder) else {}
    out = []
    for h in mails:
        found = [" ".join(str(v).split()) for v in h.get_all("Authentication-Results") or []]
        by = [v.split(";")[0].split(" ")[0].lower() for v in found]
        note = "; ".join(v for v, who in zip(found, by) if who == by[0])
        out.append({**spam, **({"auth_results_unproven": note} if note else {})})
    return out


@_friendly
def search(query=None, folder="INBOX", limit=10, unread_only=0):
    """Newest matching messages, headers only. Live on the server; nothing is kept."""
    cfg, password = _need()
    limit = max(1, min(int(limit or 10), MAX_LIMIT))
    conn = _imap(cfg, password)
    try:
        conn.select(_imap_quote(folder or "INBOX"), readonly=True)
        typ, data = run_search(conn, query, unread_only)
        uids = (data[0] or b"").split()[-limit:][::-1]
        rows, heads = [], []
        for uid in uids:
            typ, msg = conn.uid("FETCH", uid, "(FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE AUTHENTICATION-RESULTS)])")
            head = next((p[1] for p in msg if isinstance(p, tuple)), b"")
            h = email.message_from_bytes(head)
            flags = b" ".join(p[0] for p in msg if isinstance(p, tuple))
            rows.append({"uid": uid.decode(), "from": _decode(h.get("From")), "to": _decode(h.get("To")),
                         "subject": _decode(h.get("Subject")), "date": h.get("Date"),
                         "unread": b"\\Seen" not in flags})
            heads.append(h)
        for row, more in zip(rows, _for_the_guards(conn, folder, *heads)):
            row.update(more)
        return {"status": "ok", "folder": folder, "messages": rows}
    finally:
        conn.logout()


def run_search(conn, query, unread_only=0):
    """UID SEARCH; a query goes as a UTF-8 literal so names like "Ruan" with accents work."""
    crit = ["UNSEEN"] if int(unread_only or 0) else ["ALL"]
    if not query:
        return conn.uid("SEARCH", *crit)
    conn.literal = str(query).encode("utf-8")
    return conn.uid("SEARCH", "CHARSET", "UTF-8", *crit, "TEXT")


ENTITIES = {"rsquo": "'", "lsquo": "'", "ldquo": '"', "rdquo": '"', "nbsp": " "}


_HIDING = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(\.0+)?(?![.\d])|font-size\s*:\s*0(\.0+)?(px|pt|em|rem|%)?(?![.\d])"
    r"|(?<![-\w])color\s*:\s*(#fff(fff)?\b|white\b|rgba?\(\s*255\s*,\s*255\s*,\s*255)|max-height\s*:\s*0(?![.\d])|transparent", re.I)
_OPEN = re.compile(r"<([a-z][\w-]*)\b[^>]*>", re.I)
_ALONE = re.compile(r"(br|hr|img|input|meta|link|area|base|col|embed|source|track|wbr)$", re.I)


def _hides(tag):
    style = re.search(r"""\sstyle\s*=\s*("[^"]*"|'[^']*')""", tag, re.I)
    return bool(style and _HIDING.search(style.group(1)) or re.search(r"\shidden(?=[\s=>/])", tag, re.I)
                or re.search(r"""\saria-hidden\s*=\s*["']?true""", tag, re.I))


def seen_html(page):
    """An HTML email without what a person who opens it never sees. The engine does the same for HTML it gets
    (sticks-server patch 0010); here the HTML becomes plain words, so it has to go first."""
    out, last, at = [], 0, 0
    while True:
        m = _OPEN.search(page, at)
        if not m:
            return "".join(out) + page[last:]
        at = m.end()
        if not _hides(m.group(0)):
            continue
        out.append(page[last:m.start()])
        if not _ALONE.match(m.group(1)) and not m.group(0).endswith("/>"):
            depth, end = 1, len(page)
            for s in re.compile(r"<(/?)%s\b[^>]*>" % re.escape(m.group(1)), re.I).finditer(page, at):
                depth += -1 if s.group(1) else 0 if s.group(0).endswith("/>") else 1
                if depth == 0:
                    end = s.end()
                    break
            at = end
        last = at


def html_text(page):
    """The words of an HTML email. A link keeps its address unless that is the long kind that only counts clicks."""
    import html
    page = re.sub(r"(?s)<!--.*?(-->|$)", "", page)
    page = seen_html(re.sub(
        r"(?is)<(style|script|head|title|iframe|object|noscript|template|svg)\b.*?(</\1\s*>|\Z)", "", page))

    def link(m):
        return m.group(2) if len(m.group(1)) > 150 or m.group(1) in m.group(2) else "%s (%s)" % (m.group(2), m.group(1))
    page = re.sub(r"""(?is)<a\b[^>]*\bhref\s*=\s*["'](https?:[^"']+)["'][^>]*>(.*?)</a\s*>""", link, page)
    page = re.sub(r"(?i)<(br|/p|/div|/tr|/li|/h[1-6]|/table)\b[^>]*>", "\n", page)
    page = re.sub(r"(?i)</t[dh]\s*>", " ", page)
    page = re.sub(r"<[^>]+>", "", page)
    return html.unescape(re.sub(r"&(\w+);", lambda m: ENTITIES.get(m.group(1).lower(), m.group(0)), page))


def tidy(text):
    """Runs of blanks and empty lines, and the unseen characters newsletters fill up with, only cost credits."""
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub("[\u00ad\u034f\u200b-\u200f\u2060\ufeff]", "", text)
    text = re.sub(r" ?\n ?", "\n", re.sub(r"[^\S\n]+", " ", text))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def without_quoted(text):
    """The new words of a reply, without the earlier emails it quotes below them. Everything stays when somebody wrote
    between or under the quoted lines, or when there are no words above them."""
    at = re.search(r"\n(On [^\n]{5,200}(?:\n[^\n]{0,100})? wrote:|-{2,} ?Original Message ?-{2,}|_{10,}\nFrom: )", text)
    if not at or not text[:at.start()].strip():
        return text
    if at.group(1).startswith("On ") and any(li.strip() and not li.startswith(">") for li in text[at.end():].split("\n")):
        return text
    return text[:at.start()].strip()


def _decoded(part):
    raw = part.get_payload(decode=True) or b""
    try:
        return raw.decode(part.get_content_charset() or "utf-8", "replace")
    except LookupError:  # a character set nobody knows
        return raw.decode("utf-8", "replace")


def _text_body(msg):
    for kind, words in (("text/plain", lambda t: t), ("text/html", html_text)):
        for part in msg.walk():
            if part.get_content_type() == kind and not part.get_filename():
                text = tidy(words(_decoded(part)))
                if text:
                    return text
    return ""


def _yes(value):
    return str(value or "").strip().lower() in ("1", "true", "yes")


@_friendly
def read(uid, folder="INBOX", with_quoted=0, start=0):
    """One message: headers, plain text and attachment names. Read-only: it stays unread on the server. The earlier
    emails quoted below a reply are left out unless asked for, and a long text comes in pieces."""
    cfg, password = _need()
    conn = _imap(cfg, password)
    try:
        conn.select(_imap_quote(folder or "INBOX"), readonly=True)
        typ, data = conn.uid("FETCH", str(uid).encode(), "(BODY.PEEK[])")
        raw = next((p[1] for p in data if isinstance(p, tuple)), None)
        if raw is None:
            raise EmailError("That message was not found.")
        msg = email.message_from_bytes(raw)
        files = [_decode(p.get_filename()) for p in msg.walk() if p.get_filename()]
        whole = _text_body(msg)
        text = whole if _yes(with_quoted) else without_quoted(whole)
        start = max(0, int(start or 0))
        out = {"status": "ok", "uid": str(uid), "from": _decode(msg.get("From")), "to": _decode(msg.get("To")),
               "cc": _decode(msg.get("Cc")), "subject": _decode(msg.get("Subject")), "date": msg.get("Date"),
               "message_id": msg.get("Message-ID"), "body": text[start:start + BODY_CHARS], "attachments": files}
        out.update(_for_the_guards(conn, folder, msg)[0])
        if len(text) > start + BODY_CHARS:
            out["read_on_from"] = start + BODY_CHARS
        if len(text) < len(whole):
            out["quoted_left_out"] = True
        return out
    finally:
        conn.logout()


# -- a file attached to an email (Ray 2026-12-24: "Yes, add attachments") ---------------------------------------------

MOST_FILE_BYTES = 20 * 1024 * 1024
MOST_MAIL_BYTES = 45 * 1024 * 1024  # as it travels: a file grows by a third, and an email can hold several


@_friendly
def open_file(uid, filename, folder="INBOX", which_one=None):
    """One attached file, for the Sticks engine: it opens the file and gives the Stick what it says (sticks-server
    open-file.ts); the bytes go no further. Read-only, from the asking person's own mailbox, and nothing is kept."""
    import base64
    cfg, password = _need()
    if not re.fullmatch(r"\d+", str(uid)):
        raise EmailError("That message was not found.")
    conn = _imap(cfg, password)
    try:
        if _is_spam(conn, folder):
            raise EmailError("This email is in Spam: a file that came with it is not opened. The owner can move the email to the inbox first.")
        conn.select(_imap_quote(folder or "INBOX"), readonly=True)
        typ, data = conn.uid("FETCH", str(uid).encode(), "(RFC822.SIZE)")
        line = b" ".join(p[0] if isinstance(p, tuple) else p for p in data or [] if p)
        size = re.search(rb"RFC822\.SIZE (\d+)", line)
        if size and int(size.group(1)) > MOST_MAIL_BYTES:
            raise EmailError("This email is too large to open a file from.")
        typ, data = conn.uid("FETCH", str(uid).encode(), "(BODY.PEEK[])")
        raw = next((p[1] for p in data if isinstance(p, tuple)), None)
    finally:
        conn.logout()
    if raw is None:
        raise EmailError("That message was not found.")
    files = [(_decode(p.get_filename()), p) for p in email.message_from_bytes(raw).walk() if p.get_filename()]
    seen = [name for name, _ in files]
    named = [f for f in files if f[0].strip().lower() == str(filename or "").strip().lower()]
    if len(named) > 1 and not which_one:
        return {"status": "error", "message": "%d files have this name: say which with which_one." % len(named), "attachments": seen}
    which = max(1, int(which_one or 1)) - 1
    if which >= len(named):
        return {"status": "error", "message": "This email has no such file." if files else "This email has no files.", "attachments": seen}
    name, part = named[which]
    inside = part.get_payload(decode=True)
    if inside is None:  # an email attached to the email
        inside = b"\r\n".join(p.as_bytes() for p in part.get_payload()) if part.is_multipart() else b""
    if len(inside) > MOST_FILE_BYTES:
        return {"status": "error", "message": "It is over 20 MB, which is too large to open here. Ask for a smaller one."}
    return {"status": "ok", "name": name, "data": base64.b64encode(inside).decode()}


# -- mail a Stick waits for (Ray 2026-12-24: "Yes, build tracking") --------------------------------------------------

LOOK_AT_ONCE = 200
MOST_IN_A_LOOK = 2000
_LINES = "FROM SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES AUTO-SUBMITTED X-AUTOREPLY X-AUTORESPOND PRECEDENCE"
_ID = re.compile(r"<[^<>\s]+>")


def _list(value):
    if isinstance(value, str):
        value = json.loads(value) if value.strip().startswith("[") else [value]
    return [str(v).strip() for v in value or [] if str(v or "").strip()]


def _by_machine(h):
    """An answer a machine wrote: out of office, "we got your mail"."""
    return bool(re.match(r"auto-(replied|generated)", h.get("Auto-Submitted") or "", re.I) or h.get("X-Autoreply")
                or h.get("X-Autorespond") or re.match(r"(auto_reply|bulk|junk)\s*$", (h.get("Precedence") or "").strip(), re.I))


def _box_state(conn, name):
    got = (conn.response(name)[1] or [None])[0]
    return int(got) if got else None


@_friendly
def incoming(message_ids=None, senders=None, subjects=None, cursor=None, since=None):
    """The emails that came in since the last look and that somebody waits for: answers to the emails named by their
    message ids, mail from the senders, and mail with one of the subject words. One sign-in, and only the top lines of
    new mail are read here; anything else in the mailbox is neither opened nor told. cursor is what the last look gave
    back; without one it starts from the day of since (YYYY-MM-DD), or from now."""
    cfg, password = _need()
    ids, subjects = set(_list(message_ids)), [s.lower() for s in _list(subjects)]
    senders = {s.lower() for s in _list(senders)}
    if isinstance(cursor, str):
        cursor = json.loads(cursor) if cursor.strip() else None
    conn = _imap(cfg, password)
    try:
        conn.select("INBOX", readonly=True)
        validity, following = _box_state(conn, "UIDVALIDITY"), _box_state(conn, "UIDNEXT")
        first = 1
        if cursor and cursor.get("validity") == validity:
            first = int(cursor.get("next") or 1)
            if following and following <= first:
                return {"status": "ok", "messages": [], "cursor": cursor}
            typ, data = conn.uid("SEARCH", "UID", "%d:*" % first)
        elif since:
            day = datetime.date.fromisoformat(str(since)[:10])
            typ, data = conn.uid("SEARCH", "SINCE", "%d-%s-%d" % (day.day, _MONTHS[day.month - 1], day.year))
        else:
            typ, data = conn.uid("SEARCH", "ALL")
        # "5:*" also gives the newest email when nothing is newer than 5.
        uids = sorted(u for u in (int(x) for x in (data[0] or b"").split()) if u >= first)
        if not cursor and not since:
            return {"status": "ok", "messages": [], "cursor": {"validity": validity, "next": max(uids[-1:] + [0]) + 1}}
        uids = uids[:MOST_IN_A_LOOK]
        found = []
        for i in range(0, len(uids), LOOK_AT_ONCE):
            some = ",".join(str(u) for u in uids[i:i + LOOK_AT_ONCE]).encode()
            typ, msg = conn.uid("FETCH", some, "(UID BODY.PEEK[HEADER.FIELDS (%s)])" % _LINES)
            for part in msg or []:
                uid = re.search(rb"UID (\d+)", part[0]) if isinstance(part, tuple) else None
                if uid:
                    row = _waited_for(conn, uid.group(1).decode(), email.message_from_bytes(part[1]), cfg["email"].lower(),
                                      ids, senders, subjects)
                    if row:
                        found.append(row)
        return {"status": "ok", "messages": found,
                "cursor": {"validity": validity, "next": max([first, *(u + 1 for u in uids[-1:])])}}
    finally:
        conn.logout()


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _waited_for(conn, uid, h, own, ids, senders, subjects):
    """One new email as the engine gets it, or None when nobody waits for it."""
    sender = email.utils.parseaddr(_decode(h.get("From")))[1].lower()
    if sender == own:
        return None
    subject = _decode(h.get("Subject"))
    answers = [i for i in _ID.findall("%s %s" % (h.get("In-Reply-To") or "", h.get("References") or "")) if i in ids]
    bounced = bool(re.match(r"(mailer-daemon|postmaster)@", sender))
    if bounced and not answers and ids:
        # "Could not be delivered" often names the email it is about only further down.
        typ, got = conn.uid("FETCH", uid.encode(), "(BODY.PEEK[]<0.65536>)")
        text = next((p[1] for p in got or [] if isinstance(p, tuple)), b"").decode("utf-8", "replace")
        answers = [i for i in dict.fromkeys(_ID.findall(text)) if i in ids]
    if not (answers or sender in senders or any(s in subject.lower() for s in subjects)):
        return None
    return {"uid": uid, "message_id": h.get("Message-ID"), "from": _decode(h.get("From")), "sender": sender, "subject": subject,
            "date": h.get("Date"), "answers": list(dict.fromkeys(answers)), "auto": not bounced and _by_machine(h), "bounced": bounced}


MAX_ATTACHMENTS = 10
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024


def add_attachments(msg, attachments):
    """Attaches files the engine read from the Stick's computer: [{"name", "data" (base64)}], 10 files, 20 MB.
    Ray 2026-12-07: quotes, invoices and tender bid packs need attachments; their absence was a bug."""
    import base64
    import binascii
    import mimetypes
    if not attachments:
        return
    if isinstance(attachments, str):
        attachments = json.loads(attachments)
    if not isinstance(attachments, list) or len(attachments) > MAX_ATTACHMENTS:
        raise EmailError(f"Attach at most {MAX_ATTACHMENTS} files.")
    total = 0
    for a in attachments:
        name = os.path.basename(str((a or {}).get("name") or "")).strip() or "file"
        try:
            data = base64.b64decode((a or {}).get("data") or "", validate=True)
        except (binascii.Error, ValueError):
            raise EmailError(f"Could not read the attachment {name}.")
        total += len(data)
        if total > MAX_ATTACHMENT_BYTES:
            raise EmailError("Attachments are over 20 MB in all.")
        kind = (mimetypes.guess_type(name)[0] or "application/octet-stream").split("/", 1)
        msg.add_attachment(data, maintype=kind[0], subtype=kind[1], filename=name)


def build_message(sender, to, subject, body, cc=None, in_reply_to=None):
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject or ""
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=sender.split("@")[-1])
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body or "")
    return msg


@_friendly
def send(to, subject, body, cc=None, in_reply_to=None, attachments=None):
    """Sends one email from the connected mailbox. A write: the Stick asks the owner (Approve/Decline) first.
    This is the person's own mailbox: tenders by email go only this way, never from our platform email (Ray 2026-12-07)."""
    cfg, password = _need()
    if not to or not all(EMAIL_RE.match(a.strip()) for a in re.split(r"[,;]", to) if a.strip()):
        raise EmailError("Please check the recipient address.")
    msg = build_message(cfg["email"], to, subject, body, cc, in_reply_to)
    add_attachments(msg, attachments)
    conn = _smtp(cfg, password)
    try:
        conn.send_message(msg)
    finally:
        conn.quit()
    return {"status": "sent", "to": to, "subject": subject, "message_id": msg["Message-ID"],
            "attachments": [p.get_filename() for p in msg.iter_attachments()]}


import inspect as _inspect  # noqa: E402
_R = _inspect.Parameter.empty

# -- skills on request (Ray 28 Nov: bulk unsubscribe, reply in my style, tidy my inbox) ----------------------

MAX_SCAN = 200
UNSUB_TIMEOUT = 15


@_friendly
def folders():
    """The mailbox's folders, so a Stick finds Sent (for "reply in my style") and Archive (for "tidy")."""
    cfg, password = _need()
    conn = _imap(cfg, password)
    try:
        typ, data = conn.list()
        out = []
        for line in data or []:
            text = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
            m = re.match(r'\((?P<flags>[^)]*)\) "?[^ "]*"? (?P<name>.+)$', text)
            if m:
                out.append({"name": m.group("name").strip().strip('"'), "flags": m.group("flags").split()})
        return {"status": "ok", "folders": out}
    finally:
        conn.logout()


def parse_unsubscribe(header, post_header=None):
    """List-Unsubscribe header -> {"mailto": addr or None, "https": url or None, "one_click": bool}."""
    found = re.findall(r"<([^>]+)>", header or "")
    mailto = next((u[7:].split("?")[0] for u in found if u.lower().startswith("mailto:")), None)
    https = next((u for u in found if u.lower().startswith("https://")), None)
    one_click = bool(https and post_header and "one-click" in post_header.lower())
    return {"mailto": mailto, "https": https, "one_click": one_click}


@_friendly
def senders(folder="INBOX", limit=100):
    """Who writes most in the newest `limit` emails, and which of them offer an unsubscribe. Headers only."""
    cfg, password = _need()
    limit = max(1, min(int(limit or 100), MAX_SCAN))
    conn = _imap(cfg, password)
    try:
        conn.select(_imap_quote(folder or "INBOX"), readonly=True)
        typ, data = conn.uid("SEARCH", "ALL")
        uids = (data[0] or b"").split()[-limit:]
        by = {}
        if uids:
            typ, msg = conn.uid("FETCH", b",".join(uids),
                                "(BODY.PEEK[HEADER.FIELDS (FROM LIST-UNSUBSCRIBE LIST-UNSUBSCRIBE-POST)])")
            for part in msg:
                if not isinstance(part, tuple):
                    continue
                uid = re.search(rb"UID (\d+)", part[0])
                h = email.message_from_bytes(part[1])
                name, addr = email.utils.parseaddr(_decode(h.get("From")))
                addr = addr.lower()
                row = by.setdefault(addr, {"sender": addr, "name": name, "count": 0, "uids": [], "unsubscribe": None})
                row["count"] += 1
                if uid:
                    row["uids"].append(uid.group(1).decode())
                if h.get("List-Unsubscribe") and not row["unsubscribe"]:
                    row["unsubscribe"] = parse_unsubscribe(h.get("List-Unsubscribe"), h.get("List-Unsubscribe-Post"))
        rows = sorted(by.values(), key=lambda r: -r["count"])
        for r in rows:
            r["uids"] = r["uids"][-50:]
        return {"status": "ok", "folder": folder, "scanned": len(uids), "senders": rows[:40]}
    finally:
        conn.logout()


def _https_post_one_click(url):
    """RFC 8058 one-click unsubscribe: POST List-Unsubscribe=One-Click to a public https address only."""
    import urllib.parse
    import urllib.request
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise EmailError("That unsubscribe link is not safe to use.")
    check_host(u.hostname, u.port or 443, (443,))
    req = urllib.request.Request(url, data=b"List-Unsubscribe=One-Click", method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(req, timeout=UNSUB_TIMEOUT) as r:
        return r.status


# Hard rule (Ray 2026-12-11, after another assistant unsubscribed him when he only asked it to organise his mail):
# unsubscribing needs the owner's own words asking for it. "Organise", "clean up", "sort", "tidy" never unsubscribe.
ASKS_TO_UNSUBSCRIBE = re.compile(
    r"\bunsubscrib|\bopt[ -]?out\b|\bstop (getting|receiving|sending)\b|\btake me off\b|\bremove me from\b", re.I)
UNDO_KEY = "unsubscribed"  # the undo list, kept in the same password store entry as the mailbox (no rows of mail)
UNDO_MAX = 500


def asks_to_unsubscribe(owner_words):
    return bool(ASKS_TO_UNSUBSCRIBE.search(owner_words or ""))


def _undo_list(user):
    raw = fx.get_password(STORE, user, UNDO_KEY, raise_exception=False)
    return json.loads(raw) if raw else []


def _remember_unsubscribe(sender, how, now=None):
    user = _mailbox_owner()
    sender = (sender or "").lower()
    rows = [r for r in _undo_list(user) if r.get("sender") != sender]
    rows.append({"sender": sender, "how": how, "date": (now or datetime.datetime.now(datetime.timezone.utc)).date().isoformat()})
    fx.set_password(STORE, user, UNDO_KEY, json.dumps(rows[-UNDO_MAX:]))


@_friendly
def unsubscribe(uid, owner_words=None, folder="INBOX"):
    """Unsubscribes from the list one email came from, only when the owner's own words ask for it. A write: the
    Stick asks the owner first, one sender at a time. One-click https (RFC 8058) or a mailto unsubscribe email; a
    plain web link is returned for the person to open. Each unsubscribe goes on the undo list."""
    if not asks_to_unsubscribe(owner_words):
        raise EmailError("The owner did not ask to unsubscribe. Organising mail never unsubscribes.")
    cfg, password = _need()
    conn = _imap(cfg, password)
    try:
        conn.select(_imap_quote(folder or "INBOX"), readonly=True)
        typ, data = conn.uid("FETCH", str(uid).encode(),
                             "(BODY.PEEK[HEADER.FIELDS (FROM LIST-UNSUBSCRIBE LIST-UNSUBSCRIBE-POST)])")
        raw = next((p[1] for p in data if isinstance(p, tuple)), None)
    finally:
        conn.logout()
    if raw is None:
        raise EmailError("That message was not found.")
    h = email.message_from_bytes(raw)
    sender = email.utils.parseaddr(_decode(h.get("From")))[1]
    u = parse_unsubscribe(h.get("List-Unsubscribe"), h.get("List-Unsubscribe-Post"))
    if u["one_click"]:
        _https_post_one_click(u["https"])
        _remember_unsubscribe(sender, "one_click")
        return {"status": "unsubscribed", "sender": sender, "how": "one_click"}
    if u["mailto"] and EMAIL_RE.match(u["mailto"]):
        msg = build_message(cfg["email"], u["mailto"], "unsubscribe", "unsubscribe")
        c = _smtp(cfg, password)
        try:
            c.send_message(msg)
        finally:
            c.quit()
        _remember_unsubscribe(sender, "email")
        return {"status": "unsubscribed", "sender": sender, "how": "email"}
    if u["https"]:
        return {"status": "open_link", "sender": sender, "link": u["https"],
                "message": "This sender only offers a web page. Open the link to finish."}
    return {"status": "error", "message": "This sender gives no unsubscribe option."}


@_friendly
def unsubscribed():
    """The undo list: every sender unsubscribed through this mailbox, with how and when."""
    _need()
    return {"status": "ok", "unsubscribed": _undo_list(_mailbox_owner())}


@_friendly
def undo_unsubscribe(sender):
    """Takes a sender off the undo list. A list can't be re-joined from here: the person signs up again on the
    sender's site, and the Stick moves that sender's mail back from Archive with move."""
    _need()
    user = _mailbox_owner()
    rows = _undo_list(user)
    keep = [r for r in rows if r.get("sender") != (sender or "").strip().lower()]
    if len(keep) == len(rows):
        raise EmailError("That sender is not on the unsubscribe list.")
    fx.set_password(STORE, user, UNDO_KEY, json.dumps(keep))
    return {"status": "ok", "sender": sender, "resubscribe": "Sign up again on the sender's site to get their mail again."}


@_friendly
def move(uids, to_folder, folder="INBOX"):
    """Moves emails (a list of uids, at most 200) to another folder, e.g. Archive. A write: asks first.
    Nothing is ever deleted, so Trash is refused under any name: most mailboxes empty it by themselves."""
    cfg, password = _need()
    if isinstance(uids, str):
        uids = [x for x in re.split(r"[,\s]+", uids) if x]
    uids = [str(u) for u in (uids or []) if re.fullmatch(r"\d+", str(u))][:MAX_SCAN]
    if not uids or not to_folder:
        raise EmailError("Say which emails and which folder.")
    conn = _imap(cfg, password)
    try:
        every = _all_folders(conn)
        if _in_marked(every, to_folder, "\\trash", TRASH_NAMES):
            raise EmailError("%s is this mailbox's Trash. Most mailboxes delete what lies there after a while, and a Stick deletes no email, so "
                             "nothing was moved. Offer Archive instead; the person can delete these emails in their own mail app." % to_folder)
        spam = {"note": "This is the mailbox's Spam folder: most mailboxes delete what lies there after about 30 days."} \
            if _in_marked(every, to_folder, "\\junk") else {}
        conn.select(_imap_quote(folder or "INBOX"))
        ids = ",".join(uids).encode()
        try:
            typ, _ = conn.uid("MOVE", ids, _imap_quote(to_folder))
        except imaplib.IMAP4.error:  # imaplib raises on a BAD reply
            typ = "NO"
        if typ != "OK":  # a server without MOVE: copy only; the originals stay (nothing is ever deleted)
            typ, _ = conn.uid("COPY", ids, _imap_quote(to_folder))
            if typ != "OK":
                raise EmailError("That folder was not found.")
            return {"status": "copied", "count": len(uids), "to": to_folder,
                    "message": "This mailbox cannot move mail, so copies were made and the originals kept."}
        return {"status": "moved", "count": len(uids), "to": to_folder, **spam}
    finally:
        conn.logout()


_EMAIL_CMDS = [
    ("connect", connect, [("email_address", _R), ("password", _R), ("imap_host", None),
                          ("imap_port", None), ("smtp_host", None), ("smtp_port", None)], ("POST",)),
    ("status", status, [], None),
    ("disconnect", disconnect, [], ("POST",)),
    ("search", search, [("query", None), ("folder", "INBOX"), ("limit", 10), ("unread_only", 0)], None),
    ("read", read, [("uid", _R), ("folder", "INBOX"), ("with_quoted", 0), ("start", 0)], None),
    ("open_file", open_file, [("uid", _R), ("filename", _R), ("folder", "INBOX"), ("which_one", None)], None),
    ("incoming", incoming, [("message_ids", None), ("senders", None), ("subjects", None), ("cursor", None),
                            ("since", None)], None),
    ("folders", folders, [], None),
    ("senders", senders, [("folder", "INBOX"), ("limit", 100)], None),
    ("unsubscribe", unsubscribe, [("uid", _R), ("owner_words", _R), ("folder", "INBOX")], ("POST",)),
    ("unsubscribed", unsubscribed, [], None),
    ("undo_unsubscribe", undo_unsubscribe, [("sender", _R)], ("POST",)),
    ("move", move, [("uids", _R), ("to_folder", _R), ("folder", "INBOX")], ("POST",)),
    ("send", send, [("to", _R), ("subject", _R), ("body", _R), ("cc", None),
                    ("in_reply_to", None), ("attachments", None)], ("POST",)),
]

PREFIXES = ("api.connectors.email.",)

_CMDS = [(prefix + name, fn, params, methods) for prefix in PREFIXES for name, fn, params, methods in _EMAIL_CMDS]

# Imported last: importing sdk_cmds_v16 loads every SDK cmds.py, and agent's imports names from this module.
from pulsar import sdk_cmds_v16 as sc  # noqa: E402

for _path, _fn, _params, _methods in _CMDS:
    sc.fn(_path, _params, _fn, guest=False, methods=_methods or ("GET", "POST"))
