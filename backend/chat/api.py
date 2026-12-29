"""Team chat API (staff only).

GET  /chat/conversations                      my chats (pinned first, then latest), unread counts
POST /chat/conversations                      {kind:"direct", userId} → open / create; {kind:"group", title, memberIds[], description?}
GET  /chat/conversations/{id}                 detail, members, read positions
PATCH /chat/conversations/{id}                {title?, description?} (group admin) · {muted?, pinned?} (anyone, for themselves)
POST /chat/conversations/{id}/members         {userIds[]} add (admin)
POST /chat/conversations/{id}/members/{uid}   {action:"remove"|"make_admin"|"remove_admin"}
POST /chat/conversations/{id}/leave
GET  /chat/conversations/{id}/messages        ?before=<message id>  40 at a time, oldest first
POST /chat/conversations/{id}/messages        {body, replyTo?, clientId?} or multipart with file
POST /chat/conversations/{id}/read            {upto}
POST /chat/conversations/{id}/typing
PATCH/DELETE /chat/messages/{id}              edit (24 h) / delete for everyone (sender)
POST /chat/messages/{id}/react                {emoji}
GET  /chat/files/{message id}                 download (?inline=1 for photos)
GET  /chat/updates?since=<cursor>&open=<id>   everything that changed: messages, my chats, reads, typing, who is online
GET  /chat/people?q=                          colleagues to start a chat with
GET  /chat/search?q=                          my messages
GET  /chat/unread                             badge total
POST /chat/messages/{id}/forward              {conversationIds[]}  copy into other chats ("Forwarded")
POST /chat/messages/{id}/star                 {on}  save for later · GET /chat/starred
GET  /chat/messages/{id}/info                 read / not read by (sender only)
POST /chat/conversations/{id}/pin             {messageId|null}  (group admin)
GET  /chat/conversations/{id}/files           photos, documents, voice notes
PATCH /chat/conversations/{id}                {announce} only admins post (group admin)
POST /chat/project-group                      {projectId} open / sync the project team group
POST /chat/conversations/{id}/call            start a meeting (video / audio / screen share) or get the one running → {message, joinUrl}
POST /chat/messages/{id}/join                 → {joinUrl} (own Jitsi token) · POST /chat/messages/{id}/end-call (who started it)
"""
import uuid

from django.db.models import Max
from django.http import FileResponse, Http404
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from core.services import DomainError

from . import services as svc
from .models import Conversation, Member, Message, Reaction

OVERLAP = 50  # re-read the last few changes on every poll, so a slow transaction committed late is not missed
PAGE = 40


def _uuid(v):
    try: return uuid.UUID(str(v))
    except (TypeError, ValueError): return None


def _person(u, online=None, now=0):
    if not u: return None
    out = {"id": str(u.pk), "name": svc.name(u), "jobTitle": getattr(u, "job_title", "") or "", "hasAvatar": bool(getattr(u, "avatar", None)), "version": getattr(u, "version", 1)}
    if online is not None: out["online"] = now - online.get(u.pk, 0) < svc.ONLINE_SECONDS
    return out


def _preview(m):
    if not m: return None
    text = "This message was deleted" if m.deleted_at else (m.body or (f"🎤 Voice message ({m.duration // 60}:{m.duration % 60:02d})" if m.kind == "voice"
                                                                     else f"📎 {m.file_name}" if m.file_name else ""))
    return {"id": str(m.pk), "text": text[:120], "kind": m.kind, "senderId": str(m.sender_id) if m.sender_id else None,
            "senderName": svc.name(m.sender), "at": m.created_at, "deleted": bool(m.deleted_at)}


def msg_out(m, user):
    deleted = bool(m.deleted_at)
    out = {"id": str(m.pk), "conversationId": str(m.conversation_id), "kind": m.kind, "body": "" if deleted else m.body,
           "deleted": deleted, "sender": _person(m.sender), "mine": m.sender_id == user.pk, "at": m.created_at,
           "editedAt": m.edited_at, "mentions": m.mentions, "seq": m.change_seq, "replyTo": None, "file": None, "reactions": [],
           "forwarded": m.forwarded, "starred": any(s.user_id == user.pk for s in m.stars.all())}
    if m.reply_to_id:
        r = m.reply_to
        out["replyTo"] = {"id": str(r.pk), "senderName": svc.name(r.sender), "text": "This message was deleted" if r.deleted_at else (r.body[:140] or ("🎤 Voice message" if r.kind == "voice" else f"📎 {r.file_name}"))} if r else None
    if m.kind == "call" and m.meeting_id:
        from django.utils import timezone
        e = m.meeting
        out["call"] = {"title": e.title, "start": e.start, "end": e.end, "live": not e.cancelled_at and e.end > timezone.now(),
                       "canEnd": e.organizer_id == user.pk}
    if m.file and not deleted:
        out["file"] = {"name": m.file_name, "size": m.file_size, "type": m.file_type, "image": m.file_type.startswith("image/"), "url": f"/chat/files/{m.pk}",
                       "voice": m.kind == "voice", "duration": m.duration}
    if not deleted:
        groups = {}
        for x in m.reactions.all():
            g = groups.setdefault(x.emoji, {"emoji": x.emoji, "count": 0, "mine": False, "names": []})
            g["count"] += 1; g["mine"] |= x.user_id == user.pk; g["names"].append(svc.name(x.user))
        out["reactions"] = list(groups.values())
    return out


def _messages(qs):
    return qs.select_related("sender", "reply_to", "reply_to__sender", "meeting").prefetch_related("reactions__user", "stars")


def conv_out(mem, user, online, now, last=None, people=None):
    c = mem.conversation
    others = people if people is not None else [m.user for m in c.members.filter(left_at__isnull=True).exclude(user=user).select_related("user")]
    other = others[0] if c.kind == "direct" and others else None
    return {"id": str(c.pk), "kind": c.kind, "title": c.title if c.kind == "group" else svc.name(other) or "Former colleague",
            "description": c.description, "person": _person(other, online, now) if other else None, "memberCount": len(others) + 1,
            "unread": getattr(mem, "unread", None) or 0, "muted": mem.muted, "pinned": mem.pinned, "role": mem.role,
            "lastMessage": _preview(last), "lastMessageAt": c.last_message_at or c.created_at, "seq": max(c.change_seq, mem.change_seq), "left": bool(mem.left_at),
            "projectId": str(c.project_id) if c.project_id else None, "announce": c.announce,
            "canPost": not (c.announce and mem.role != "admin"), "pinnedMessageId": str(c.pinned_message_id) if c.pinned_message_id else None}


def _list(user, members):
    members = list(members)
    conv_ids = [m.conversation_id for m in members]
    lasts = {}
    top = Message.objects.filter(conversation_id__in=conv_ids).values("conversation_id").annotate(x=Max("id"))
    for m in Message.objects.filter(pk__in=[t["x"] for t in top]).select_related("sender"): lasts[m.conversation_id] = m
    people = {}
    for m in Member.objects.filter(conversation_id__in=conv_ids, left_at__isnull=True).exclude(user=user).select_related("user"):
        people.setdefault(m.conversation_id, []).append(m.user)
    online, now = svc.online({u.pk for us in people.values() for u in us})
    return [conv_out(m, user, online, now, lasts.get(m.conversation_id), people.get(m.conversation_id, [])) for m in members]


def _detail(user, mem):
    c = mem.conversation
    members = list(c.members.filter(left_at__isnull=True).select_related("user").order_by("-role", "user__first_name"))
    online, now = svc.online([m.user_id for m in members])
    mem.unread = Message.objects.filter(conversation=c, id__gt=mem.last_read_id, deleted_at__isnull=True).exclude(sender=user).exclude(kind="system").count()
    out = conv_out(mem, user, online, now, c.messages.order_by("-id").select_related("sender").first(), [m.user for m in members if m.user_id != user.pk])
    out["members"] = [{**_person(m.user, online, now), "role": m.role, "self": m.user_id == user.pk} for m in members]
    out["reads"] = {str(m.user_id): m.last_read_id for m in members if m.user_id != user.pk}
    out["canManage"] = c.kind == "group" and mem.role == "admin"
    out["canPin"] = c.kind == "direct" or mem.role == "admin"
    pm = c.pinned_message
    out["pinnedMessage"] = _preview(pm) if pm and not pm.deleted_at and pm.pk > mem.history_from else None
    return out


@api_view(["GET", "POST"])
def conversations(request):
    u = request.user; svc.require_staff(u)
    if request.method == "GET":
        return Response({"items": _list(u, svc.my_conversations(u)[:300])})
    d = request.data
    if d.get("kind") == "direct":
        conv = svc.direct(u, _uuid(d.get("userId")))
    elif d.get("kind") == "group":
        ids = [x for x in map(_uuid, d.get("memberIds") or []) if x]
        conv = svc.group(u, d.get("title"), ids, d.get("description") or "")
    else:
        raise DomainError("Choose a person or create a group.", field_errors={"kind": ["direct or group"]})
    return Response(_detail(u, svc.membership(u, conv.pk)), status=201)


@api_view(["GET", "PATCH"])
def conversation(request, pk):
    u = request.user; svc.require_staff(u)
    try:
        if request.method == "PATCH":
            d = request.data
            if "title" in d or "description" in d:
                svc.rename(u, pk, d.get("title", svc.membership(u, pk).conversation.title), d.get("description"))
            if "muted" in d or "pinned" in d:
                svc.prefs(u, pk, d.get("muted"), d.get("pinned"))
            if "announce" in d:
                svc.set_announce(u, pk, d.get("announce") in (True, "true", "1", 1))
        return Response(_detail(u, svc.membership(u, pk)))
    except Conversation.DoesNotExist:
        raise Http404


@api_view(["POST"])
def members(request, pk, uid=None):
    u = request.user; svc.require_staff(u)
    try:
        if uid is None:
            svc.add_members(u, pk, [x for x in map(_uuid, request.data.get("userIds") or []) if x])
        else:
            action = request.data.get("action")
            if action == "remove": svc.remove_member(u, pk, uid)
            elif action in ("make_admin", "remove_admin"): svc.set_admin(u, pk, uid, action == "make_admin")
            else: raise DomainError("Unknown action.", field_errors={"action": ["remove, make_admin or remove_admin"]})
            if str(uid) == str(u.pk) and action == "remove": return Response({"left": True})
        return Response(_detail(u, svc.membership(u, pk)))
    except Conversation.DoesNotExist:
        raise Http404


@api_view(["POST"])
def leave(request, pk):
    u = request.user; svc.require_staff(u)
    try: svc.leave(u, pk)
    except Conversation.DoesNotExist: raise Http404
    return Response({"left": True})


@api_view(["GET", "POST"])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def messages(request, pk):
    u = request.user; svc.require_staff(u)
    try: mem = svc.membership(u, pk)
    except Conversation.DoesNotExist: raise Http404
    if request.method == "POST":
        d = request.data
        reply = d.get("replyTo")
        try: reply = int(reply) if reply else None
        except ValueError: raise DomainError("Unknown message to reply to.", field_errors={"replyTo": ["Invalid"]})
        voice = None
        if d.get("voice") in ("1", "true", True):
            try: voice = int(round(float(d.get("duration") or 0)))
            except ValueError: raise DomainError("Unknown length.", field_errors={"duration": ["Invalid"]})
        try: m = svc.send(u, pk, d.get("body") or "", reply, _uuid(d.get("clientId")), request.FILES.get("file"), voice)
        except Conversation.DoesNotExist: raise Http404
        return Response(msg_out(_messages(Message.objects.filter(pk=m.pk)).get(), u), status=201)
    qs = Message.objects.filter(conversation_id=pk, id__gt=mem.history_from)
    before = request.query_params.get("before")
    if before:
        try: qs = qs.filter(id__lt=int(before))
        except ValueError: raise DomainError("Invalid position.")
    rows = list(_messages(qs).order_by("-id")[:PAGE + 1])
    more = len(rows) > PAGE
    rows = list(reversed(rows[:PAGE]))
    return Response({"items": [msg_out(m, u) for m in rows], "hasMore": more})


@api_view(["POST"])
def read(request, pk):
    u = request.user; svc.require_staff(u)
    try: svc.read(u, pk, int(request.data.get("upto") or 0))
    except (Conversation.DoesNotExist, ValueError): raise Http404
    return Response({"ok": True})


@api_view(["POST"])
def typing(request, pk):
    u = request.user; svc.require_staff(u)
    try: svc.typing(u, pk)
    except Conversation.DoesNotExist: raise Http404
    return Response(status=204)


@api_view(["PATCH", "DELETE"])
def message(request, mid):
    u = request.user; svc.require_staff(u)
    try:
        m = svc.edit(u, mid, request.data.get("body")) if request.method == "PATCH" else svc.delete(u, mid)
    except Message.DoesNotExist:
        raise Http404
    return Response(msg_out(_messages(Message.objects.filter(pk=m.pk)).get(), u))


@api_view(["POST"])
def react(request, mid):
    u = request.user; svc.require_staff(u)
    try: m = svc.react(u, mid, request.data.get("emoji"))
    except Message.DoesNotExist: raise Http404
    return Response(msg_out(_messages(Message.objects.filter(pk=m.pk)).get(), u))


@api_view(["GET"])
def file(request, mid):
    u = request.user; svc.require_staff(u)
    m = Message.objects.filter(pk=mid, deleted_at__isnull=True).exclude(file="").first()
    if not m or not Member.objects.filter(conversation_id=m.conversation_id, user=u, left_at__isnull=True, history_from__lt=m.pk).exists(): raise Http404
    try: handle = m.file.open("rb")
    except FileNotFoundError: raise Http404
    inline = request.query_params.get("inline") == "1" and m.file_type.startswith(("image/", "audio/"))
    r = FileResponse(handle, as_attachment=not inline, filename=m.file_name, content_type=m.file_type)
    r["Cache-Control"] = "private, max-age=86400"
    r["X-Content-Type-Options"] = "nosniff"
    r["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; sandbox"
    return r


@api_view(["GET"])
def updates(request):
    """The browser polls this every few seconds while chat is open (and slower elsewhere for the badge)."""
    u = request.user; svc.require_staff(u)
    svc.seen(u)
    raw = request.query_params.get("since")
    mine = Member.objects.filter(user=u, conversation__org_id=u.org_id)
    active = dict(mine.filter(left_at__isnull=True).values_list("conversation_id", "history_from"))
    out = {"messages": [], "conversations": [], "removed": [], "reads": {}, "typing": [], "online": []}
    if raw in (None, ""):
        from django.db import connection
        with connection.cursor() as c:  # first call: start from now; the page loads history separately
            c.execute("SELECT last_value FROM chat_change_seq"); cursor = c.fetchone()[0]
    else:
        try: cursor = max(0, int(raw))
        except ValueError: raise DomainError("Invalid cursor.")
        since = max(0, cursor - OVERLAP)
        changed = [m for m in _messages(Message.objects.filter(conversation_id__in=list(active), change_seq__gt=since)).order_by("change_seq")[:500]
                   if m.pk > active.get(m.conversation_id, 0)]
        out["messages"] = [msg_out(m, u) for m in changed]
        reads = list(Member.objects.filter(conversation_id__in=list(active), change_seq__gt=since).exclude(user=u))
        for r in reads: out["reads"].setdefault(str(r.conversation_id), {})[str(r.user_id)] = r.last_read_id
        conv_ids = {m.conversation_id for m in changed} | {r.conversation_id for r in reads}
        conv_ids |= set(Conversation.objects.filter(pk__in=list(active), change_seq__gt=since).values_list("pk", flat=True))
        conv_ids |= set(mine.filter(change_seq__gt=since, left_at__isnull=True).values_list("conversation_id", flat=True))
        out["conversations"] = _list(u, svc.my_conversations(u).filter(conversation_id__in=conv_ids))
        out["removed"] = [str(c) for c in mine.filter(left_at__isnull=False, change_seq__gt=since).values_list("conversation_id", flat=True)]
        cursor = max([cursor, *(m.change_seq for m in changed), *(c["seq"] for c in out["conversations"]), *(r.change_seq for r in reads)])
    open_id = _uuid(request.query_params.get("open"))
    if open_id and open_id in active:
        ids = list(Member.objects.filter(conversation_id=open_id, left_at__isnull=True).values_list("user_id", flat=True))
        out["typing"] = svc.typers(open_id, ids, u.pk)
    direct_people = list(Member.objects.filter(conversation_id__in=list(active), conversation__kind="direct", left_at__isnull=True).exclude(user=u).values_list("user_id", flat=True)[:300])
    seen_at, now = svc.online(direct_people)
    out["online"] = [str(i) for i, t in seen_at.items() if now - t < svc.ONLINE_SECONDS]
    out["unread"] = svc.unread_total(u)
    out["cursor"] = cursor
    return Response(out)


@api_view(["GET"])
def people(request):
    u = request.user; svc.require_staff(u)
    from django.db.models import Q
    qs = svc.colleagues(u).exclude(pk=u.pk)
    q = (request.query_params.get("q") or "").strip()
    for t in q.split()[:4]:
        qs = qs.filter(Q(first_name__icontains=t) | Q(last_name__icontains=t) | Q(username__icontains=t) | Q(job_title__icontains=t) | Q(email__icontains=t))
    rows = list(qs.order_by("first_name", "last_name")[:60])
    online, now = svc.online([p.pk for p in rows])
    return Response({"items": [_person(p, online, now) for p in rows]})


@api_view(["GET"])
def search(request):
    u = request.user; svc.require_staff(u)
    q = " ".join((request.query_params.get("q") or "").split())
    if len(q) < 2: raise DomainError("Type at least 2 characters.", field_errors={"q": ["Too short"]})
    rows = svc.search(u, q)
    return Response({"items": [{**msg_out(m, u), "conversationTitle": m.conversation.title if m.conversation.kind == "group" else ""} for m in rows]})


@api_view(["GET"])
def unread(request):
    u = request.user
    if not svc.is_internal(u): return Response({"total": 0})
    return Response({"total": svc.unread_total(u)})


def _one(m, u):
    return msg_out(_messages(Message.objects.filter(pk=m.pk)).get(), u)


@api_view(["POST"])
def forward(request, mid):
    u = request.user; svc.require_staff(u)
    ids = [x for x in map(_uuid, request.data.get("conversationIds") or []) if x]
    try: rows = svc.forward(u, mid, ids)
    except Conversation.DoesNotExist: raise Http404
    return Response({"items": [_one(m, u) for m in rows]}, status=201)


@api_view(["POST"])
def star(request, mid):
    u = request.user; svc.require_staff(u)
    m = svc.star(u, mid, request.data.get("on", True) not in (False, "false", "0", 0))
    return Response(_one(m, u))


@api_view(["GET"])
def starred(request):
    u = request.user; svc.require_staff(u)
    rows = svc.starred(u)
    ids = [m.pk for m in rows]
    full = {m.pk: m for m in _messages(Message.objects.filter(pk__in=ids)).select_related("conversation")}
    return Response({"items": [{**msg_out(full[i], u), "conversationTitle": full[i].conversation.title if full[i].conversation.kind == "group" else svc.name(full[i].sender)} for i in ids if i in full]})


@api_view(["GET"])
def info(request, mid):
    u = request.user; svc.require_staff(u)
    return Response(svc.read_info(u, mid))


@api_view(["POST"])
def pin(request, pk):
    u = request.user; svc.require_staff(u)
    raw = request.data.get("messageId")
    try: mid = int(raw) if raw else None
    except ValueError: raise DomainError("Unknown message.", field_errors={"messageId": ["Invalid"]})
    try: svc.pin(u, pk, mid)
    except Conversation.DoesNotExist: raise Http404
    return Response(_detail(u, svc.membership(u, pk)))


@api_view(["GET"])
def files(request, pk):
    u = request.user; svc.require_staff(u)
    try: rows = svc.files(u, pk)
    except Conversation.DoesNotExist: raise Http404
    return Response({"items": [{"id": str(m.pk), "name": m.file_name, "size": m.file_size, "type": m.file_type, "voice": m.kind == "voice",
                                "image": m.file_type.startswith("image/"), "url": f"/chat/files/{m.pk}", "senderName": svc.name(m.sender), "at": m.created_at} for m in rows]})


@api_view(["POST"])
def project_group(request):
    u = request.user; svc.require_staff(u)
    pid = _uuid(request.data.get("projectId"))
    if not pid: raise DomainError("Choose a project.", field_errors={"projectId": ["Required"]})
    conv, added = svc.project_group(u, pid)
    return Response({**_detail(u, svc.membership(u, conv.pk)), "added": added}, status=201)


@api_view(["POST"])
def call(request, pk):
    u = request.user; svc.require_staff(u)
    try: m, created = svc.start_call(u, pk)
    except Conversation.DoesNotExist: raise Http404
    return Response({"message": _one(m, u), "joinUrl": svc.join_call(u, m.pk), "created": created}, status=201 if created else 200)


@api_view(["POST"])
def join(request, mid):
    u = request.user; svc.require_staff(u)
    return Response({"joinUrl": svc.join_call(u, mid)})


@api_view(["POST"])
def end_call(request, mid):
    u = request.user; svc.require_staff(u)
    return Response(_one(svc.end_call(u, mid), u))
