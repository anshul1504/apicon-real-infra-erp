"""PL-09 planning & scheduling, PL-10 rescheduling, PL-11 Gantt data.

Dates are computed in *working-day index* space of the schedule's frozen project-calendar version (weekly offs +
holidays). A date that falls on a non-working day rolls forward and the adjustment is recorded on the activity.

  * Links FS / SS / FF / SF with working-day lag; cycles are rejected (SCHEDULE_CYCLE).
  * Forward pass → early dates; backward pass → total float and critical path.
  * Actual dates come only from append-only ProgressEvents (manual / DPR) and are never edited by a revision.
  * The first approved revision is the original baseline (kept forever); each later approval becomes the current plan.
"""
import bisect
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from workflow import engine

from .models import Activity, ActivityLink, ProgressEvent, Schedule, WbsNode
from .project_master import current_calendar

EDITABLE = ('draft', 'returned', 'rejected')
OPEN = ('draft', 'returned', 'in_review')


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def can(authz, obj, action):
    return authz.can(Schedule.RESOURCE, action, obj).allowed


# ---- working-day calendar -------------------------------------------------------------------------------------------
class WorkCal:
    def __init__(self, cal, anchor):
        self.off = set(cal.weekly_off or [])
        self.hol = {h['date'] for h in (cal.holidays or [])}
        start = anchor - timedelta(days=1200)
        self.days = []
        d = start
        while len(self.days) < 6000:
            if self.working(d):
                self.days.append(d)
            d += timedelta(days=1)
        self.base = bisect.bisect_left(self.days, anchor)

    def working(self, d):
        return d.isoweekday() not in self.off and str(d) not in self.hol

    def idx(self, d):
        """Index of the first working day on/after d (relative to the anchor)."""
        i = bisect.bisect_left(self.days, d)
        if i >= len(self.days):
            raise DomainError('Schedule extends beyond the supported calendar horizon', code='CALENDAR_HORIZON')
        return i - self.base

    def date(self, i):
        j = i + self.base
        if j < 0 or j >= len(self.days):
            raise DomainError('Schedule extends beyond the supported calendar horizon', code='CALENDAR_HORIZON')
        return self.days[j]


def span(a):
    return max(a.duration, 1) - 1 if a.duration else 0


def fs_gap(p):
    return 1 if p.duration else 0


# ---- CPM ------------------------------------------------------------------------------------------------------------
def latest_progress(project):
    out = {}
    for e in ProgressEvent.objects.filter(project=project).order_by('activity_key', '-at'):
        out.setdefault(e.activity_key, e)
    return out


def calculate(schedule, persist=True):
    """Forward + backward pass. Raises SCHEDULE_CYCLE on dependency loops."""
    acts = list(schedule.activities.all())
    links = list(schedule.links.all())
    cal = WorkCal(schedule.calendar, schedule.start_date)
    by = {a.pk: a for a in acts}
    preds, succs = defaultdict(list), defaultdict(list)
    for l in links:
        preds[l.successor_id].append(l)
        succs[l.predecessor_id].append(l)
    # topological order (Kahn)
    indeg = {a.pk: len(preds[a.pk]) for a in acts}
    queue = sorted([a for a in acts if indeg[a.pk] == 0], key=lambda a: (a.sort_order, a.key))
    order = []
    while queue:
        a = queue.pop(0)
        order.append(a)
        for l in succs[a.pk]:
            indeg[l.successor_id] -= 1
            if indeg[l.successor_id] == 0:
                queue.append(by[l.successor_id])
    if len(order) != len(acts):
        stuck = sorted(a.key for a in acts if indeg[a.pk] > 0)
        raise DomainError(f'Dependency loop between {", ".join(stuck)}', code='SCHEDULE_CYCLE', status=409)
    progress = latest_progress(schedule.project)
    data_i = cal.idx(schedule.data_date) if schedule.data_date else None
    start_i = 0
    es, ef = {}, {}
    for a in order:
        notes = []
        p = progress.get(a.key)
        a.actual_start, a.actual_finish = (p.actual_start, p.actual_finish) if p else (None, None)
        a.percent_complete = p.percent_complete if p else Decimal('0')
        e = start_i
        driver = 'Project start'
        if a.constraint_start:
            c = cal.idx(a.constraint_start)
            if not cal.working(a.constraint_start):
                notes.append(f'Start-no-earlier-than {a.constraint_start} is a non-working day; moved to {cal.date(c)}')
            if c > e:
                e, driver = c, f'Constraint {a.constraint_start}'
        for l in preds[a.pk]:
            pr = by[l.predecessor_id]
            if l.type == 'FS':
                cand = ef[pr.pk] + fs_gap(pr) + l.lag
            elif l.type == 'SS':
                cand = es[pr.pk] + l.lag
            elif l.type == 'FF':
                cand = ef[pr.pk] + l.lag - span(a)
            else:  # SF
                cand = es[pr.pk] + l.lag - span(a)
            if cand > e:
                e, driver = cand, f'{l.type} {pr.key}{f" {l.lag:+d}d" if l.lag else ""}'
        if a.actual_start:
            e, driver = cal.idx(a.actual_start), 'Actual start'
        elif data_i is not None and e < data_i:
            e, driver = data_i, f'Not started by data date {schedule.data_date}'
        f = e + span(a)
        if a.actual_finish:
            f = max(cal.idx(a.actual_finish), e)
        elif a.actual_start and data_i is not None:
            remaining = round(span(a) * (1 - float(a.percent_complete) / 100))
            f = max(f, data_i + remaining)
        es[a.pk], ef[a.pk] = e, f
        a.start, a.finish = cal.date(e), cal.date(f)
        a.adjustments = notes + [f'Driven by {driver}']
    finish_i = max(ef.values()) if ef else start_i
    ls, lf = {}, {}
    for a in reversed(order):
        l_f = finish_i
        for l in succs[a.pk]:
            s = by[l.successor_id]
            if l.type == 'FS':
                cand = ls[s.pk] - fs_gap(a) - l.lag
            elif l.type == 'SS':
                cand = ls[s.pk] - l.lag + span(a)
            elif l.type == 'FF':
                cand = lf[s.pk] - l.lag
            else:
                cand = lf[s.pk] - l.lag + span(a)
            l_f = min(l_f, cand)
        lf[a.pk], ls[a.pk] = l_f, l_f - span(a)
        a.total_float = ls[a.pk] - es[a.pk]
        a.is_critical = a.total_float <= 0 and not a.actual_finish
    issues = []
    for a in acts:
        if not preds[a.pk] and not a.constraint_start and len(acts) > 1 and a is not order[0]:
            issues.append({'level': 'warning', 'key': a.key, 'text': 'Open start: no predecessor or constraint'})
        if not succs[a.pk] and len(acts) > 1 and ef[a.pk] != finish_i:
            issues.append({'level': 'warning', 'key': a.key, 'text': 'Open end: no successor'})
        if not a.wbs_id:
            issues.append({'level': 'warning', 'key': a.key, 'text': 'Not linked to a WBS node'})
    if persist:
        for a in acts:
            a.save(update_fields=['start', 'finish', 'total_float', 'is_critical', 'adjustments', 'actual_start', 'actual_finish', 'percent_complete'])
        schedule.finish_date = cal.date(finish_i) if acts else None
        schedule.issues = issues
        schedule.calculated_at = timezone.now()
        schedule.save(update_fields=['finish_date', 'issues', 'calculated_at'])
    return acts, issues


# ---- revisions ------------------------------------------------------------------------------------------------------
def current(project):
    return Schedule.objects.filter(project=project, is_current=True).first()


def baseline(project):
    return Schedule.objects.filter(project=project, is_baseline=True).first()


@transaction.atomic
def create_revision(user, authz, project, reason, start_date=None, from_wbs=False):
    project = Project.objects.select_for_update().get(pk=project.pk)
    obj = Schedule(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user, reason=(reason or '').strip())
    if not can(authz, obj, 'create_draft'):
        deny('Not permitted to plan this project')
    if project.status != 'active':
        raise DomainError('Schedules are prepared for active projects', code='PROJECT_NOT_ACTIVE', status=409)
    if not obj.reason:
        raise DomainError('Record the reason for this revision', field_errors={'reason': ['Required']})
    if Schedule.objects.filter(project=project, status__in=OPEN).exists():
        raise DomainError('Continue the open schedule revision', code='SCHEDULE_OPEN', status=409)
    cal = current_calendar(project)
    if not cal:
        raise DomainError('Define the project calendar first', code='NO_CALENDAR', status=409)
    src = current(project)
    last_no = Schedule.objects.filter(project=project).aggregate(m=Max('revision_no'))['m']
    obj.revision_no = 0 if last_no is None else last_no + 1
    obj.source = src
    obj.calendar = cal
    obj.start_date = start_date or (src.start_date if src else project.start_date) or business_date()
    obj.data_date = business_date() if src else None
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    obj.save()
    if src:
        mapping = {}
        for a in src.activities.all():
            old = a.pk
            a.id = uuid.uuid4()
            a._state.adding = True
            a.schedule = obj
            a.save()
            mapping[old] = a
        for l in src.links.all():
            ActivityLink.objects.create(schedule=obj, predecessor=mapping[l.predecessor_id], successor=mapping[l.successor_id], type=l.type, lag=l.lag)
    elif from_wbs:
        leaves = [n for n in WbsNode.objects.filter(project=project, is_active=True) if not n.children.filter(is_active=True).exists()]
        for i, n in enumerate(sorted(leaves, key=lambda n: n.code), start=1):
            Activity.objects.create(schedule=obj, key=f'A{i * 10:03d}', name=n.name[:200], wbs=n, duration=5, sort_order=i * 10)
    calculate(obj)
    audit('schedule.create', obj, actor=user, reason=obj.reason, data={'revision': obj.revision_no, 'source': src.document_no if src else None})
    return obj


def editable(user, authz, schedule):
    obj = Schedule.objects.select_for_update().get(pk=schedule.pk)
    if obj.status not in EDITABLE:
        raise DomainError('Only a draft or returned revision can be edited', code='NOT_EDITABLE', status=409)
    if not can(authz, obj, 'edit_draft'):
        deny()
    return obj


def touch(obj, user):
    obj.version += 1
    obj.updated_by = user
    obj.save(update_fields=['version', 'updated_by', 'updated_at'])


@transaction.atomic
def update_schedule(user, authz, schedule, version, data):
    obj = editable(user, authz, schedule)
    check_version(obj, version)
    for k in ('reason', 'start_date', 'data_date'):
        if k in data:
            setattr(obj, k, data[k])
    if data.get('use_latest_calendar'):
        obj.calendar = current_calendar(obj.project)
    if obj.data_date and obj.data_date > business_date():
        raise DomainError('Data date cannot be in the future', code='INVALID_DATES')
    obj.save()
    calculate(obj)
    touch(obj, user)
    return obj


def _activity(obj, a, data):
    for k in ('key', 'name', 'duration', 'is_milestone', 'constraint_start', 'crew', 'crew_size', 'sort_order', 'planned_qty', 'uom'):
        if k in data:
            setattr(a, k, data[k].strip() if isinstance(data[k], str) else data[k])
    if 'wbs' in data:
        w = data['wbs']
        if w and (w.project_id != obj.project_id or not w.is_active):
            raise DomainError('Choose an active WBS node of this project', code='WBS_SCOPE', field_errors={'wbsId': ['Other project / inactive']})
        a.wbs = w
    if a.is_milestone:
        a.duration = 0
    elif a.duration < 1:
        raise DomainError('Duration must be at least one working day (use a milestone for zero)', field_errors={'duration': ['Min 1']})
    if (a.planned_qty is None) != (a.uom_id is None):
        raise DomainError('Planned quantity and UOM go together', field_errors={'plannedQty': ['Needs UOM']})
    if not a.key or not a.name:
        raise DomainError('Activity ID and name are required', field_errors={'key': ['Required']})
    a.key = a.key.upper()
    if Activity.objects.filter(schedule=obj, key=a.key).exclude(pk=a.pk).exists():
        raise DomainError(f'Activity ID {a.key} already exists', code='DUPLICATE_ACTIVITY', status=409)


@transaction.atomic
def add_activity(user, authz, schedule, data):
    obj = editable(user, authz, schedule)
    a = Activity(schedule=obj)
    _activity(obj, a, data)
    a.save()
    calculate(obj)
    touch(obj, user)
    return a


@transaction.atomic
def update_activity(user, authz, activity, data):
    obj = editable(user, authz, activity.schedule)
    a = Activity.objects.select_for_update().get(pk=activity.pk)
    if 'key' in data and data['key'].upper() != a.key and ProgressEvent.objects.filter(project=obj.project, activity_key=a.key).exists():
        raise DomainError('This activity has recorded progress; its ID cannot change', code='NOT_EDITABLE', status=409)
    _activity(obj, a, data)
    a.save()
    calculate(obj)
    touch(obj, user)
    return a


@transaction.atomic
def delete_activity(user, authz, activity):
    obj = editable(user, authz, activity.schedule)
    if ProgressEvent.objects.filter(project=obj.project, activity_key=activity.key).exists():
        raise DomainError('Activities with recorded progress cannot be removed', code='NOT_EDITABLE', status=409)
    activity.delete()
    calculate(obj)
    touch(obj, user)


@transaction.atomic
def add_link(user, authz, schedule, pred, succ, type_='FS', lag=0):
    obj = editable(user, authz, schedule)
    if pred.schedule_id != obj.pk or succ.schedule_id != obj.pk:
        raise DomainError('Link activities of this revision', code='LINK_SCOPE')
    if pred.pk == succ.pk:
        raise DomainError('An activity cannot depend on itself', code='SCHEDULE_CYCLE', status=409)
    if type_ not in ActivityLink.TYPES or abs(lag) > 3650:
        raise DomainError('Choose FS, SS, FF or SF with a sensible lag', field_errors={'type': ['Invalid']})
    if ActivityLink.objects.filter(predecessor=pred, successor=succ).exists():
        raise DomainError('These activities are already linked', code='DUPLICATE_LINK', status=409)
    link = ActivityLink.objects.create(schedule=obj, predecessor=pred, successor=succ, type=type_, lag=lag)
    calculate(obj)  # raises SCHEDULE_CYCLE → transaction rolls the link back
    touch(obj, user)
    return link


@transaction.atomic
def delete_link(user, authz, link):
    obj = editable(user, authz, link.schedule)
    link.delete()
    calculate(obj)
    touch(obj, user)


def snapshot(acts):
    return {a.key: {'name': a.name, 'start': str(a.start) if a.start else None, 'finish': str(a.finish) if a.finish else None,
                    'milestone': a.is_milestone, 'wbs': str(a.wbs_id) if a.wbs_id else None} for a in acts}


@transaction.atomic
def transition(user, authz, schedule, action, version, note=''):
    obj = Schedule.objects.select_for_update().get(pk=schedule.pk)
    check_version(obj, version)
    if action == 'submit' and obj.status in EDITABLE:
        if not can(authz, obj, 'submit'):
            deny()
        acts, issues = calculate(obj)
        if not acts:
            raise DomainError('Add activities before submitting', code='EMPTY_SCHEDULE', status=409)
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            acts, _ = calculate(obj)
            Project.objects.select_for_update().get(pk=obj.project_id)
            prev = Schedule.objects.select_for_update().filter(project=obj.project, is_current=True).first()
            if prev:
                prev.is_current = False
                prev.status = 'superseded'
                prev.save(update_fields=['is_current', 'status'])
            obj.is_current = True
            obj.is_baseline = not Schedule.objects.filter(project=obj.project, is_baseline=True).exists()
            obj.approved_at = timezone.now()
            obj.approved_snapshot = snapshot(acts)
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        if not can(authz, obj, 'edit_draft'):
            deny()
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid schedule transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'schedule.{action}', obj, actor=user, reason=note)
    emit(f'schedule.{action}', f'schedule:{obj.pk}:{obj.version}', {'id': str(obj.pk), 'project': str(obj.project_id)})
    return obj


# ---- progress (actuals) ---------------------------------------------------------------------------------------------
@transaction.atomic
def record_progress(user, authz, project, key, actual_start, actual_finish, percent, source='manual', source_key=None, note=''):
    project = Project.objects.select_for_update().get(pk=project.pk)
    cur = current(project)
    if not cur:
        raise DomainError('Approve a schedule before recording progress', code='NO_CURRENT_SCHEDULE', status=409)
    if source == 'manual' and not can(authz, cur, 'progress'):
        deny('Not permitted to record progress')
    if not cur.activities.filter(key=key).exists():
        raise DomainError('Unknown activity for the current plan', code='UNKNOWN_ACTIVITY', status=404)
    today = business_date()
    prev = latest_progress(project).get(key)
    if source_key and ProgressEvent.objects.filter(source_key=source_key).exists():
        return ProgressEvent.objects.get(source_key=source_key)
    actual_start = actual_start or (prev.actual_start if prev else None)
    if percent > 0 and not actual_start:
        raise DomainError('Record the actual start with progress', field_errors={'actualStart': ['Required']})
    if (actual_start and actual_start > today) or (actual_finish and actual_finish > today):
        raise DomainError('Actual dates cannot be in the future', code='INVALID_DATES')
    if actual_finish and (not actual_start or actual_finish < actual_start):
        raise DomainError('Actual finish needs an earlier actual start', code='INVALID_DATES')
    if actual_finish or percent == 100:
        from core.quality_gates import require_completion
        activity = cur.activities.get(key=key)
        require_completion(project,wbs=activity.wbs)
    if actual_finish:
        percent = Decimal('100')
    if prev and percent < prev.percent_complete:
        raise DomainError('Progress cannot go backwards; record a correction note via the DPR', code='PROGRESS_BACKWARDS', status=409)
    if percent < 0 or percent > 100:
        raise DomainError('Percent must be 0–100', field_errors={'percent': ['Invalid']})
    ev = ProgressEvent.objects.create(project=project, activity_key=key, actual_start=actual_start, actual_finish=actual_finish,
                                      percent_complete=percent, source=source, source_key=source_key or f'manual:{key}:{timezone.now().timestamp()}',
                                      note=note[:1000], actor=user)
    audit('schedule.progress', cur, actor=user, data={'key': key, 'percent': str(percent), 'source': source})
    return ev


# ---- impact preview / comparison / gantt ----------------------------------------------------------------------------
def week(d):
    y, w, _ = d.isocalendar()
    return f'{y}-W{w:02d}'


def crew_load(acts, cal):
    out = defaultdict(lambda: defaultdict(int))
    for a in acts:
        if not a.crew or not a.crew_size or not a.start or not a.finish:
            continue
        d = a.start
        while d <= a.finish:
            if cal.working(d):
                out[a.crew][week(d)] = max(out[a.crew][week(d)], 0) + a.crew_size
            d += timedelta(days=1)
    return out


def compare(schedule):
    """Revised plan vs current approved plan and original baseline (PL-10 impact preview / late flags)."""
    acts = list(schedule.activities.select_related('wbs'))
    cur = current(schedule.project)
    base = baseline(schedule.project)
    cur_snap = cur.approved_snapshot if cur and cur.pk != schedule.pk else {}
    base_snap = base.approved_snapshot if base else {}
    cal = WorkCal(schedule.calendar, schedule.start_date)

    def wd(a, b):
        if not a or not b:
            return None
        a, b = date.fromisoformat(str(a)), date.fromisoformat(str(b))
        return cal.idx(b) - cal.idx(a)
    rows = []
    for a in acts:
        c, bl = cur_snap.get(a.key), base_snap.get(a.key)
        rows.append({'key': a.key, 'name': a.name, 'milestone': a.is_milestone, 'baselineFinish': bl and bl['finish'], 'currentFinish': c and c['finish'],
                     'revisedStart': str(a.start) if a.start else None, 'revisedFinish': str(a.finish) if a.finish else None,
                     'shiftVsCurrent': wd(c['finish'], a.finish) if c else None, 'varianceVsBaseline': wd(bl['finish'], a.finish) if bl else None,
                     'late': bool(bl and a.finish and str(a.finish) > bl['finish'] and not a.actual_finish), 'new': c is None and bool(cur_snap),
                     'actualStart': str(a.actual_start) if a.actual_start else None, 'actualFinish': str(a.actual_finish) if a.actual_finish else None})
    removed = [{'key': k, 'name': v['name']} for k, v in cur_snap.items() if k not in {a.key for a in acts}]
    crews = {}
    if cur and cur.pk != schedule.pk:
        before = crew_load(list(cur.activities.all()), WorkCal(cur.calendar, cur.start_date))
        after = crew_load(acts, cal)
        for crew in set(before) | set(after):
            weeks = sorted(set(before.get(crew, {})) | set(after.get(crew, {})))
            changed = [{'week': w, 'before': before.get(crew, {}).get(w, 0), 'after': after.get(crew, {}).get(w, 0)} for w in weeks
                       if before.get(crew, {}).get(w, 0) != after.get(crew, {}).get(w, 0)]
            crews[crew] = {'peakBefore': max(before.get(crew, {}).values(), default=0), 'peakAfter': max(after.get(crew, {}).values(), default=0), 'changedWeeks': changed}
    return {'activities': rows, 'removed': removed, 'milestones': [r for r in rows if r['milestone']], 'crews': crews,
            'finish': {'baseline': base.finish_date if base else None, 'current': cur.finish_date if cur else None, 'revised': schedule.finish_date},
            'lateCount': sum(1 for r in rows if r['late'])}


def gantt(schedule, wbs_id=None):
    acts = list(schedule.activities.select_related('wbs'))
    links = list(schedule.links.select_related('predecessor', 'successor'))
    base = baseline(schedule.project)
    base_snap = base.approved_snapshot if base else {}
    progress = latest_progress(schedule.project)
    keep = None
    if wbs_id:
        nodes = list(WbsNode.objects.filter(project=schedule.project))
        kids = defaultdict(list)
        for n in nodes:
            kids[n.parent_id].append(n.pk)
        keep, stack = set(), [wbs_id]
        while stack:
            x = stack.pop()
            keep.add(x)
            stack += kids.get(x, [])
    shown = sorted([a for a in acts if keep is None or a.wbs_id in keep], key=lambda a: (a.start or schedule.start_date, a.is_milestone, a.key))
    ids = {a.pk for a in shown}
    rows = []
    for a in shown:
        bl, p = base_snap.get(a.key), progress.get(a.key)
        ext = [{'key': l.predecessor.key, 'type': l.type, 'direction': 'predecessor'} for l in links if l.successor_id == a.pk and l.predecessor_id not in ids]
        ext += [{'key': l.successor.key, 'type': l.type, 'direction': 'successor'} for l in links if l.predecessor_id == a.pk and l.successor_id not in ids]
        rows.append({'id': str(a.pk), 'key': a.key, 'name': a.name, 'wbs': a.wbs.code if a.wbs_id else None, 'milestone': a.is_milestone,
                     'start': a.start, 'finish': a.finish, 'baselineStart': bl and bl['start'], 'baselineFinish': bl and bl['finish'],
                     'actualStart': p.actual_start if p else None, 'actualFinish': p.actual_finish if p else None,
                     'percent': f'{p.percent_complete.normalize():f}' if p else '0', 'critical': a.is_critical, 'float': a.total_float,
                     'late': bool(bl and a.finish and str(a.finish) > bl['finish'] and not (p and p.actual_finish)), 'externalLinks': ext})
    deps = [{'from': l.predecessor.key, 'to': l.successor.key, 'type': l.type, 'lag': l.lag} for l in links if l.predecessor_id in ids and l.successor_id in ids]
    return {'schedule': {'id': str(schedule.pk), 'documentNo': schedule.document_no, 'revision': schedule.revision_no, 'status': schedule.status,
                         'isBaseline': schedule.is_baseline, 'isCurrent': schedule.is_current, 'calendarVersion': schedule.calendar.version_no,
                         'start': schedule.start_date, 'finish': schedule.finish_date, 'dataDate': schedule.data_date},
            'rows': rows, 'dependencies': deps, 'hasBaseline': bool(base_snap)}
