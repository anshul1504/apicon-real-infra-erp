"""Calendar API (staff only; each person sees events they organise or are invited to).

GET  /calendar/events?start=&end=&tasks=1        occurrences in the range (+ my work tasks and to-dos with a due date)
POST /calendar/events                            {title, start, end, allDay?, attendeeIds[], online?, location?, description?, repeat?, repeatUntil?,
                                                  reminder?, projectId?, color?}
GET  /calendar/events/{id}                       detail with invitees and answers, join link
PATCH /calendar/events/{id}                      organiser; {expectedVersion, …same fields}
POST /calendar/events/{id}/cancel                organiser; {occurrence?: "YYYY-MM-DD"} cancels one day of a repeating event
POST /calendar/events/{id}/respond               {response: yes|maybe|no, note?}
GET  /calendar/events/{id}/ics                   add to phone / Outlook / Google calendar
GET  /calendar/busy?userIds=a,b&start=&end=      busy times of colleagues (times only)
POST /calendar/meet-now                          {title?, attendeeIds[], minutes?} instant online meeting
GET  /calendar/people?q=                         colleagues to invite
"""
import datetime as dt

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.services import DomainError

from . import services as svc
from .models import Attendee, Event

MAX_RANGE = dt.timedelta(days=62)


def _dt(v, field, required=True):
    if v in (None, ""):
        if required: raise DomainError("Choose the date and time.", field_errors={field: ["Required"]})
        return None
    t = parse_datetime(str(v))
    if t is None:
        d = parse_date(str(v))
        if d: t = dt.datetime.combine(d, dt.time(0))
    if t is None: raise DomainError("Invalid date.", field_errors={field: ["Invalid date"]})
    if timezone.is_naive(t):
        from zoneinfo import ZoneInfo
        from django.conf import settings
        t = t.replace(tzinfo=ZoneInfo(settings.DISPLAY_TIME_ZONE))
    return t


def _person(u):
    return {"id": str(u.pk), "name": svc.name(u), "jobTitle": getattr(u, "job_title", "") or "", "hasAvatar": bool(getattr(u, "avatar", None)), "version": getattr(u, "version", 1)}


def _input(d):
    out = {k: d[k] for k in ("title", "allDay", "online", "location", "description", "repeat", "reminder", "projectId", "color", "attendeeIds", "expectedVersion") if k in d}
    if "start" in d: out["start"] = _dt(d.get("start"), "start")
    if "end" in d: out["end"] = _dt(d.get("end"), "end", required=False)
    if "repeatUntil" in d:
        out["repeatUntil"] = parse_date(str(d["repeatUntil"])) if d.get("repeatUntil") else None
    return out


def _mine(e, user):
    if e.organizer_id == user.pk: return "organizer"
    a = next((a for a in e.attendees.all() if a.user_id == user.pk), None)
    return a.response if a else None


def occ_out(e, s, t, user):
    return {"id": str(e.pk), "kind": "event", "key": f"{e.pk}:{s.isoformat()}", "title": e.title, "start": s, "end": t, "allDay": e.all_day,
            "online": e.online, "location": e.location, "repeat": e.repeat, "color": e.color, "organizer": svc.name(e.organizer),
            "mine": _mine(e, user), "people": len(e.attendees.all()) + 1, "occurrence": svc.ist(s).date().isoformat()}


def detail_out(e, user):
    invites = sorted(e.attendees.all(), key=lambda a: ["yes", "maybe", "pending", "no"].index(a.response))
    me = _mine(e, user)
    return {"id": str(e.pk), "title": e.title, "description": e.description, "location": e.location, "start": e.start, "end": e.end, "allDay": e.all_day,
            "online": e.online, "joinUrl": svc.join_url(e, user) if not e.cancelled_at else "", "shareUrl": svc.share_url(e) if not e.cancelled_at else "", "repeat": e.repeat, "repeatUntil": e.repeat_until,
            "reminder": e.reminder, "color": e.color, "projectId": str(e.project_id) if e.project_id else None,
            "project": f"{e.project.code} · {e.project.name}" if e.project_id else "", "cancelled": bool(e.cancelled_at), "skipDates": e.skip_dates,
            "organizer": _person(e.organizer), "isOrganizer": me == "organizer", "myResponse": me,
            "attendees": [{**_person(a.user), "response": a.response, "note": a.note} for a in invites],
            "counts": {r: sum(1 for a in invites if a.response == r) for r in ("yes", "maybe", "pending", "no")}, "version": e.version}


def _range(q):
    start, end = _dt(q.get("start"), "start"), _dt(q.get("end"), "end")
    if end <= start or end - start > MAX_RANGE: raise DomainError("Choose a range up to two months.", field_errors={"end": ["Invalid range"]})
    return start, end


@api_view(["GET", "POST"])
def events(request):
    u = request.user; svc.require_staff(u)
    if request.method == "POST":
        e = svc.create(u, _input(request.data))
        return Response(detail_out(e, u), status=201)
    start, end = _range(request.query_params)
    qs = svc.in_range(svc.visible(u), start, end).select_related("organizer").prefetch_related("attendees")
    items = []
    for e in qs:
        if e.organizer_id != u.pk and _mine(e, u) == "no" and request.query_params.get("declined") != "1": continue
        items += [occ_out(e, s, t, u) for s, t in svc.occurrences(e, start, end)]
    if request.query_params.get("tasks", "1") == "1":
        from worktasks.models import ACTIVE, TodoItem, WorkTask
        for t in WorkTask.objects.filter(assignee=u, status__in=ACTIVE, due_at__gte=start, due_at__lt=end)[:200]:
            items.append({"id": str(t.pk), "kind": "task", "key": f"task:{t.pk}", "title": t.title, "start": t.due_at, "end": t.due_at, "allDay": False,
                          "link": f"/tasks?id={t.pk}", "overdue": t.due_at < timezone.now()})
        d0, d1 = svc.ist(start).date(), svc.ist(end).date()
        for t in TodoItem.objects.filter(user=u, done=False, due_date__gte=d0, due_date__lt=d1)[:200]:
            items.append({"id": str(t.pk), "kind": "todo", "key": f"todo:{t.pk}", "title": t.text, "start": t.due_date.isoformat(), "end": t.due_date.isoformat(),
                          "allDay": True, "important": t.important, "link": "/tasks?view=todo"})
    if request.query_params.get("occasions", "1") == "1":  # HR-19 birthdays & work anniversaries of active colleagues
        from hr.occasions import calendar_items
        items += calendar_items(u.org_id, svc.ist(start).date(), svc.ist(end).date() + dt.timedelta(days=1))
    if request.query_params.get("policies", "1") == "1":  # POL-02 insurance policy expiry for people who see the register
        from assets.policy_alerts import calendar_items as policy_items
        items += policy_items(u, svc.ist(start).date(), svc.ist(end).date() + dt.timedelta(days=1))
    if request.query_params.get("due", "1") == "1":  # CAL-02 every due / expiry date the user's role may see
        from core.calendar_due import items as due_items
        items += due_items(u, svc.ist(start).date(), svc.ist(end).date() + dt.timedelta(days=1))
    items.sort(key=lambda x: (str(x["start"]) if isinstance(x["start"], str) else x["start"].isoformat()))
    return Response({"items": items})


@api_view(["GET", "PATCH"])
def event(request, pk):
    u = request.user; e = svc.get(u, pk)
    if request.method == "PATCH":
        e = svc.update(u, e, _input(request.data))
        e = Event.objects.get(pk=e.pk)
    e = Event.objects.select_related("organizer", "project").prefetch_related("attendees__user").get(pk=e.pk)
    return Response(detail_out(e, u))


@api_view(["POST"])
def cancel(request, pk):
    u = request.user; e = svc.get(u, pk)
    svc.cancel(u, e, request.data.get("occurrence"))
    return Response({"ok": True})


@api_view(["POST"])
def respond(request, pk):
    u = request.user; e = svc.get(u, pk)
    a = svc.respond(u, e, str(request.data.get("response") or ""), request.data.get("note") or "")
    return Response({"response": a.response})


def _ics_text(v):
    return str(v or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


@api_view(["GET"])
def ics(request, pk):
    u = request.user; e = svc.get(u, pk)
    f = lambda t: t.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rule = {"daily": "FREQ=DAILY", "weekdays": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", "weekly": "FREQ=WEEKLY", "monthly": "FREQ=MONTHLY"}.get(e.repeat)
    if rule and e.repeat_until: rule += f";UNTIL={e.repeat_until.strftime('%Y%m%d')}T235959Z"
    url = svc.join_url(e)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Apicon//BridgeLink//EN", "METHOD:PUBLISH", "BEGIN:VEVENT", f"UID:{e.pk}@bridgelink",
             f"DTSTAMP:{f(timezone.now())}", f"SEQUENCE:{e.version}"]
    if e.all_day:
        lines += [f"DTSTART;VALUE=DATE:{svc.ist(e.start):%Y%m%d}", f"DTEND;VALUE=DATE:{svc.ist(e.end):%Y%m%d}"]
    else:
        lines += [f"DTSTART:{f(e.start)}", f"DTEND:{f(e.end)}"]
    if rule: lines.append(f"RRULE:{rule}")
    lines += [f"SUMMARY:{_ics_text(e.title)}", f"DESCRIPTION:{_ics_text((e.description + (chr(10) * 2 if e.description else '') + ('Join: ' + url if url else '')).strip())}",
              f"LOCATION:{_ics_text(url or e.location)}", f"STATUS:{'CANCELLED' if e.cancelled_at else 'CONFIRMED'}"]
    if e.reminder: lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_text(e.title)}", f"TRIGGER:-PT{e.reminder}M", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    r = HttpResponse("\r\n".join(lines) + "\r\n", content_type="text/calendar; charset=utf-8")
    r["Content-Disposition"] = 'attachment; filename="meeting.ics"'
    return r


@api_view(["GET"])
def busy(request):
    u = request.user
    start, end = _range(request.query_params)
    ids = [x for x in (request.query_params.get("userIds") or "").split(",") if x]
    import uuid
    try: exclude = uuid.UUID(request.query_params["exclude"]) if request.query_params.get("exclude") else None
    except ValueError: exclude = None
    try: ids = [str(uuid.UUID(x)) for x in ids]
    except ValueError: raise DomainError("Invalid people.", field_errors={"userIds": ["Invalid"]})
    return Response({"busy": svc.busy(u, ids, start, end, exclude=exclude)})


@api_view(["POST"])
def meet_now(request):
    u = request.user; svc.require_staff(u)
    e = svc.meet_now(u, request.data)
    e = Event.objects.select_related("organizer", "project").prefetch_related("attendees__user").get(pk=e.pk)
    return Response(detail_out(e, u), status=201)


@api_view(["GET"])
def people(request):
    u = request.user; svc.require_staff(u)
    from iam.models import User
    qs = User.objects.filter(org_id=u.org_id, is_active=True, party_id__isnull=True).exclude(pk=u.pk)
    for t in (request.query_params.get("q") or "").split()[:4]:
        qs = qs.filter(Q(first_name__icontains=t) | Q(last_name__icontains=t) | Q(username__icontains=t) | Q(job_title__icontains=t) | Q(email__icontains=t))
    return Response({"items": [_person(p) for p in qs.order_by("first_name", "last_name")[:80]]})
