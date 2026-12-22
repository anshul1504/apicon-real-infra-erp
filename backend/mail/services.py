"""Email inside BridgeLink: IMAP for reading, SMTP for sending. Mail stays on the mail server (cPanel webmail, Gmail …);
nothing is copied into BridgeLink except the connection details and a send log."""
import base64
import email
import email.policy
import imaplib
import ipaddress
import logging
import re
import smtplib
import socket
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid, parsedate_to_datetime
from html import escape

import nh3
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from core.services import DomainError, Forbidden

from . import crypto
from .models import MailAccount, SentLog

log = logging.getLogger(__name__)

TIMEOUT = 20
PAGE = 30
MAX_MESSAGE = 40 * 1024 * 1024
MAX_SEND = 25 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s<>\"]+@[^@\s<>\"]+\.[^@\s<>\"]+$")

PRESETS = {
    "apicon": {"label": "Apicon webmail", "imap_host": "mail.apicon.in", "imap_port": 993, "smtp_host": "mail.apicon.in", "smtp_port": 465},
    "gmail": {"label": "Gmail", "imap_host": "imap.gmail.com", "imap_port": 993, "smtp_host": "smtp.gmail.com", "smtp_port": 465},
}
IMAP_PORTS = {993: "ssl", 143: "starttls"}
SMTP_PORTS = {465: "ssl", 587: "starttls"}
ROLE_ATTRS = {"\\sent": "sent", "\\drafts": "drafts", "\\trash": "trash", "\\junk": "junk", "\\archive": "archive", "\\all": "all", "\\flagged": "starred"}
ROLE_NAMES = {"sent": "sent", "sent items": "sent", "sent messages": "sent", "sent mail": "sent", "drafts": "drafts", "trash": "trash",
              "deleted items": "trash", "deleted messages": "trash", "bin": "trash", "junk": "junk", "spam": "junk", "archive": "archive"}
ROLE_ORDER = ["inbox", "starred", "sent", "drafts", "archive", "all", "junk", "trash"]


class MailError(DomainError):
    status = 503
    code = "MAIL_UNAVAILABLE"


# ---------------------------------------------------------------- access

def is_internal(u):
    return bool(u and u.is_active and not getattr(u, "party_id", None))


def require_staff(u):
    if not is_internal(u): raise Forbidden("Email is for Apicon staff.")


def account(user, pk):
    require_staff(user)
    a = MailAccount.objects.filter(pk=pk, user=user).first()
    if not a: raise DomainError("Mailbox not found.", code="NOT_FOUND", status=404)
    return a


# ---------------------------------------------------------------- server checks

def _mode(port, table, field):
    if port in table: return table[port]
    if settings.MAIL_ALLOW_PRIVATE_HOSTS: return "plain"  # local test servers only
    raise DomainError(f"Use port {' or '.join(map(str, table))}.", field_errors={field: ["Unsupported port"]})


def _check_host(host, field):
    host = (host or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9.-]{1,200}", host) or "." not in host and not settings.MAIL_ALLOW_PRIVATE_HOSTS:
        raise DomainError("Enter the mail server name, e.g. mail.apicon.in.", field_errors={field: ["Invalid server"]})
    if settings.MAIL_ALLOW_PRIVATE_HOSTS: return host
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except OSError:
        raise DomainError("This mail server could not be found.", field_errors={field: ["Server not found"]})
    for a in addrs:
        ip = ipaddress.ip_address(a)
        if not ip.is_global:  # never let a mailbox setting reach BridgeLink's own network (database, cache …)
            raise DomainError("This mail server is not allowed.", field_errors={field: ["Private address"]})
    return host


# ---------------------------------------------------------------- IMAP

def _imap(a):
    mode = _mode(a.imap_port, IMAP_PORTS, "imapPort")
    try:
        if mode == "ssl":
            c = imaplib.IMAP4_SSL(a.imap_host, a.imap_port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)
        else:
            c = imaplib.IMAP4(a.imap_host, a.imap_port, timeout=TIMEOUT)
            if mode == "starttls": c.starttls(ssl.create_default_context())
    except (OSError, imaplib.IMAP4.error) as e:
        raise MailError(f"Could not reach {a.imap_host}. Try again in a minute.") from e
    try:
        c.login(a.username, crypto.decrypt(a.password_enc))
    except imaplib.IMAP4.error as e:
        _shut(c)
        _mark(a, "error", "Sign-in failed")
        raise DomainError("The mail server rejected the email or password. For Gmail use an App Password.", code="MAIL_AUTH",
                          field_errors={"password": ["Sign-in failed"]}) from e
    return c


def _shut(c):
    try: c.logout()
    except Exception: pass


def _mark(a, status, err=""):
    if a.pk and (a.status != status or a.last_error != err):
        MailAccount.objects.filter(pk=a.pk).update(status=status, last_error=err[:300], last_checked_at=timezone.now())
        a.status, a.last_error = status, err


class session:
    """with session(account) as c: … — logs in, marks the mailbox healthy, always logs out."""
    def __init__(self, a): self.a = a
    def __enter__(self):
        self.c = _imap(self.a); _mark(self.a, "ok"); return self.c
    def __exit__(self, et, e, tb):
        _shut(self.c)
        if isinstance(e, (OSError, imaplib.IMAP4.error)) and not isinstance(e, DomainError):
            log.warning("imap %s: %s", self.a.imap_host, e)
            raise MailError("The mail server stopped responding. Try again.") from e


def _ok(typ, data, what="Mail server"):
    if typ != "OK":
        raise MailError(f"{what} refused: {(data[0] or b'').decode(errors='replace')[:120] if data else ''}".strip(), status=422, code="MAIL_REFUSED")
    return data


def utf7_decode(s: str) -> str:
    """IMAP folder names use modified UTF-7 (RFC 3501 §5.1.3)."""
    out, i = [], 0
    while i < len(s):
        if s[i] == "&":
            j = s.find("-", i)
            if j == -1: out.append(s[i:]); break
            chunk = s[i + 1:j]
            if not chunk: out.append("&")
            else:
                b = chunk.replace(",", "/"); b += "=" * (-len(b) % 4)
                try: out.append(base64.b64decode(b).decode("utf-16-be"))
                except Exception: out.append(s[i:j + 1])
            i = j + 1
        else:
            out.append(s[i]); i += 1
    return "".join(out)


def quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?P<delim>"(?:[^"\\]|\\.)*"|NIL) (?P<name>.+)$')


def _parse_list(data):
    out = []
    for item in data:
        if item is None: continue
        if isinstance(item, tuple): line = item[0].decode(errors="replace") + '"' + item[1].decode(errors="replace").replace('"', '\\"') + '"'
        else: line = item.decode(errors="replace")
        m = LIST_RE.match(line.strip())
        if not m: continue
        name = m["name"].strip()
        if name.startswith('"') and name.endswith('"'): name = re.sub(r"\\(.)", r"\1", name[1:-1])
        delim = m["delim"].strip('"') if m["delim"] != "NIL" else ""
        out.append((name, delim, {f.lower() for f in m["flags"].split()}))
    return out


def _role(name, delim, flags):
    if name.upper() == "INBOX": return "inbox"
    for f in flags:
        if f in ROLE_ATTRS: return ROLE_ATTRS[f]
    leaf = name.split(delim)[-1] if delim else name
    if delim and name.upper().startswith("INBOX" + delim) or "/" not in name and "." not in name or name.startswith("[Gmail]"):
        return ROLE_NAMES.get(leaf.lower(), "")
    return ""


def folders(a):
    with session(a) as c:
        raw = _parse_list(_ok(*c.list()))
        out = []
        for name, delim, flags in raw:
            if "\\noselect" in flags or "\\nonexistent" in flags: continue
            role = _role(name, delim, flags)
            label = utf7_decode(name.split(delim)[-1] if delim and name.upper() != "INBOX" else name)
            if role == "inbox": label = "Inbox"
            out.append({"path": name, "name": label, "role": role, "unread": None, "depth": name.count(delim) if delim else 0})
        for f in out[:30]:
            try:
                typ, d = c.status(quote(f["path"]), "(UNSEEN)")
                if typ == "OK":
                    m = re.search(rb"UNSEEN (\d+)", d[0] or b"")
                    f["unread"] = int(m[1]) if m else 0
            except imaplib.IMAP4.error:
                pass
    out.sort(key=lambda f: (ROLE_ORDER.index(f["role"]) if f["role"] in ROLE_ORDER else 99, f["path"].lower()))
    inbox = next((f for f in out if f["role"] == "inbox"), None)
    if inbox: cache.set(_unread_key(a), inbox["unread"] or 0, 120)
    return out


def _find(c, role):
    for name, delim, flags in _parse_list(_ok(*c.list())):
        if _role(name, delim, flags) == role and "\\noselect" not in flags: return name
    return None


def _select(c, folder, readonly=True):
    typ, d = c.select(quote(folder or "INBOX"), readonly=readonly)
    if typ != "OK": raise DomainError("This folder no longer exists.", code="NOT_FOUND", status=404)
    return int(d[0] or 0)


def _uids(raw):
    out = []
    for x in raw:
        if isinstance(x, (list, tuple)): x = x[0]
        if isinstance(x, str) and x.isdigit(): x = int(x)
        if isinstance(x, int) and x > 0: out.append(x)
    if not out: raise DomainError("Choose at least one message.", field_errors={"uids": ["Required"]})
    if len(out) > 500: raise DomainError("Choose up to 500 messages at a time.", field_errors={"uids": ["Too many"]})
    return ",".join(map(str, out))


def _search_args(q, unread):
    crit = ["UNSEEN"] if unread else []
    q = re.sub(r'[\x00-\x1f"\\]', " ", (q or "").strip())[:100].strip()
    if not q: return crit or ["ALL"], None
    if q.isascii():
        return crit + ["OR", "OR", "FROM", f'"{q}"', "SUBJECT", f'"{q}"', "TO", f'"{q}"'], None
    return ["CHARSET", "UTF-8"] + crit + ["SUBJECT"], q.encode()  # non-English text: subject search sent as a literal


def _head(s):
    try: return str(s or "").strip()
    except Exception: return ""


def _addr(v):
    try:
        return [{"name": n, "email": e} for n, e in getaddresses([_head(v)]) if e]
    except Exception:
        return []


def _fetch_meta(c, uids):
    typ, data = c.uid("FETCH", uids, "(UID FLAGS RFC822.SIZE INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE CONTENT-TYPE MESSAGE-ID)])")
    _ok(typ, data)
    recs, cur = [], None
    for item in data:
        if isinstance(item, tuple):
            cur = {"meta": item[0], "head": item[1]}; recs.append(cur)
        elif isinstance(item, bytes) and cur is not None:
            cur["meta"] += item
    parser = email.parser.BytesHeaderParser(policy=email.policy.default)
    out = []
    for r in recs:
        meta = r["meta"]
        m = re.search(rb"UID (\d+)", meta)
        if not m: continue
        flags = (re.search(rb"FLAGS \(([^)]*)\)", meta) or [b"", b""])[1].decode().split()
        size = re.search(rb"RFC822\.SIZE (\d+)", meta)
        try: h = parser.parsebytes(r["head"] or b"")
        except Exception: h = {}
        when = None
        try: when = parsedate_to_datetime(_head(h.get("Date"))) if h.get("Date") else None
        except Exception: when = None
        if when is None:
            t = imaplib.Internaldate2tuple(meta)
            when = timezone.datetime.fromtimestamp(time.mktime(t), tz=timezone.get_current_timezone()) if t else None
        out.append({"uid": int(m[1]), "subject": _head(h.get("Subject")) or "(no subject)", "from": _addr(h.get("From")),
                    "to": _addr(h.get("To")), "date": when, "seen": "\\Seen" in flags, "starred": "\\Flagged" in flags,
                    "answered": "\\Answered" in flags, "size": int(size[1]) if size else 0,
                    "hasAttachments": _head(h.get("Content-Type")).lower().startswith("multipart/mixed")})
    return out


def messages(a, folder="INBOX", page=1, q="", unread=False):
    page = max(1, min(int(page or 1), 200))
    with session(a) as c:
        exists = _select(c, folder)
        if exists == 0 and not q: return {"items": [], "total": 0, "page": page, "pages": 0}
        args, literal = _search_args(q, unread)
        if literal is not None: c.literal = literal
        typ, data = c.uid("SEARCH", *args)
        if typ != "OK" and literal is None and q:  # some servers refuse OR chains: fall back to subject only
            typ, data = c.uid("SEARCH", "SUBJECT", f'"{args[-1].strip(chr(34))}"')
        _ok(typ, data, "Search")
        uids = sorted((int(x) for x in (data[0] or b"").split()), reverse=True)
        chunk = uids[(page - 1) * PAGE: page * PAGE]
        items = _fetch_meta(c, ",".join(map(str, chunk))) if chunk else []
    items.sort(key=lambda m: m["uid"], reverse=True)
    return {"items": items, "total": len(uids), "page": page, "pages": (len(uids) + PAGE - 1) // PAGE}


def _raw(c, uid, mark_seen=False):
    typ, data = c.uid("FETCH", str(int(uid)), "(UID FLAGS RFC822.SIZE)")
    _ok(typ, data)
    if not data or data[0] is None: raise DomainError("This message is no longer in the folder.", code="NOT_FOUND", status=404)
    size = re.search(rb"RFC822\.SIZE (\d+)", data[0] if isinstance(data[0], bytes) else data[0][0])
    if size and int(size[1]) > MAX_MESSAGE: raise DomainError("This message is too large to open here. Open it in webmail.", status=413, code="MAIL_TOO_LARGE")
    typ, data = c.uid("FETCH", str(int(uid)), "(FLAGS BODY[])" if mark_seen else "(FLAGS BODY.PEEK[])")
    _ok(typ, data)
    part = next((x for x in data if isinstance(x, tuple)), None)
    if not part: raise DomainError("This message is no longer in the folder.", code="NOT_FOUND", status=404)
    flags = b"".join(x if isinstance(x, bytes) else x[0] for x in data if x)
    return part[1], flags


def _text(part):
    try: return part.get_content()
    except Exception:
        raw = part.get_payload(decode=True) or b""
        return raw.decode(part.get_content_charset() or "utf-8", errors="replace")


def _leaves(msg):
    return [p for p in msg.walk() if not p.is_multipart()]


SAFE_CSS = {"color", "background-color", "font", "font-family", "font-size", "font-weight", "font-style", "text-align", "text-decoration",
            "line-height", "margin", "margin-top", "margin-bottom", "margin-left", "margin-right", "padding", "padding-top", "padding-bottom",
            "padding-left", "padding-right", "border", "border-top", "border-bottom", "border-left", "border-right", "border-collapse",
            "border-color", "border-radius", "width", "max-width", "min-width", "height", "vertical-align", "display", "white-space", "word-break"}
TAGS = {"a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col", "colgroup", "dd", "del", "div", "dl", "dt", "em", "font",
        "h1", "h2", "h3", "h4", "h5", "h6", "hr", "i", "img", "ins", "li", "ol", "p", "pre", "s", "small", "span", "strike", "strong", "sub",
        "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul"}
ATTRS = {"*": {"style", "align", "valign", "width", "height", "dir", "title", "bgcolor", "color"}, "a": {"href"}, "img": {"src", "alt"},
         "td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}, "font": {"face", "size"}, "table": {"cellpadding", "cellspacing", "border"}}


def clean_html(html, cids, show_images):
    blocked = [0]

    def attr(tag, name, value):
        if tag == "img" and name == "src":
            v = value.strip()
            if v.lower().startswith("cid:"): return cids.get(v[4:].strip("<>"), None)
            if v.lower().startswith(("http://", "https://")):
                if show_images: return v
                blocked[0] += 1; return None  # remote pictures can tell the sender the mail was opened
            if v.lower().startswith("data:image/"): return v
            return None
        if name == "href" and value.strip().lower().startswith("data:"): return None
        return value

    out = nh3.clean(html, tags=TAGS, attributes=ATTRS, url_schemes={"http", "https", "mailto", "tel", "cid", "data"}, attribute_filter=attr,
                    filter_style_properties=SAFE_CSS, link_rel="noopener noreferrer", set_tag_attribute_values={"a": {"target": "_blank"}},
                    strip_comments=True)
    return out, blocked[0]


def _plain_to_html(text):
    text = escape(text or "")
    text = re.sub(r"(https?://[^\s<>&]+)", r'<a href="\1" target="_blank" rel="noopener noreferrer">\1</a>', text)
    return f'<div style="white-space:pre-wrap;word-break:break-word;font-family:inherit">{text}</div>'


def _attachments(msg, body_parts):
    out = []
    for i, p in enumerate(_leaves(msg)):
        if p in body_parts: continue
        fn = p.get_filename()
        disp = (p.get_content_disposition() or "")
        if not fn and disp != "attachment" and not p["Content-ID"]: continue
        if not fn and p["Content-ID"] and disp != "attachment": continue  # inline picture, shown inside the mail
        data = p.get_payload(decode=True) or b""
        out.append({"part": i, "name": fn or f"attachment-{i}", "type": p.get_content_type(), "size": len(data)})
    return out


def open_message(a, folder, uid, show_images=False):
    with session(a) as c:
        _select(c, folder, readonly=False)
        raw, flags = _raw(c, uid, mark_seen=True)
    cache.delete(_unread_key(a))
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    html_part = msg.get_body(preferencelist=("html",))
    text_part = msg.get_body(preferencelist=("plain",))
    cids, total = {}, 0
    for p in _leaves(msg):
        cid = (p["Content-ID"] or "").strip().strip("<>")
        if cid and p.get_content_maintype() == "image":
            data = p.get_payload(decode=True) or b""
            if total + len(data) <= 8 * 1024 * 1024:
                total += len(data); cids[cid] = f"data:{p.get_content_type()};base64,{base64.b64encode(data).decode()}"
    blocked = 0
    if html_part is not None:
        body, blocked = clean_html(_text(html_part), cids, show_images)
    else:
        body = _plain_to_html(_text(text_part) if text_part is not None else "")
    text = _text(text_part) if text_part is not None else re.sub(r"<[^>]+>", " ", body)
    return {"uid": int(uid), "folder": folder, "subject": _head(msg["Subject"]) or "(no subject)", "from": _addr(msg["From"]),
            "to": _addr(msg["To"]), "cc": _addr(msg["Cc"]), "replyTo": _addr(msg["Reply-To"]), "date": _date(msg["Date"]),
            "messageId": _head(msg["Message-ID"]), "references": _head(msg["References"]), "html": body, "text": text[:20000],
            "blockedImages": blocked, "starred": b"\\Flagged" in flags, "attachments": _attachments(msg, {html_part, text_part})}


def _date(v):
    try: return parsedate_to_datetime(_head(v)) if v else None
    except Exception: return None


def attachment(a, folder, uid, part):
    with session(a) as c:
        _select(c, folder)
        raw, _ = _raw(c, uid)
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    leaves = _leaves(msg)
    if not 0 <= int(part) < len(leaves): raise DomainError("Attachment not found.", code="NOT_FOUND", status=404)
    p = leaves[int(part)]
    name = p.get_filename() or f"attachment-{part}"
    return re.sub(r'[\r\n"\\/]', "_", name)[:150], p.get_content_type(), p.get_payload(decode=True) or b""


def act(a, folder, uids, action, target=None):
    ids = _uids(uids)
    with session(a) as c:
        _select(c, folder, readonly=False)
        if action in ("read", "unread", "star", "unstar"):
            flag = "\\Seen" if action in ("read", "unread") else "\\Flagged"
            _ok(*c.uid("STORE", ids, "+FLAGS" if action in ("read", "star") else "-FLAGS", f"({flag})"))
        elif action in ("delete", "move", "archive", "junk"):
            if action == "move":
                if not target: raise DomainError("Choose a folder.", field_errors={"target": ["Required"]})
                dest = target
            else:
                role = {"delete": "trash", "archive": "archive", "junk": "junk"}[action]
                dest = _find(c, role)
                if action == "archive" and not dest: dest = _find(c, "all")
                if not dest and action != "delete": raise DomainError(f"This mailbox has no {role} folder.", code="MAIL_NO_FOLDER")
            if action == "delete" and (not dest or dest == folder):
                _ok(*c.uid("STORE", ids, "+FLAGS", "(\\Deleted)")); c.expunge()  # already in Trash: delete for good
            else:
                caps = {x.upper() for x in c.capabilities}
                if "MOVE" in caps: _ok(*c.uid("MOVE", ids, quote(dest)))
                else:
                    _ok(*c.uid("COPY", ids, quote(dest))); _ok(*c.uid("STORE", ids, "+FLAGS", "(\\Deleted)")); c.expunge()
        else:
            raise DomainError("Unknown action.", field_errors={"action": ["read, unread, star, unstar, delete, archive, junk or move"]})
    cache.delete(_unread_key(a))
    return {"ok": True}


# ---------------------------------------------------------------- unread badge

def _unread_key(a): return f"mail:unread:{a.pk}"


def unread(user):
    total, out = 0, []
    for a in MailAccount.objects.filter(user=user):
        n = cache.get(_unread_key(a))
        if n is None:
            try:
                with session(a) as c:
                    typ, d = c.status("INBOX", "(UNSEEN)")
                    m = re.search(rb"UNSEEN (\d+)", d[0] or b"") if typ == "OK" else None
                    n = int(m[1]) if m else 0
            except DomainError:
                n = 0
            cache.set(_unread_key(a), n, 120)
        total += n; out.append({"id": str(a.pk), "unread": n})
    return {"total": total, "accounts": out}


# ---------------------------------------------------------------- send

def _recipients(v, field):
    if isinstance(v, (list, tuple)): v = ", ".join(map(str, v))
    out = []
    for n, e in getaddresses([str(v or "")]):
        if not e: continue
        if not EMAIL_RE.match(e): raise DomainError(f"Check the address {e}.", field_errors={field: [f"Invalid: {e}"]})
        out.append((n, e))
    if len(out) > 100: raise DomainError("Up to 100 addresses per field.", field_errors={field: ["Too many"]})
    return out


def _smtp(a):
    mode = _mode(a.smtp_port, SMTP_PORTS, "smtpPort")
    try:
        if mode == "ssl": s = smtplib.SMTP_SSL(a.smtp_host, a.smtp_port, timeout=TIMEOUT, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(a.smtp_host, a.smtp_port, timeout=TIMEOUT)
            if mode == "starttls": s.starttls(context=ssl.create_default_context())
    except OSError as e:
        raise MailError(f"Could not reach {a.smtp_host}. Try again in a minute.") from e
    try:
        s.login(a.username, crypto.decrypt(a.password_enc))
    except smtplib.SMTPException as e:
        try: s.quit()
        except Exception: pass
        raise DomainError("The mail server refused to send with this email and password.", code="MAIL_AUTH", field_errors={"password": ["Sign-in failed"]}) from e
    return s


def send(user, a, data, files=()):
    to, cc, bcc = _recipients(data.get("to"), "to"), _recipients(data.get("cc"), "cc"), _recipients(data.get("bcc"), "bcc")
    if not (to or cc or bcc): raise DomainError("Add at least one recipient.", field_errors={"to": ["Required"]})
    subject = re.sub(r"[\r\n]+", " ", str(data.get("subject") or "")).strip()[:300]
    body = str(data.get("body") or "")[:200000]
    if not subject and not body.strip(): raise DomainError("Write a subject or a message.", field_errors={"body": ["Empty"]})
    m = EmailMessage(policy=email.policy.SMTP)
    m["From"] = formataddr((a.display_name or "", a.email))
    if to: m["To"] = ", ".join(formataddr(x) for x in to)
    if cc: m["Cc"] = ", ".join(formataddr(x) for x in cc)
    m["Subject"] = subject
    m["Date"] = email.utils.formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=a.email.split("@")[-1])
    irt = re.sub(r"[\r\n]", "", str(data.get("inReplyTo") or ""))[:900]
    if irt:
        m["In-Reply-To"] = irt
        m["References"] = (re.sub(r"[\r\n]", " ", str(data.get("references") or ""))[:1800] + " " + irt).strip()
    text = body + (f"\n\n-- \n{a.signature}" if a.signature else "")
    m.set_content(text)
    m.add_alternative(f"<!doctype html><html><body>{_plain_to_html(text)}</body></html>", subtype="html")
    total, n = 0, 0
    for f in files:
        total += f.size
        if total > MAX_SEND: raise DomainError("Attachments can be up to 25 MB in total.", field_errors={"files": ["Too large"]})
        ctype = (getattr(f, "content_type", "") or "application/octet-stream").split(";")[0]
        maintype, _, subtype = ctype.partition("/")
        m.add_attachment(f.read(), maintype=maintype or "application", subtype=subtype or "octet-stream",
                         filename=re.sub(r'[\r\n"\\/]', "_", f.name)[:150]); n += 1
    fwd = data.get("forwardUid")
    if fwd and data.get("forwardFolder"):  # forward: carry the original attachments
        with session(a) as c:
            _select(c, data["forwardFolder"])
            raw, _ = _raw(c, fwd)
        orig = email.message_from_bytes(raw, policy=email.policy.default)
        for att in _attachments(orig, {orig.get_body(preferencelist=("html",)), orig.get_body(preferencelist=("plain",))}):
            p = _leaves(orig)[att["part"]]; payload = p.get_payload(decode=True) or b""
            total += len(payload)
            if total > MAX_SEND: raise DomainError("Attachments can be up to 25 MB in total.", field_errors={"files": ["Too large"]})
            mt, _, st = att["type"].partition("/")
            m.add_attachment(payload, maintype=mt, subtype=st, filename=att["name"]); n += 1
    rcpts = [e for _, e in to + cc + bcc]
    s = _smtp(a)
    try:
        s.send_message(m, from_addr=a.email, to_addrs=rcpts)
    except smtplib.SMTPRecipientsRefused as e:
        raise DomainError("The mail server refused these recipients: " + ", ".join(e.recipients)[:200], code="MAIL_REFUSED") from e
    except (smtplib.SMTPException, OSError) as e:
        raise MailError("The mail could not be sent. Try again.") from e
    finally:
        try: s.quit()
        except Exception: pass
    if a.provider != MailAccount.Provider.GMAIL:  # Gmail files sent mail by itself; other servers need a copy in Sent
        try:
            with session(a) as c:
                sent = _find(c, "sent")
                if sent: c.append(quote(sent), "(\\Seen)", imaplib.Time2Internaldate(time.time()), m.as_bytes())
        except Exception as e:
            log.warning("mail: could not file a copy in Sent: %s", e)
    if irt and data.get("replyUid") and data.get("replyFolder"):
        try:
            with session(a) as c:
                _select(c, data["replyFolder"], readonly=False); c.uid("STORE", str(int(data["replyUid"])), "+FLAGS", "(\\Answered)")
        except Exception:
            pass
    SentLog.objects.create(account=a, user=user, from_email=a.email, recipients=len(rcpts), attachments=n, message_id=m["Message-ID"])
    return {"ok": True, "messageId": m["Message-ID"]}


# ---------------------------------------------------------------- accounts

def save_account(user, data, a=None):
    require_staff(user)
    provider = data.get("provider") or (a.provider if a else "other")
    if provider not in MailAccount.Provider.values: raise DomainError("Choose Apicon webmail, Gmail or Other.", field_errors={"provider": ["Invalid"]})
    addr = (data.get("email") or (a.email if a else "")).strip().lower()
    if not EMAIL_RE.match(addr): raise DomainError("Enter the email address.", field_errors={"email": ["Invalid email"]})
    preset = PRESETS.get(provider, {})
    new = a or MailAccount(org_id=user.org_id, user=user)
    new.provider, new.email = provider, addr
    new.display_name = (data.get("displayName") if "displayName" in data else (new.display_name or user.get_full_name()))[:120]
    new.username = (data.get("username") or "").strip() or (new.username if a and a.email == addr else addr)
    for k, f in (("imap_host", "imapHost"), ("smtp_host", "smtpHost")):
        setattr(new, k, preset.get(k) or _check_host(data.get(f) or getattr(new, k, ""), f))
    for k, f in (("imap_port", "imapPort"), ("smtp_port", "smtpPort")):
        try: setattr(new, k, int(preset.get(k) or data.get(f) or getattr(new, k) or 0))
        except (TypeError, ValueError): raise DomainError("Enter a port number.", field_errors={f: ["Invalid"]})
    _mode(new.imap_port, IMAP_PORTS, "imapPort"); _mode(new.smtp_port, SMTP_PORTS, "smtpPort")
    if preset and not settings.MAIL_ALLOW_PRIVATE_HOSTS:
        _check_host(new.imap_host, "imapHost")
    if "signature" in data: new.signature = str(data.get("signature") or "")[:2000]
    pw = data.get("password") or ""
    if pw: new.password_enc = crypto.encrypt(pw)
    elif not a: raise DomainError("Enter the mailbox password.", field_errors={"password": ["Required"]})
    if pw or not a or data.get("imapHost") or data.get("email"):
        c = _imap(new); _shut(c)  # prove the details work before saving
        new.status, new.last_error, new.last_checked_at = "ok", "", timezone.now()
    if MailAccount.objects.filter(user=user, email=addr).exclude(pk=new.pk if a else None).exists():
        raise DomainError("This mailbox is already connected.", field_errors={"email": ["Already connected"]})
    if not MailAccount.objects.filter(user=user).exclude(pk=new.pk).exists(): new.is_default = True
    if data.get("isDefault"):
        MailAccount.objects.filter(user=user).exclude(pk=new.pk).update(is_default=False); new.is_default = True
    if a: new.version += 1
    new.save()
    cache.delete(_unread_key(new))
    return new
