"""Team chat rules: who can talk to whom, sending, editing, reading, and the change feed the browser polls."""
from datetime import timedelta
import uuid
from pathlib import Path

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, OuterRef, Q, Subquery
from django.utils import timezone

from core.services import DomainError, Forbidden
from iam.models import User

from .models import Conversation, Member, Message, Reaction, Star, next_seq

EDIT_WINDOW = timedelta(hours=24)
ONLINE_SECONDS = 60
TYPING_SECONDS = 6
MAX_GROUP = 256
EMOJI = ("👍", "❤️", "😂", "😮", "🙏", "✅")
FILE_MAX = 25 * 1024 * 1024
OFFICE = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
TEXT = {".txt": "text/plain", ".csv": "text/csv"}


def name(u):
    return (u.get_full_name() or u.username).strip() if u else ""


def is_internal(u):
    return bool(u and u.is_active and not u.party_id)


def colleagues(user):
    """Everyone the user may chat with: active staff of the same organisation (never vendor / contractor / client logins)."""
    return User.objects.filter(org_id=user.org_id, is_active=True, party_id__isnull=True)


def require_staff(user):
    if not is_internal(user): raise Forbidden("Team chat is for Apicon staff.")


def membership(user, conversation_id, *, lock=False):
    qs = Member.objects.select_related("conversation").filter(conversation_id=conversation_id, user=user, left_at__isnull=True,
                                                               conversation__org_id=user.org_id)
    m = (qs.select_for_update() if lock else qs).first()
    if not m: raise Conversation.DoesNotExist
    return m


def seen(user):
    cache.set(f"chat:seen:{user.pk}", timezone.now().timestamp(), ONLINE_SECONDS * 5)


def online(user_ids):
    keys = {f"chat:seen:{i}": i for i in user_ids}
    got = cache.get_many(list(keys))
    now = timezone.now().timestamp()
    return {keys[k]: v for k, v in got.items()}, now


def touch(obj, *fields):
    obj.change_seq = next_seq()
    obj.save(update_fields=[*fields, "change_seq"])


# ---------- conversations ----------

@transaction.atomic
def direct(user, other_id):
    other = colleagues(user).filter(pk=other_id).first()
    if not other: raise DomainError("Choose a colleague.", field_errors={"userId": ["Not a colleague"]})
    if other.pk == user.pk: raise DomainError("Choose someone other than yourself.", field_errors={"userId": ["That is you"]})
    a, b = sorted([str(user.pk), str(other.pk)])
    key = f"{a}:{b}"
    conv = Conversation.objects.filter(direct_key=key).first()
    if conv is None:
        try:
            with transaction.atomic():
                conv = Conversation.objects.create(org_id=user.org_id, kind="direct", direct_key=key, created_by=user, change_seq=next_seq())
                for u in (user, other): Member.objects.create(conversation=conv, user=u, change_seq=next_seq())
        except IntegrityError:  # opened at the same moment by the other person
            conv = Conversation.objects.get(direct_key=key)
    return conv


@transaction.atomic
def group(user, title, member_ids, description=""):
    title = " ".join((title or "").split())[:80]
    if not title: raise DomainError("Give the group a name.", field_errors={"title": ["Required"]})
    people = list(colleagues(user).filter(pk__in=member_ids).exclude(pk=user.pk))
    if not people: raise DomainError("Add at least one colleague.", field_errors={"memberIds": ["Add people"]})
    if len(people) + 1 > MAX_GROUP: raise DomainError(f"A group can have up to {MAX_GROUP} people.", field_errors={"memberIds": ["Too many"]})
    conv = Conversation.objects.create(org_id=user.org_id, kind="group", title=title, description=(description or "")[:300], created_by=user, change_seq=next_seq())
    Member.objects.create(conversation=conv, user=user, role="admin", change_seq=next_seq())
    for p in people: Member.objects.create(conversation=conv, user=p, change_seq=next_seq())
    system(conv, user, f"{name(user)} created the group “{title}”")
    return conv


def system(conv, actor, text):
    m = Message.objects.create(conversation=conv, sender=actor, kind="system", body=text[:500], change_seq=next_seq())
    conv.last_message_at = m.created_at
    touch(conv, "last_message_at")
    return m


def _admin(member):
    if member.conversation.kind != "group": raise DomainError("Only groups have members to manage.")
    if member.role != "admin": raise Forbidden("Only a group admin can do this.")


@transaction.atomic
def rename(user, conv_id, title, description=None):
    m = membership(user, conv_id, lock=True); _admin(m)
    conv, title = m.conversation, " ".join((title or "").split())[:80]
    if not title: raise DomainError("Give the group a name.", field_errors={"title": ["Required"]})
    if title != conv.title:
        conv.title = title
        system(conv, user, f"{name(user)} renamed the group to “{title}”")
    if description is not None: conv.description = description[:300]
    touch(conv, "title", "description")
    return conv


@transaction.atomic
def add_members(user, conv_id, user_ids):
    m = membership(user, conv_id, lock=True); _admin(m)
    conv = m.conversation
    people = list(colleagues(user).filter(pk__in=user_ids))
    if not people: raise DomainError("Choose colleagues to add.", field_errors={"userIds": ["Choose people"]})
    if conv.members.filter(left_at__isnull=True).count() + len(people) > MAX_GROUP: raise DomainError(f"A group can have up to {MAX_GROUP} people.")
    added = []
    for p in people:
        mem, new = Member.objects.get_or_create(conversation=conv, user=p, defaults={"change_seq": next_seq()})
        if new or mem.left_at:
            mem.left_at, mem.role = None, "member"
            # A returning member sees history from now on, not what was said while they were away.
            mem.last_read_id = mem.history_from = conv.messages.aggregate(x=Max("id"))["x"] or 0
            touch(mem, "left_at", "role", "last_read_id", "history_from")
            added.append(name(p))
    if added: system(conv, user, f"{name(user)} added {', '.join(added)}")
    return conv


@transaction.atomic
def remove_member(user, conv_id, user_id):
    me = membership(user, conv_id, lock=True)
    conv = me.conversation
    if str(user_id) == str(user.pk): return leave(user, conv_id)
    _admin(me)
    mem = conv.members.filter(user_id=user_id, left_at__isnull=True).select_related("user").first()
    if not mem: raise DomainError("That person is not in this group.")
    mem.left_at = timezone.now(); touch(mem, "left_at")
    system(conv, user, f"{name(user)} removed {name(mem.user)}")
    return conv


@transaction.atomic
def set_admin(user, conv_id, user_id, admin):
    me = membership(user, conv_id, lock=True); _admin(me)
    mem = me.conversation.members.filter(user_id=user_id, left_at__isnull=True).first()
    if not mem: raise DomainError("That person is not in this group.")
    if not admin and mem.role == "admin" and me.conversation.members.filter(left_at__isnull=True, role="admin").count() == 1:
        raise DomainError("A group needs at least one admin.")
    mem.role = "admin" if admin else "member"; touch(mem, "role")
    return me.conversation


@transaction.atomic
def leave(user, conv_id):
    me = membership(user, conv_id, lock=True)
    conv = me.conversation
    if conv.kind != "group": raise DomainError("You can only leave a group.")
    me.left_at = timezone.now(); touch(me, "left_at")
    rest = conv.members.filter(left_at__isnull=True)
    if me.role == "admin" and not rest.filter(role="admin").exists():
        heir = rest.order_by("joined_at").first()  # the longest-standing member keeps the group running
        if heir: heir.role = "admin"; touch(heir, "role")
    system(conv, user, f"{name(user)} left")
    return conv


def prefs(user, conv_id, muted=None, pinned=None):
    m = membership(user, conv_id)
    fields = []
    if muted is not None: m.muted = bool(muted); fields.append("muted")
    if pinned is not None: m.pinned = bool(pinned); fields.append("pinned")
    if fields: touch(m, *fields)
    return m


# ---------- messages ----------

def check_file(up):
    """Photos and PDFs (same checks as ERP attachments), Office files, text / CSV. Active content is refused."""
    from files.api import scan, validate_file
    if not up or not up.size or up.size > FILE_MAX: raise DomainError("Choose a file up to 25 MB.", field_errors={"file": ["Missing or too large"]})
    ext = Path(up.name or "").suffix.lower()
    head = up.read(8); up.seek(0)
    if ext in OFFICE:
        if not head.startswith(b"PK\x03\x04"): raise DomainError("That file is not a valid Office document.", code="FILE_TYPE")
        mime = OFFICE[ext]
    elif ext in TEXT:
        data = up.read(); up.seek(0)
        try: data.decode("utf-8")
        except UnicodeDecodeError: raise DomainError("Text files must be UTF-8.", code="FILE_TYPE")
        if b"\x00" in data: raise DomainError("That file is not plain text.", code="FILE_TYPE")
        mime = TEXT[ext]
    else:
        try: mime, ext = validate_file(up)
        except DomainError: raise DomainError("Send a photo, PDF, Word, Excel, PowerPoint, text or CSV file.", code="FILE_TYPE", field_errors={"file": ["Type not allowed"]})
    scan(up)
    return mime, ext


VOICE_MAX, VOICE_SECONDS = 10 * 1024 * 1024, 300


def check_voice(up, seconds):
    """Recorded voice note from the browser or phone: WebM/Opus (Chrome, Android), MP4/AAC (Safari, iPhone) or Ogg. Up to 5 minutes."""
    if not up or not up.size or up.size > VOICE_MAX: raise DomainError("Voice message is empty or too long.", field_errors={"file": ["Missing or too large"]})
    if not 1 <= seconds <= VOICE_SECONDS: raise DomainError("A voice message can be 1 second to 5 minutes long.", field_errors={"duration": ["1-300"]})
    head = up.read(12); up.seek(0)
    if head.startswith(b"\x1aE\xdf\xa3"): return "audio/webm", ".webm"
    if head.startswith(b"OggS"): return "audio/ogg", ".ogg"
    if head[4:8] == b"ftyp": return "audio/mp4", ".m4a"
    raise DomainError("That recording could not be read. Try again.", code="FILE_TYPE", field_errors={"file": ["Not audio"]})


def _mentions(conv, body):
    if "@" not in body: return []
    low = body.lower()
    return [str(m.user_id) for m in conv.members.filter(left_at__isnull=True).select_related("user")
            if name(m.user) and f"@{name(m.user).lower()}" in low]


@transaction.atomic
def send(user, conv_id, body="", reply_to=None, client_id=None, upload=None, voice=None):
    me = membership(user, conv_id, lock=True)
    conv = me.conversation
    body = (body or "").strip()
    if len(body) > 4000: raise DomainError("A message can be up to 4,000 characters.", field_errors={"body": ["Too long"]})
    if not body and not upload: raise DomainError("Type a message.", field_errors={"body": ["Empty"]})
    if client_id:
        old = Message.objects.filter(sender=user, client_id=client_id).first()
        if old:
            if old.conversation_id != conv.pk: raise DomainError("This send was already used.", code="IDEMPOTENCY_CONFLICT", status=409)
            return old
    parent = None
    if reply_to:
        parent = conv.messages.filter(pk=reply_to).first()
        if not parent: raise DomainError("The message you replied to is not in this chat.", field_errors={"replyTo": ["Not found"]})
    if conv.announce and me.role != "admin": raise Forbidden("Only group admins post in this announcement group.")
    msg = Message(conversation=conv, sender=user, body=body, reply_to=parent, client_id=client_id, mentions=_mentions(conv, body))
    if upload and voice is not None:
        mime, ext = check_voice(upload, voice)
        msg.kind, msg.file_type, msg.file_size, msg.duration = "voice", mime, upload.size, voice
        msg.file_name = f"Voice message {timezone.localtime():%d-%m-%Y %H%M}{ext}"
    elif upload:
        mime, ext = check_file(upload)
        msg.kind, msg.file_type, msg.file_size = "file", mime, upload.size
        msg.file_name = Path(upload.name).name[:255]
    if upload:
        msg.file.save(f"{conv.org_id}/{uuid.uuid4()}{ext}", upload, save=False)
    try:
        msg.change_seq = next_seq()  # after the (slow) file upload, so the change number is committed quickly
        msg.save()
        conv.last_message_at = msg.created_at
        touch(conv, "last_message_at")
        me.last_read_id = msg.pk; touch(me, "last_read_id")  # your own message is read
    except Exception:
        if msg.file: msg.file.storage.delete(msg.file.name)  # no orphan upload when the send fails
        raise
    transaction.on_commit(lambda: notify(msg.pk))
    return msg


def notify(message_id):
    """Bell notification for people who are not looking at chat right now: always for a direct message or an @mention,
    at most one per chat per hour (in-app only, never email)."""
    from notify.services import _add
    msg = Message.objects.select_related("conversation", "sender").filter(pk=message_id).first()
    if not msg or msg.kind == "system": return
    conv = msg.conversation
    if msg.kind == "call":  # a meeting is time-bound: tell every member, even in a busy group
        for m in conv.members.filter(left_at__isnull=True, muted=False).exclude(user_id=msg.sender_id).select_related("user"):
            _add(m.user, f"chatcall:{msg.pk}:{m.user_id}", "chat", f"{name(msg.sender)} started a meeting",
                 conv.title if conv.kind == "group" else "Join from the chat — video, audio and screen sharing", f"/chat?c={conv.pk}", "warning")
        return
    members = list(conv.members.filter(left_at__isnull=True).exclude(user_id=msg.sender_id).select_related("user"))
    last, now = online([m.user_id for m in members])
    hour = timezone.now().strftime("%Y%m%d%H")
    for m in members:
        if m.muted and str(m.user_id) not in msg.mentions: continue
        if now - last.get(m.user_id, 0) < ONLINE_SECONDS: continue  # they are in chat and will see it there
        if conv.kind == "group" and str(m.user_id) not in msg.mentions: continue
        who = name(msg.sender)
        title = f"{who} mentioned you in {conv.title}" if conv.kind == "group" else f"New message from {who}"
        text = msg.body[:140] if msg.body else ("Sent a voice message" if msg.kind == "voice" else f"Sent a file: {msg.file_name}")
        _add(m.user, f"chat:{conv.pk}:{m.user_id}:{hour}", "chat", title, text, f"/chat?c={conv.pk}")


@transaction.atomic
def edit(user, message_id, body):
    msg = Message.objects.select_for_update().select_related("conversation").filter(pk=message_id, sender=user, deleted_at__isnull=True).first()
    if not msg or not Member.objects.filter(conversation_id=msg.conversation_id, user=user, left_at__isnull=True).exists(): raise Message.DoesNotExist
    if msg.kind in ("system", "call"): raise DomainError("This message cannot be edited.")
    if timezone.now() - msg.created_at > EDIT_WINDOW: raise DomainError("Messages can be edited for 24 hours.", code="EDIT_CLOSED")
    body = (body or "").strip()
    if not body and not msg.file: raise DomainError("Type a message.", field_errors={"body": ["Empty"]})
    if len(body) > 4000: raise DomainError("A message can be up to 4,000 characters.", field_errors={"body": ["Too long"]})
    msg.body, msg.edited_at, msg.mentions = body, timezone.now(), _mentions(msg.conversation, body)
    touch(msg, "body", "edited_at", "mentions")
    return msg


@transaction.atomic
def delete(user, message_id):
    """Delete for everyone: text and file are removed; the bubble shows "This message was deleted"."""
    msg = Message.objects.select_for_update().filter(pk=message_id, sender=user, deleted_at__isnull=True).first()
    if not msg or not Member.objects.filter(conversation_id=msg.conversation_id, user=user, left_at__isnull=True).exists(): raise Message.DoesNotExist
    if msg.kind == "system": raise DomainError("This message cannot be deleted.")
    stored = msg.file.name
    msg.body, msg.deleted_at, msg.mentions, msg.file_name, msg.file_size, msg.file_type = "", timezone.now(), [], "", 0, ""
    msg.file = ""
    msg.reactions.all().delete()
    touch(msg, "body", "deleted_at", "mentions", "file", "file_name", "file_size", "file_type")
    if stored:
        from django.core.files.storage import default_storage
        transaction.on_commit(lambda: default_storage.delete(stored))
    return msg


@transaction.atomic
def react(user, message_id, emoji):
    if emoji not in EMOJI: raise DomainError("Choose one of the reactions.", field_errors={"emoji": ["Unknown"]})
    msg = Message.objects.select_for_update().filter(pk=message_id, deleted_at__isnull=True).exclude(kind="system").first()
    if not msg or not Member.objects.filter(conversation_id=msg.conversation_id, user=user, left_at__isnull=True).exists(): raise Message.DoesNotExist
    mine = Reaction.objects.filter(message=msg, user=user)
    same = mine.filter(emoji=emoji).first()
    mine.delete()  # one reaction per person; tapping the same one again removes it
    if not same: Reaction.objects.create(message=msg, user=user, emoji=emoji)
    touch(msg)
    return msg


def read(user, conv_id, upto):
    m = membership(user, conv_id)
    top = m.conversation.messages.filter(pk__lte=upto).aggregate(x=Max("id"))["x"] or 0
    if top > m.last_read_id:
        m.last_read_id = top; touch(m, "last_read_id")
    return m


def typing(user, conv_id):
    membership(user, conv_id)
    cache.set(f"chat:typing:{conv_id}:{user.pk}", name(user), TYPING_SECONDS)


def typers(conv_id, user_ids, me):
    keys = {f"chat:typing:{conv_id}:{u}": u for u in user_ids if u != me}
    return sorted(cache.get_many(list(keys)).values())


# ---------- reading ----------

def my_conversations(user):
    unread = Message.objects.filter(conversation=OuterRef("conversation"), id__gt=OuterRef("last_read_id"), deleted_at__isnull=True) \
        .exclude(sender=user).exclude(kind="system").values("conversation").annotate(n=Count("id")).values("n")
    return Member.objects.filter(user=user, left_at__isnull=True, conversation__org_id=user.org_id).select_related("conversation") \
        .annotate(unread=Subquery(unread)).order_by("-pinned", "-conversation__last_message_at", "-conversation__created_at")


def unread_total(user):
    return sum((m.unread or 0) for m in my_conversations(user) if not m.muted)


def search(user, q):
    since = dict(Member.objects.filter(user=user, left_at__isnull=True).values_list("conversation_id", "history_from"))
    if not since: return []
    visible = Q()
    for cid, start in since.items(): visible |= Q(conversation_id=cid, id__gt=start)  # never what was said before they joined
    qs = Message.objects.filter(visible, deleted_at__isnull=True).exclude(kind="system")
    for t in q.split()[:6]: qs = qs.filter(Q(body__icontains=t) | Q(file_name__icontains=t))
    return list(qs.select_related("sender", "conversation").order_by("-id")[:40])


# ---------- CH-2: forward, pin, star, read info, files, project groups, announcement ----------

def _visible_message(user, mid):
    msg = Message.objects.select_related("conversation", "sender").filter(pk=mid, conversation__org_id=user.org_id).first()
    if not msg: raise DomainError("Message not found.", code="NOT_FOUND", status=404)
    m = Member.objects.filter(conversation_id=msg.conversation_id, user=user, left_at__isnull=True).first()
    if not m or msg.pk <= m.history_from or msg.deleted_at or msg.kind == "system": raise DomainError("Message not found.", code="NOT_FOUND", status=404)
    return msg, m


@transaction.atomic
def forward(user, mid, conv_ids):
    """Copy a message (text or file) into other chats you are in; marked "Forwarded"."""
    from django.core.files.base import ContentFile
    src, _ = _visible_message(user, mid)
    if src.kind == "call": raise DomainError("A meeting cannot be forwarded; start one in that chat.")
    targets = list(dict.fromkeys(str(c) for c in conv_ids))[:10]
    if not targets: raise DomainError("Choose a chat.", field_errors={"conversationIds": ["Required"]})
    out = []
    for cid in targets:
        me = membership(user, cid, lock=True)
        conv = me.conversation
        if conv.announce and me.role != "admin": raise Forbidden(f"Only admins post in {conv.title}.")
        msg = Message(conversation=conv, sender=user, kind=src.kind if src.kind != "voice" else "file", body=src.body, forwarded=True, mentions=[])
        if src.file:
            msg.file_name, msg.file_size, msg.file_type, msg.duration = src.file_name, src.file_size, src.file_type, src.duration
            msg.kind = src.kind
            with src.file.open("rb") as fh:
                msg.file.save(f"{conv.org_id}/{uuid.uuid4()}{Path(src.file.name).suffix}", ContentFile(fh.read()), save=False)
        msg.change_seq = next_seq()
        msg.save()
        conv.last_message_at = msg.created_at
        touch(conv, "last_message_at")
        me.last_read_id = msg.pk; touch(me, "last_read_id")
        transaction.on_commit(lambda pk=msg.pk: notify(pk))
        out.append(msg)
    return out


@transaction.atomic
def pin(user, conv_id, mid=None):
    me = membership(user, conv_id, lock=True)
    conv = me.conversation
    if conv.kind == "group" and me.role != "admin": raise Forbidden("Only group admins pin messages.")
    msg = None
    if mid:
        msg, _ = _visible_message(user, mid)
        if msg.conversation_id != conv.pk: raise DomainError("That message is not in this chat.")
    conv.pinned_message = msg
    touch(conv, "pinned_message")
    system(conv, user, f"{name(user)} {'pinned a message' if msg else 'unpinned the message'}")
    return conv


def star(user, mid, on=True):
    msg, _ = _visible_message(user, mid)
    if on: Star.objects.get_or_create(message=msg, user=user)
    else: Star.objects.filter(message=msg, user=user).delete()
    return msg


def starred(user):
    rows = Star.objects.filter(user=user, message__deleted_at__isnull=True, message__conversation__members__user=user,
                               message__conversation__members__left_at__isnull=True).select_related("message", "message__sender", "message__conversation").order_by("-created_at")[:200]
    return [s.message for s in rows]


def read_info(user, mid):
    """Who has read / not read your message (sender only, like WhatsApp message info)."""
    msg, _ = _visible_message(user, mid)
    if msg.sender_id != user.pk: raise Forbidden("Only the sender sees message info.")
    rows = Member.objects.filter(conversation_id=msg.conversation_id, left_at__isnull=True, history_from__lt=msg.pk).exclude(user=user).select_related("user")
    return {"read": [name(m.user) for m in rows if m.last_read_id >= msg.pk], "notRead": [name(m.user) for m in rows if m.last_read_id < msg.pk]}


def files(user, conv_id):
    me = membership(user, conv_id)
    return list(me.conversation.messages.filter(id__gt=me.history_from, deleted_at__isnull=True, kind__in=["file", "voice"]).select_related("sender").order_by("-id")[:300])


def project_people(project):
    from iam.models import RoleAssignment
    q = RoleAssignment.objects.filter(RoleAssignment.active_q(), entity_id=project.entity_id).filter(Q(all_projects=True) | Q(projects=project))
    from iam.models import User
    return User.objects.filter(pk__in=q.values("user_id"), is_active=True, party_id__isnull=True, org_id=project.org_id)


@transaction.atomic
def project_group(user, project_id):
    """One team group per project: everyone with access to the project joins; opening it again adds new people."""
    from core.models import Project
    require_staff(user)
    p = Project.objects.filter(pk=project_id, org_id=user.org_id).first()
    if not p: raise DomainError("Project not found.", code="NOT_FOUND", status=404)
    people = list(project_people(p))
    if user.pk not in {u.pk for u in people} and not user.is_superuser:
        from iam.authz import Authz
        if not (Authz(user).roles() & {"SUPER_ADMIN", "ORG_ADMIN"}): raise Forbidden("You are not on this project.")
    conv = Conversation.objects.select_for_update().filter(org_id=user.org_id, kind="group", project=p).first()
    created = conv is None
    if created:
        conv = Conversation.objects.create(org_id=user.org_id, kind="group", title=f"{p.code} · {p.name}"[:80], description="Project team", created_by=user, project=p,
                                           change_seq=next_seq())
        Member.objects.create(conversation=conv, user=user, role="admin", change_seq=next_seq())
        system(conv, user, f"{name(user)} created the project group")
    have = {m.user_id: m for m in conv.members.all()}
    added = []
    for u in people:
        m = have.get(u.pk)
        if m and not m.left_at: continue
        if m:
            m.left_at, m.history_from = None, conv.messages.aggregate(x=Max("id"))["x"] or 0
            touch(m, "left_at", "history_from")
        else:
            Member.objects.create(conversation=conv, user=u, history_from=0 if created else (conv.messages.aggregate(x=Max("id"))["x"] or 0), change_seq=next_seq())
        added.append(name(u))
    if added and not created: system(conv, user, f"Added from project access: {', '.join(added[:10])}{' …' if len(added) > 10 else ''}")
    return conv, len(added)


def set_announce(user, conv_id, on):
    me = membership(user, conv_id, lock=True)
    if me.conversation.kind != "group" or me.role != "admin": raise Forbidden("Only group admins change this.")
    conv = me.conversation
    conv.announce = bool(on)
    touch(conv, "announce")
    system(conv, user, f"{name(user)} {'made this an announcement group — only admins post' if on else 'let everyone post again'}")
    return conv


# ---------- meetings from a chat (video / audio / screen sharing) ----------

def live_call(conv):
    return (conv.messages.filter(kind="call", meeting__cancelled_at__isnull=True, meeting__end__gt=timezone.now())
            .select_related("meeting").order_by("-id").first())


@transaction.atomic
def start_call(user, conv_id):
    """One running meeting per chat: a second press joins the one already on. Members get a bell; the meeting
    is also on everyone's calendar (Jitsi room: camera, mic, screen sharing)."""
    from meetings import services as meet
    me = membership(user, conv_id, lock=True)
    conv = me.conversation
    if conv.announce and me.role != "admin": raise Forbidden("Only group admins start meetings in this announcement group.")
    running = live_call(conv)
    if running: return running, False
    others = list(conv.members.filter(left_at__isnull=True, user__is_active=True, user__party_id__isnull=True)
                  .exclude(user=user).values_list("user_id", flat=True)[:meet.MAX_ATTENDEES])
    title = conv.title if conv.kind == "group" and conv.title else f"Call · {name(user)}"
    e = meet.meet_now(user, {"title": title, "minutes": 60, "attendeeIds": [str(x) for x in others]})
    msg = Message.objects.create(conversation=conv, sender=user, kind="call", body=f"{name(user)} started a meeting", meeting=e,
                                 change_seq=next_seq())
    conv.last_message_at = msg.created_at
    touch(conv, "last_message_at")
    me.last_read_id = msg.pk; touch(me, "last_read_id")
    transaction.on_commit(lambda: notify(msg.pk))
    return msg, True


def join_call(user, message_id):
    from meetings import services as meet
    msg, _ = _visible_message(user, message_id)
    if msg.kind != "call" or not msg.meeting_id or msg.meeting.cancelled_at:
        raise DomainError("This meeting is not available.", code="NOT_FOUND", status=404)
    if msg.meeting.end <= timezone.now(): raise DomainError("This meeting has ended.", code="MEETING_ENDED", status=409)
    return meet.join_url(msg.meeting, user)


@transaction.atomic
def end_call(user, message_id):
    msg, _ = _visible_message(user, message_id)
    if msg.kind != "call" or not msg.meeting_id: raise DomainError("This meeting is not available.", code="NOT_FOUND", status=404)
    e = msg.meeting
    if e.organizer_id != user.pk: raise Forbidden("Only the person who started the meeting can end it.")
    now = timezone.now()
    if e.end > now:
        e.end = max(now, e.start); e.save(update_fields=["end"])
    msg.change_seq = next_seq(); msg.save(update_fields=["change_seq"])
    return msg
