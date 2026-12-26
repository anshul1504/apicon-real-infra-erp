"""Calendar rules: who sees an event, repeats, invitations, conflicts, reminders and the Jitsi meeting room."""
import calendar
import datetime as dt
import secrets
from urllib.parse import quote

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.services import DomainError, Forbidden, StaleVersion
from iam.models import User

from .models import Attendee, Event

MAX_ATTENDEES = 100
MAX_LENGTH = dt.timedelta(days=14)
MAX_OCCURRENCES = 800
REMINDERS = (0, 5, 10, 15, 30, 60, 1440)


def is_internal(u):
    return bool(u and u.is_active and not u.party_id)


def require_staff(u):
    if not is_internal(u): raise Forbidden("The calendar is for Apicon staff.")


def name(u):
    return (u.get_full_name() or u.username) if u else ""


def ist(t):
    from notify.services import ist as _ist
    return _ist(t)


def jaas_ready():
    return all(getattr(settings, k, "") for k in ("JAAS_APP_ID", "JAAS_KEY_ID", "JAAS_PRIVATE_KEY"))


def jaas_token(e, user, room, guest=False):
    """8x8 JaaS (hosted Jitsi) moderator token: staff join straight in — no sign-in, no 'waiting for moderator', no 5-minute embed cut."""
    import jwt
    now = timezone.now()
    exp = max(e.end, now) + dt.timedelta(hours=3)
    claims = {"aud": "jitsi", "iss": "chat", "sub": settings.JAAS_APP_ID, "room": room, "nbf": int((now - dt.timedelta(minutes=10)).timestamp()),
              "exp": int(exp.timestamp()),
              "context": {"user": ({"id": f"guest-{e.pk}", "name": "Guest", "moderator": "false"} if guest else
                                   {"id": str(user.pk), "name": name(user), "email": user.email or "", "moderator": "true"}),
                          "features": {"livestreaming": "false", "recording": "false", "transcription": "false", "outbound-call": "false"}}}
    key = settings.JAAS_PRIVATE_KEY.replace("\\n", "\n")
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": settings.JAAS_KEY_ID, "typ": "JWT"})


def share_url(e):
    """Link to send to others (never carries the viewer's own moderator token)."""
    return join_url(e).split("#")[0]


def join_url(e, user=None):
    if not e.online or not e.room: return ""
    room = f"BridgeLink-{e.room}"
    if jaas_ready():  # staff: own moderator token; anyone else (candidate, client, shared link): guest token until 3 h after the end
        staff = bool(user and is_internal(user))
        url = f"https://8x8.vc/{settings.JAAS_APP_ID}/{room}?jwt={jaas_token(e, user, room, guest=not staff)}"
        return url + f"#config.subject=%22{quote(e.title[:80])}%22" + ("&config.prejoinConfig.enabled=false" if staff else "")
    base = getattr(settings, "JITSI_URL", "https://meet.jit.si").rstrip("/")
    url = f"{base}/{room}"
    if user: url += f"#userInfo.displayName=%22{quote(name(user))}%22&config.subject=%22{quote(e.title[:80])}%22"
    return url


def visible(user):
    """Events a person can see: ones they organise or are invited to (the calendar is personal, also for admins)."""
    return Event.objects.filter(org_id=user.org_id).filter(Q(organizer=user) | Q(attendees__user=user)).distinct()


def get(user, pk):
    require_staff(user)
    e = visible(user).filter(pk=pk).first()
    if not e: raise DomainError("Event not found.", code="NOT_FOUND", status=404)
    return e


# ---------------------------------------------------------------- repeats

def _add_month(d, n=1):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def occurrences(e, start, end):
    """(start, end) of each occurrence that overlaps [start, end). Repeats follow India wall-clock time."""
    length = e.end - e.start
    if e.repeat == Event.Repeat.NONE:
        return [(e.start, e.end)] if e.start < end and e.end > start else []
    first, out, i = ist(e.start), [], 0
    until = e.repeat_until
    skip = set(e.skip_dates or [])
    cur, n = first, 0
    # jump close to the window for long-running daily / weekly series
    if e.repeat in ("daily", "weekly") and start - length > e.start:
        step = 1 if e.repeat == "daily" else 7
        k = max(0, (ist(start - length).date() - first.date()).days // step - 1)
        cur = first + dt.timedelta(days=k * step)
    while i < MAX_OCCURRENCES:
        i += 1
        if until and cur.date() > until: break
        if cur >= end: break
        ok = not (e.repeat == "weekdays" and cur.weekday() >= 5)
        if ok and cur.date().isoformat() not in skip and cur + length > start:
            out.append((cur, cur + length))
        if e.repeat == "monthly":
            n += 1; cur = _add_month(first, n)
        else:
            cur = cur + dt.timedelta(days=7 if e.repeat == "weekly" else 1)
    return out


def in_range(qs, start, end):
    """Events (any repeat) that may have an occurrence in [start, end)."""
    return qs.filter(cancelled_at__isnull=True).filter(
        Q(repeat="none", start__lt=end, end__gt=start) |
        (~Q(repeat="none") & Q(start__lt=end) & (Q(repeat_until__isnull=True) | Q(repeat_until__gte=(start - dt.timedelta(days=1)).date()))))


# ---------------------------------------------------------------- busy / conflicts

def busy(user, user_ids, start, end, exclude=None):
    """Busy blocks per person (only times, never titles of other people's events)."""
    require_staff(user)
    ids = [str(x) for x in user_ids][:50]
    people = User.objects.filter(org_id=user.org_id, pk__in=ids, is_active=True, party_id__isnull=True)
    out = {}
    for p in people:
        qs = in_range(Event.objects.filter(org_id=user.org_id).filter(Q(organizer=p) | Q(attendees__user=p, attendees__response__in=["pending", "yes", "maybe"])).distinct(), start, end)
        if exclude: qs = qs.exclude(pk=exclude)
        blocks = []
        for e in qs:
            if e.all_day: continue
            for s, t in occurrences(e, start, end):
                blocks.append({"start": s, "end": t})
        out[str(p.pk)] = sorted(blocks, key=lambda b: b["start"])
    return out


# ---------------------------------------------------------------- create / change

def _people(user, ids):
    ids = list(dict.fromkeys(str(x) for x in (ids or [])))
    if len(ids) > MAX_ATTENDEES: raise DomainError(f"Invite up to {MAX_ATTENDEES} people.", field_errors={"attendeeIds": ["Too many"]})
    rows = list(User.objects.filter(org_id=user.org_id, pk__in=ids, is_active=True, party_id__isnull=True).exclude(pk=user.pk))
    if len(rows) != len([i for i in ids if i != str(user.pk)]):
        raise DomainError("Some people could not be invited.", field_errors={"attendeeIds": ["Only active Apicon staff can be invited"]})
    return rows


def _clean(user, data, e=None):
    title = " ".join(str(data.get("title", e.title if e else "") or "").split())[:200]
    if not title: raise DomainError("Give the event a title.", field_errors={"title": ["Required"]})
    start, end = data.get("start", e.start if e else None), data.get("end", e.end if e else None)
    if not start: raise DomainError("Choose the date and time.", field_errors={"start": ["Required"]})
    all_day = bool(data.get("allDay", e.all_day if e else False))
    if all_day:
        s = ist(start).replace(hour=0, minute=0, second=0, microsecond=0)  # whole days in India time; end date is inclusive
        last = max(ist(end or start).date(), s.date())
        start, end = s, s + dt.timedelta(days=(last - s.date()).days + 1)
    if not end: end = start + dt.timedelta(hours=1)
    if end <= start: raise DomainError("The end must be after the start.", field_errors={"end": ["Before start"]})
    if end - start > MAX_LENGTH: raise DomainError("An event can last up to 14 days.", field_errors={"end": ["Too long"]})
    repeat = data.get("repeat", e.repeat if e else "none") or "none"
    if repeat not in Event.Repeat.values: raise DomainError("Choose how it repeats.", field_errors={"repeat": ["Invalid"]})
    until = data.get("repeatUntil", e.repeat_until if e else None) if repeat != "none" else None
    if until and until < ist(start).date(): raise DomainError("Repeat until must be after the first day.", field_errors={"repeatUntil": ["Before start"]})
    if repeat != "none" and end - start > dt.timedelta(days=1): raise DomainError("Only events shorter than a day can repeat.", field_errors={"repeat": ["Too long"]})
    reminder = int(data.get("reminder", e.reminder if e else 15) or 0)
    if reminder not in REMINDERS: raise DomainError("Choose a reminder time.", field_errors={"reminder": ["Invalid"]})
    project = data.get("projectId", e.project_id if e else None) or None
    if project:
        from core.models import Project
        if not Project.objects.filter(pk=project, org_id=user.org_id).exists():
            raise DomainError("Project not found.", field_errors={"projectId": ["Not found"]})
    color = str(data.get("color", e.color if e else "") or "")[:9]
    if color and not (color.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in color[1:]) and len(color) in (4, 7)):
        raise DomainError("Invalid colour.", field_errors={"color": ["Invalid"]})
    return {"title": title, "start": start, "end": end, "all_day": all_day, "repeat": repeat, "repeat_until": until, "reminder": reminder,
            "project_id": project, "color": color,
            "description": str(data.get("description", e.description if e else "") or "")[:4000],
            "location": " ".join(str(data.get("location", e.location if e else "") or "").split())[:200],
            "online": bool(data.get("online", e.online if e else False))}


def _when(e):
    s = ist(e.start)
    return s.strftime("%a %d %b") + ("" if e.all_day else s.strftime(", %I:%M %p").replace(" 0", " "))


def _notify(users, e, key, title, body):
    from notify.services import _add
    for u in users:
        _add(u, f"meet:{e.pk}:{key}:{u.pk}", "meeting", title, body, f"/calendar?e={e.pk}")


@transaction.atomic
def create(user, data):
    require_staff(user)
    v = _clean(user, data)
    people = _people(user, data.get("attendeeIds"))
    e = Event.objects.create(org_id=user.org_id, organizer=user, **v, room=secrets.token_hex(10) if v["online"] else "")
    Attendee.objects.bulk_create([Attendee(event=e, user=p) for p in people])
    _notify(people, e, "invite", f"{name(user)} invited you: {e.title}", _when(e) + (" · Online meeting" if e.online else (f" · {e.location}" if e.location else "")))
    return e


@transaction.atomic
def update(user, e, data):
    e = Event.objects.select_for_update().get(pk=e.pk)
    if e.organizer_id != user.pk: raise Forbidden("Only the organiser can change this event.")
    if e.cancelled_at: raise DomainError("This event was cancelled.", code="CANCELLED")
    exp = data.get("expectedVersion")
    if exp is not None and int(exp) != e.version: raise StaleVersion("Someone changed this event. Reload and try again.")
    old_when = (e.start, e.end, e.repeat, e.all_day)
    v = _clean(user, data, e)
    for k, val in v.items(): setattr(e, k, val)
    if e.online and not e.room: e.room = secrets.token_hex(10)
    e.version += 1
    e.save()
    moved = old_when != (e.start, e.end, e.repeat, e.all_day)
    before = set(e.attendees.values_list("user_id", flat=True))
    if "attendeeIds" in data:
        people = _people(user, data.get("attendeeIds"))
        now_ids = {p.pk for p in people}
        removed = list(User.objects.filter(pk__in=before - now_ids))
        e.attendees.filter(user_id__in=before - now_ids).delete()
        added = [p for p in people if p.pk not in before]
        Attendee.objects.bulk_create([Attendee(event=e, user=p) for p in added])
        _notify(added, e, f"invite{e.version}", f"{name(user)} invited you: {e.title}", _when(e))
        _notify(removed, e, f"removed{e.version}", f"Removed from: {e.title}", f"{name(user)} removed you from this event")
        before &= now_ids
    if moved:
        e.attendees.filter(user_id__in=before).exclude(response="no").update(response="pending", responded_at=None)  # new time: ask again
        stay = list(User.objects.filter(pk__in=before))
        _notify(stay, e, f"moved{e.version}", f"Time changed: {e.title}", f"Now {_when(e)} · please answer again")
    return e


@transaction.atomic
def cancel(user, e, occurrence=None):
    e = Event.objects.select_for_update().get(pk=e.pk)
    if e.organizer_id != user.pk: raise Forbidden("Only the organiser can cancel this event.")
    if e.cancelled_at: return e
    people = list(User.objects.filter(event_invites__event=e))
    if occurrence and e.repeat != "none":
        day = str(occurrence)[:10]
        try: dt.date.fromisoformat(day)
        except ValueError: raise DomainError("Choose the day to cancel.", field_errors={"occurrence": ["Invalid"]})
        if day not in e.skip_dates: e.skip_dates = [*e.skip_dates, day][-500:]
        e.version += 1; e.save(update_fields=["skip_dates", "version", "updated_at"])
        _notify(people, e, f"skip{day}", f"Cancelled on {dt.date.fromisoformat(day).strftime('%a %d %b')}: {e.title}", f"{name(user)} cancelled this day only")
        return e
    e.cancelled_at = timezone.now(); e.version += 1
    e.save(update_fields=["cancelled_at", "version", "updated_at"])
    _notify(people, e, "cancel", f"Cancelled: {e.title}", f"{name(user)} cancelled the event on {_when(e)}")
    return e


@transaction.atomic
def respond(user, e, response, note=""):
    if response not in ("yes", "maybe", "no"): raise DomainError("Answer yes, maybe or no.", field_errors={"response": ["Invalid"]})
    a = Attendee.objects.select_for_update().filter(event=e, user=user).first()
    if not a: raise DomainError("You are the organiser of this event." if e.organizer_id == user.pk else "You are not invited.", code="NOT_INVITED")
    if e.cancelled_at: raise DomainError("This event was cancelled.", code="CANCELLED")
    changed = a.response != response
    a.response, a.responded_at, a.note = response, timezone.now(), str(note or "")[:200]
    a.save()
    if changed and response in ("no", "maybe"):
        word = "can't attend" if response == "no" else "might attend"
        _notify([e.organizer], e, f"rsvp{a.pk}{response}{e.version}", f"{name(user)} {word}: {e.title}", a.note or _when(e))
    return a


def meet_now(user, data):
    """Instant online meeting: starts now, 30 minutes, invites whoever is chosen."""
    now = timezone.now().replace(second=0, microsecond=0)
    return create(user, {"title": data.get("title") or f"Meeting with {name(user)}", "start": now, "end": now + dt.timedelta(minutes=int(data.get("minutes") or 30)),
                         "online": True, "attendeeIds": data.get("attendeeIds") or [], "reminder": 0})


# ---------------------------------------------------------------- reminders (Celery, every minute)

def send_reminders(now=None):
    from notify.services import _add
    now = (now or timezone.now()).replace(second=0, microsecond=0)
    horizon = now + dt.timedelta(minutes=max(REMINDERS) + 1)
    made = 0
    for e in in_range(Event.objects.filter(reminder__gt=0), now, horizon).select_related("organizer"):
        for s, _ in occurrences(e, now, horizon):
            if not (now <= s <= now + dt.timedelta(minutes=e.reminder)): continue
            who = [e.organizer] + list(User.objects.filter(event_invites__event=e).exclude(event_invites__response="no").filter(event_invites__event=e))
            for u in {u.pk: u for u in who}.values():
                if not u.is_active: continue
                mins = max(1, round((s - now).total_seconds() / 60))
                lead = "now" if mins <= 1 else f"in {mins} min" if mins < 60 else f"in {round(mins / 60)} h" if mins < 1440 else "tomorrow"
                if _add(u, f"meet:{e.pk}:rem:{s.isoformat()}:{u.pk}", "meeting", f"Starts {lead}: {e.title}",
                        ("Online meeting — open to join" if e.online else e.location or _when(e)), f"/calendar?e={e.pk}", "warning"):
                    made += 1
    return made


# ---------- CAL-03: holidays, team leave, minutes, feed ----------

def _my_entities(user):
    from iam.authz import Authz
    from hr.models import Employee
    ids = {g.entity_id for g in Authz(user).grantables if g.entity_id}
    ids |= set(Employee.objects.filter(user=user).values_list("entity_id", flat=True))
    return ids


def holiday_items(user, d0, d1):
    from hr.time_models import Holiday
    rows = Holiday.objects.filter(org_id=user.org_id, entity_id__in=_my_entities(user), date__gte=d0, date__lt=d1).select_related("project", "entity").order_by("date")[:300]
    seen, out = set(), []
    for h in rows:
        k = (h.date, h.name.strip().lower())
        if k in seen: continue
        seen.add(k)
        out.append({"id": str(h.pk), "kind": "holiday", "key": f"hol:{h.pk}", "title": h.name, "start": h.date.isoformat(), "end": h.date.isoformat(), "allDay": True,
                    "label": h.project.code if h.project_id else "Holiday"})
    return out


def leave_items(user, d0, d1):
    """Approved leave of me, my team (reporting chain) and, for HR / management, everyone in their companies."""
    from iam.authz import Authz
    from hr.models import Employee
    from hr.time_models import LeaveRequest
    from hr.workreport_api import team_ids, view_entities
    ids = team_ids(user) | set(Employee.objects.filter(user=user).values_list("pk", flat=True))
    q = Q(employee_id__in=ids)
    ents = view_entities(Authz(user))
    if ents: q |= Q(employee__entity_id__in=ents)
    rows = LeaveRequest.objects.filter(q, employee__org_id=user.org_id, status="approved", from_date__lt=d1, to_date__gte=d0).select_related("employee", "leave_type")[:400]
    out = []
    for r in rows:
        last = r.to_date
        out.append({"id": str(r.pk), "kind": "leave", "key": f"leave:{r.pk}", "title": f"{r.employee.name} · {r.leave_type.code}",
                    "start": r.from_date.isoformat(), "end": (last + dt.timedelta(days=1)).isoformat(), "allDay": True,
                    "label": r.leave_type.name, "mine": "self" if r.employee.user_id == user.pk else None})
    return out


def can_minutes(user, e):
    return e.organizer_id == user.pk or e.attendees.filter(user=user).exclude(response="no").exists()


@transaction.atomic
def save_minutes(user, e, text, send=False):
    if e.cancelled_at: raise DomainError("This meeting was cancelled.")
    if not can_minutes(user, e): raise Forbidden("Only the organiser and people in the meeting write minutes.")
    e.minutes = (text or "").strip()[:8000]
    e.minutes_at, e.minutes_by = timezone.now(), user
    e.save(update_fields=["minutes", "minutes_at", "minutes_by", "updated_at"])
    if send and e.minutes:
        people = [e.organizer] + [a.user for a in e.attendees.select_related("user") if a.response != "no"]
        _notify([p for p in people if p.pk != user.pk], e, f"mom:{e.minutes_at:%Y%m%d%H%M}", f"Minutes: {e.title}", f"{name(user)} shared the minutes of {_when(e)}")
    return e


def action_items(e):
    from worktasks.models import WorkTask
    return list(WorkTask.objects.filter(org_id=e.org_id, source="meeting", source_ref=str(e.pk)).select_related("assignee").order_by("created_at")[:100])


def feed_rotate(user):
    import hashlib
    from .models import FeedToken
    tok = secrets.token_urlsafe(32)
    FeedToken.objects.update_or_create(user=user, defaults={"token_hash": hashlib.sha256(tok.encode()).hexdigest(), "last_used_at": None})
    return tok


def feed_user(tok):
    import hashlib
    from .models import FeedToken
    f = FeedToken.objects.select_related("user").filter(token_hash=hashlib.sha256((tok or "").encode()).hexdigest()).first()
    if not f or not f.user.is_active: return None
    FeedToken.objects.filter(pk=f.pk).update(last_used_at=timezone.now())
    return f.user
