"""Email inside BridgeLink (staff only). Each person connects their own mailbox; mail stays on the mail server.

GET  /mail/accounts                          my mailboxes + presets (Apicon webmail, Gmail)
POST /mail/accounts                          {provider, email, password, username?, imapHost?, imapPort?, smtpHost?, smtpPort?, displayName?, signature?}
PATCH/DELETE /mail/accounts/{id}             change details / password, make default, disconnect
GET  /mail/accounts/{id}/folders             folders with unread counts
GET  /mail/accounts/{id}/messages            ?folder=&page=&q=&unread=1  30 a page, newest first
GET  /mail/accounts/{id}/message             ?folder=&uid=&images=1  one mail (cleaned HTML, attachments)
POST /mail/accounts/{id}/actions             {folder, uids[], action: read|unread|star|unstar|delete|archive|junk|move, target?}
GET  /mail/accounts/{id}/attachment          ?folder=&uid=&part=
POST /mail/accounts/{id}/send                multipart: to, cc, bcc, subject, body, inReplyTo?, references?, replyUid?, replyFolder?,
                                             forwardUid?, forwardFolder?, files[]
GET  /mail/unread                            badge total across my mailboxes
"""
from django.http import HttpResponse
from rest_framework.decorators import api_view, parser_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from core.services import DomainError

from . import services as svc
from .models import MailAccount


class SendThrottle(UserRateThrottle):
    scope = "mailsend"


def account_out(a):
    return {"id": str(a.pk), "provider": a.provider, "email": a.email, "displayName": a.display_name, "username": a.username,
            "imapHost": a.imap_host, "imapPort": a.imap_port, "smtpHost": a.smtp_host, "smtpPort": a.smtp_port,
            "signature": a.signature, "isDefault": a.is_default, "status": a.status, "lastError": a.last_error, "version": a.version}


def _uid(v):
    try:
        n = int(v)
        if n > 0: return n
    except (TypeError, ValueError):
        pass
    raise DomainError("Message not found.", code="NOT_FOUND", status=404)


def _folder(v):
    v = str(v or "INBOX")
    if len(v) > 300 or any(ch in v for ch in "\r\n\x00"): raise DomainError("Folder not found.", code="NOT_FOUND", status=404)
    return v


@api_view(["GET", "POST"])
def accounts(request):
    u = request.user; svc.require_staff(u)
    if request.method == "POST":
        a = svc.save_account(u, request.data)
        return Response(account_out(a), status=201)
    rows = MailAccount.objects.filter(user=u).order_by("-is_default", "created_at")
    presets = [{"provider": k, **v} for k, v in svc.PRESETS.items()]
    return Response({"items": [account_out(a) for a in rows], "presets": presets})


@api_view(["PATCH", "DELETE"])
def account(request, pk):
    a = svc.account(request.user, pk)
    if request.method == "DELETE":
        was_default = a.is_default
        a.delete()
        if was_default:
            nxt = MailAccount.objects.filter(user=request.user).order_by("created_at").first()
            if nxt: MailAccount.objects.filter(pk=nxt.pk).update(is_default=True)
        return Response(status=204)
    return Response(account_out(svc.save_account(request.user, request.data, a)))


@api_view(["GET"])
def folders(request, pk):
    return Response({"items": svc.folders(svc.account(request.user, pk))})


@api_view(["GET"])
def messages(request, pk):
    a = svc.account(request.user, pk); q = request.query_params
    return Response(svc.messages(a, _folder(q.get("folder")), q.get("page") or 1, q.get("q") or "", q.get("unread") == "1"))


@api_view(["GET"])
def message(request, pk):
    a = svc.account(request.user, pk); q = request.query_params
    return Response(svc.open_message(a, _folder(q.get("folder")), _uid(q.get("uid")), q.get("images") == "1"))


@api_view(["POST"])
def actions(request, pk):
    a = svc.account(request.user, pk); d = request.data
    target = _folder(d.get("target")) if d.get("target") else None
    return Response(svc.act(a, _folder(d.get("folder")), d.get("uids") or [], str(d.get("action") or ""), target))


@api_view(["GET"])
def attachment(request, pk):
    a = svc.account(request.user, pk); q = request.query_params
    try: part = int(q.get("part"))
    except (TypeError, ValueError): raise DomainError("Attachment not found.", code="NOT_FOUND", status=404)
    name, ctype, data = svc.attachment(a, _folder(q.get("folder")), _uid(q.get("uid")), part)
    r = HttpResponse(data, content_type="application/octet-stream")  # always a download: never run sender content on our site
    r["Content-Disposition"] = f'attachment; filename="{name}"'
    r["X-Content-Type-Options"] = "nosniff"
    r["Content-Security-Policy"] = "default-src 'none'; sandbox"
    r["Cache-Control"] = "private, no-store"
    return r


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser, JSONParser])
@throttle_classes([SendThrottle])
def send(request, pk):
    a = svc.account(request.user, pk); d = request.data
    data = {k: d.get(k) for k in ("subject", "body", "inReplyTo", "references", "replyUid", "replyFolder", "forwardUid", "forwardFolder")}
    for k in ("to", "cc", "bcc"):
        v = d.getlist(k) if hasattr(d, "getlist") else d.get(k)
        data[k] = v if isinstance(v, (list, tuple)) else (v or "")
    if data.get("forwardFolder"): data["forwardFolder"] = _folder(data["forwardFolder"])
    if data.get("replyFolder"): data["replyFolder"] = _folder(data["replyFolder"])
    files = request.FILES.getlist("files") if hasattr(request, "FILES") else []
    if len(files) > 20: raise DomainError("Up to 20 attachments.", field_errors={"files": ["Too many"]})
    return Response(svc.send(request.user, a, data, files), status=201)


@api_view(["GET"])
def unread(request):
    u = request.user
    if not svc.is_internal(u): return Response({"total": 0, "accounts": []})
    return Response(svc.unread(u))
