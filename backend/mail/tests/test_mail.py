"""Email inside BridgeLink: connect a mailbox (password encrypted, checked before saving), folders, list, open (cleaned HTML, blocked
remote pictures), actions, attachments, send / reply / forward, unread badge, and that nobody sees someone else's mailbox."""
import email
import email.policy
import imaplib
import re
from email.message import EmailMessage

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile

from mail import crypto
from mail import services as svc
from mail.models import MailAccount, SentLog

pytestmark = pytest.mark.django_db
PASSWORD = "box-secret-1"


def _mail(uid, subject, frm="Ravi Kumar <ravi@nhai.example>", html=None, text="Hello", attach=False, flags=()):
    m = EmailMessage(policy=email.policy.SMTP)
    m["From"], m["To"], m["Subject"] = frm, "pm@apicon.in", subject
    m["Date"] = "Mon, 21 Dec 2026 10:00:00 +0530"
    m["Message-ID"] = f"<m{uid}@nhai.example>"
    m.set_content(text)
    if html: m.add_alternative(html, subtype="html")
    if attach: m.add_attachment(b"%PDF-1.4 drawing", maintype="application", subtype="pdf", filename="GAD-P3.pdf")
    return {"uid": uid, "raw": m.as_bytes(), "flags": set(flags)}


class FakeIMAP:
    """Just enough of an IMAP server for the service: folders with roles, UID SEARCH / FETCH / STORE / MOVE, APPEND."""
    boxes = {}
    password = PASSWORD
    logins = []

    def __init__(self, host, port, **kw):
        self.capabilities = ("IMAP4REV1", "MOVE")
        self.cur = None

    def login(self, user, pw):
        FakeIMAP.logins.append(user)
        if pw != FakeIMAP.password: raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b"ok"]

    def logout(self): return "BYE", [b""]

    def list(self):
        roles = {"INBOX": "", "Sent": "\\Sent", "Trash": "\\Trash", "Archive": "\\Archive", "Junk": "\\Junk"}
        return "OK", [f'(\\HasNoChildren {roles.get(n, "")}) "." "{n}"'.replace("  ", " ").encode() for n in FakeIMAP.boxes]

    def status(self, name, what):
        name = name.strip('"')
        n = sum(1 for m in FakeIMAP.boxes.get(name, []) if "\\Seen" not in m["flags"])
        return "OK", [f'"{name}" (UNSEEN {n})'.encode()]

    def select(self, name, readonly=False):
        name = name.strip('"')
        if name not in FakeIMAP.boxes: return "NO", [b"no such folder"]
        self.cur = name
        return "OK", [str(len(FakeIMAP.boxes[name])).encode()]

    def _msgs(self, ids):
        want = {int(x) for x in ids.split(",")}
        return [m for m in FakeIMAP.boxes[self.cur] if m["uid"] in want]

    def uid(self, cmd, *args):
        box = FakeIMAP.boxes[self.cur]
        if cmd == "SEARCH":
            text = " ".join(a for a in args if isinstance(a, str))
            q = re.findall(r'"([^"]*)"', text)
            hits = []
            for m in box:
                if "UNSEEN" in args and "\\Seen" in m["flags"]: continue
                if q and q[0].lower() not in m["raw"].decode(errors="replace").lower(): continue
                hits.append(m)
            return "OK", [" ".join(str(m["uid"]) for m in hits).encode()]
        if cmd == "FETCH":
            ids, what = args
            out = []
            for m in self._msgs(ids):
                fl = " ".join(sorted(m["flags"]))
                if "HEADER.FIELDS" in what:
                    head = m["raw"].split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                    out += [(f'{m["uid"]} (UID {m["uid"]} FLAGS ({fl}) RFC822.SIZE {len(m["raw"])} BODY[HEADER] {{{len(head)}}}'.encode(), head), b")"]
                elif "BODY" in what:
                    if "PEEK" not in what: m["flags"].add("\\Seen")
                    out += [(f'{m["uid"]} (FLAGS ({fl}) BODY[] {{{len(m["raw"])}}}'.encode(), m["raw"]), b")"]
                else:
                    out.append(f'{m["uid"]} (UID {m["uid"]} FLAGS ({fl}) RFC822.SIZE {len(m["raw"])})'.encode())
            return "OK", out or [None]
        if cmd == "STORE":
            ids, op, flag = args
            for m in self._msgs(ids):
                (m["flags"].add if op.startswith("+") else m["flags"].discard)(flag.strip("()"))
            return "OK", [b""]
        if cmd == "MOVE":
            ids, dest = args
            moving = self._msgs(ids)
            FakeIMAP.boxes[self.cur] = [m for m in box if m not in moving]
            FakeIMAP.boxes[dest.strip('"')] += moving
            return "OK", [b""]
        raise AssertionError(cmd)

    def expunge(self):
        FakeIMAP.boxes[self.cur] = [m for m in FakeIMAP.boxes[self.cur] if "\\Deleted" not in m["flags"]]
        return "OK", [b""]

    def append(self, name, flags, when, raw):
        box = FakeIMAP.boxes[name.strip('"')]
        box.append({"uid": max([m["uid"] for m in box] or [0]) + 1, "raw": raw, "flags": {"\\Seen"}})
        return "OK", [b""]


class FakeSMTP:
    sent = []

    def __init__(self, host, port, **kw): pass
    def login(self, user, pw): return (235, b"ok")
    def send_message(self, m, from_addr, to_addrs): FakeSMTP.sent.append((m, from_addr, list(to_addrs)))
    def quit(self): pass


@pytest.fixture(autouse=True)
def fake_servers(monkeypatch, settings):
    settings.MAIL_ALLOW_PRIVATE_HOSTS = False
    monkeypatch.setattr(svc.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(svc.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(svc, "socket", type("S", (), {"getaddrinfo": staticmethod(
        lambda host, *a: [(0, 0, 0, "", ("10.0.0.5" if host.startswith("internal") else "93.184.216.34", 0))])}))
    FakeIMAP.boxes = {
        "INBOX": [_mail(1, "RFI-14 pier cap reinforcement"),
                  _mail(2, "Revised GAD for P3", html='<p onclick="x()">See <b>drawing</b><script>alert(1)</script><img src="https://track.example/p.gif"></p>', attach=True),
                  _mail(3, "Bill 7 certified", flags={"\\Seen"})],
        "Sent": [], "Trash": [], "Archive": [], "Junk": [],
    }
    FakeIMAP.logins, FakeSMTP.sent = [], []
    cache.clear()
    yield
    cache.clear()


def connect(c, **kw):
    body = {"provider": "apicon", "email": "rahul@apicon.in", "password": PASSWORD, **kw}
    return c.post("/api/v1/mail/accounts", body, format="json")


def test_connect_mailbox_password_encrypted_and_checked(client_for):
    pm = client_for("pm.sky")
    bad = connect(pm, password="wrong")
    assert bad.status_code == 422 and "password" in bad.data["fieldErrors"]
    assert not MailAccount.objects.exists()
    r = connect(pm)
    assert r.status_code == 201, r.data
    assert r.data["imapHost"] == "mail.apicon.in" and r.data["isDefault"] and "password" not in r.data
    a = MailAccount.objects.get()
    assert PASSWORD not in a.password_enc and crypto.decrypt(a.password_enc) == PASSWORD
    assert connect(pm).status_code == 422  # same address twice
    lst = pm.get("/api/v1/mail/accounts").data
    assert len(lst["items"]) == 1 and {p["provider"] for p in lst["presets"]} == {"apicon", "gmail"}
    # a custom server inside BridgeLink's own network is refused
    other = connect(pm, provider="other", email="x@apicon.in", imapHost="internal.db", smtpHost="smtp.example.com", imapPort=993, smtpPort=465)
    assert other.status_code == 422 and "imapHost" in other.data["fieldErrors"]
    odd = connect(pm, provider="other", email="y@apicon.in", imapHost="imap.example.com", smtpHost="smtp.example.com", imapPort=6379, smtpPort=465)
    assert odd.status_code == 422 and "imapPort" in odd.data["fieldErrors"]


def test_folders_list_open_and_actions(client_for):
    pm = client_for("pm.sky")
    aid = connect(pm).data["id"]
    f = pm.get(f"/api/v1/mail/accounts/{aid}/folders").data["items"]
    assert [x["role"] for x in f][:2] == ["inbox", "sent"] and f[0]["unread"] == 2
    assert pm.get("/api/v1/mail/unread").data["total"] == 2
    page = pm.get(f"/api/v1/mail/accounts/{aid}/messages", {"folder": "INBOX"}).data
    assert page["total"] == 3 and [m["uid"] for m in page["items"]] == [3, 2, 1]
    assert page["items"][1]["hasAttachments"] and page["items"][0]["seen"] and not page["items"][1]["seen"]
    assert pm.get(f"/api/v1/mail/accounts/{aid}/messages", {"folder": "INBOX", "q": "GAD"}).data["total"] == 1
    assert pm.get(f"/api/v1/mail/accounts/{aid}/messages", {"folder": "INBOX", "unread": "1"}).data["total"] == 2

    m = pm.get(f"/api/v1/mail/accounts/{aid}/message", {"folder": "INBOX", "uid": 2}).data
    assert m["subject"] == "Revised GAD for P3" and m["from"][0]["email"] == "ravi@nhai.example"
    assert "<b>drawing</b>" in m["html"] and "script" not in m["html"] and "onclick" not in m["html"]
    assert "track.example" not in m["html"] and m["blockedImages"] == 1
    assert m["attachments"][0]["name"] == "GAD-P3.pdf"
    shown = pm.get(f"/api/v1/mail/accounts/{aid}/message", {"folder": "INBOX", "uid": 2, "images": "1"}).data
    assert "track.example" in shown["html"]
    assert pm.get("/api/v1/mail/unread").data["total"] == 1  # opening marked it read

    att = pm.get(f"/api/v1/mail/accounts/{aid}/attachment", {"folder": "INBOX", "uid": 2, "part": m["attachments"][0]["part"]})
    assert att.status_code == 200 and att.content.startswith(b"%PDF") and "GAD-P3.pdf" in att["Content-Disposition"]
    assert att["Content-Type"] == "application/octet-stream"

    act = lambda **kw: pm.post(f"/api/v1/mail/accounts/{aid}/actions", {"folder": "INBOX", **kw}, format="json")
    assert act(uids=[1], action="star").status_code == 200
    assert "\\Flagged" in next(x for x in FakeIMAP.boxes["INBOX"] if x["uid"] == 1)["flags"]
    assert act(uids=[3], action="archive").status_code == 200 and len(FakeIMAP.boxes["Archive"]) == 1
    assert act(uids=[1], action="delete").status_code == 200 and len(FakeIMAP.boxes["Trash"]) == 1
    assert [x["uid"] for x in FakeIMAP.boxes["INBOX"]] == [2]
    assert act(uids=[], action="read").status_code == 422
    assert act(uids=[2], action="explode").status_code == 422


def test_send_reply_forward_and_log(client_for):
    pm = client_for("pm.sky")
    aid = connect(pm, displayName="Rahul Sharma", signature="Rahul Sharma\nProject Manager, Apicon").data["id"]
    url = f"/api/v1/mail/accounts/{aid}/send"
    assert pm.post(url, {"subject": "x"}, format="multipart").status_code == 422  # no recipient
    assert pm.post(url, {"to": "not-an-email", "subject": "x"}, format="multipart").status_code == 422
    pdf = SimpleUploadedFile("MB-7.pdf", b"%PDF-1.4 mb", content_type="application/pdf")
    r = pm.post(url, {"to": "ravi@nhai.example", "cc": "qa@apicon.in", "bcc": "md@apicon.in", "subject": "MB 7 for checking",
                      "body": "Please find the MB attached.", "files": [pdf]}, format="multipart")
    assert r.status_code == 201, r.data
    m, frm, rcpts = FakeSMTP.sent[-1]
    assert frm == "rahul@apicon.in" and set(rcpts) == {"ravi@nhai.example", "qa@apicon.in", "md@apicon.in"}
    assert "Bcc" not in m and "Rahul Sharma" in m["From"] and "Project Manager" in m.get_body(("plain",)).get_content()
    assert [p.get_filename() for p in m.iter_attachments()] == ["MB-7.pdf"]
    assert len(FakeIMAP.boxes["Sent"]) == 1  # copy filed in Sent
    log = SentLog.objects.get()
    assert log.recipients == 3 and log.attachments == 1 and not hasattr(log, "body")

    r = pm.post(url, {"to": "ravi@nhai.example", "subject": "Re: Revised GAD for P3", "body": "Noted.", "inReplyTo": "<m2@nhai.example>",
                      "references": "", "replyUid": "2", "replyFolder": "INBOX"}, format="multipart")
    assert r.status_code == 201
    m = FakeSMTP.sent[-1][0]
    assert m["In-Reply-To"] == "<m2@nhai.example>" and "<m2@nhai.example>" in m["References"]
    assert "\\Answered" in next(x for x in FakeIMAP.boxes["INBOX"] if x["uid"] == 2)["flags"]

    r = pm.post(url, {"to": "site@apicon.in", "subject": "Fwd: Revised GAD for P3", "body": "FYI", "forwardUid": "2", "forwardFolder": "INBOX"},
                format="multipart")
    assert r.status_code == 201
    assert [p.get_filename() for p in FakeSMTP.sent[-1][0].iter_attachments()] == ["GAD-P3.pdf"]


def test_mailbox_is_private_and_staff_only(client_for):
    pm, eng, vendor = client_for("pm.sky"), client_for("eng.sky"), client_for("vendor.ganesh")
    aid = connect(pm).data["id"]
    assert eng.get(f"/api/v1/mail/accounts/{aid}/messages").status_code == 404
    assert eng.delete(f"/api/v1/mail/accounts/{aid}").status_code == 404
    assert eng.get("/api/v1/mail/accounts").data["items"] == []
    assert vendor.get("/api/v1/mail/accounts").status_code == 403
    assert vendor.get("/api/v1/mail/unread").data["total"] == 0
    # change the password: checked again; wrong one is refused and the saved one kept
    assert pm.patch(f"/api/v1/mail/accounts/{aid}", {"password": "nope"}, format="json").status_code == 422
    assert crypto.decrypt(MailAccount.objects.get().password_enc) == PASSWORD
    r = pm.patch(f"/api/v1/mail/accounts/{aid}", {"signature": "Regards"}, format="json")
    assert r.status_code == 200 and r.data["signature"] == "Regards"
    assert pm.delete(f"/api/v1/mail/accounts/{aid}").status_code == 204 and not MailAccount.objects.exists()


def test_unreachable_server_is_a_clear_error(client_for, monkeypatch):
    pm = client_for("pm.sky")
    aid = connect(pm).data["id"]

    def down(*a, **kw): raise OSError("timed out")
    monkeypatch.setattr(svc.imaplib, "IMAP4_SSL", down)
    r = pm.get(f"/api/v1/mail/accounts/{aid}/folders")
    assert r.status_code == 503 and "mail.apicon.in" in r.data["message"]
    assert pm.get("/api/v1/mail/unread").data["total"] == 0


def test_folder_names_decode():
    assert svc.utf7_decode("&BB4EQgQ,BEAEMAQyBDsENQQ9BD0ESwQ1-") == "Отправленные"
    assert svc.utf7_decode("A&-B") == "A&B"
