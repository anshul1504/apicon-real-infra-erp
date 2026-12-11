"""PL-06 activity breakdown & daily progress report (DPR).

Site engineer picks the date/shift → planned activities of the *current approved plan* are prefilled with previous
cumulative quantities and the last approved manpower/equipment → records today's quantities, hindrances, resources and
photos → submits → project manager reviews → approval feeds append-only schedule progress (one event per DPR line).

* An offline client sends the same operation id on every retry: the same DPR is returned, never a second one, and
  progress events use `dpr:<id>:<activity>` source keys so a contribution is counted once.
* Cumulative quantity (approved + pending DPRs) can never exceed the activity's planned quantity (work limit).
* Delays are recorded for analysis/EOT; they never move the baseline or the current plan.
"""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from core.models import Project, Site
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from workflow import engine

from .models import DELAY_CATEGORIES, Activity, Dpr, DprDelay, DprLine, DprResource
from .drawings import issued_for
from .schedule import current, latest_progress, record_progress

EDITABLE = ('draft', 'returned')
COUNTED = ('draft', 'returned', 'in_review', 'approved')
SHIFTS = ('day', 'night', 'general')


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def booked(project, key, exclude=None):
    """Quantity already reported for an activity by approved and pending DPRs."""
    qs = DprLine.objects.filter(dpr__project=project, activity_key=key, dpr__status__in=COUNTED)
    if exclude:
        qs = qs.exclude(dpr=exclude)
    return qs.aggregate(q=Sum('qty'))['q'] or Decimal('0')


def prefill(project, site, on, shift='day', authz=None):
    sched = current(project)
    if not sched:
        raise DomainError('Approve a schedule before reporting progress', code='NO_CURRENT_SCHEDULE', status=409)
    prog = latest_progress(project)
    acts = []
    for a in sched.activities.select_related('wbs', 'uom'):
        p = prog.get(a.key)
        done = bool(p and p.actual_finish)
        planned_window = a.start and a.finish and a.start <= on <= a.finish
        in_progress = bool(p and p.actual_start and not p.actual_finish)
        if done or a.is_milestone or not (planned_window or in_progress):
            continue
        prev = booked(project, a.key)
        acts.append({'activityKey': a.key, 'name': a.name, 'wbs': a.wbs.code if a.wbs_id else None, 'uom': a.uom.code if a.uom_id else '',
                     'plannedQty': None if a.planned_qty is None else f'{a.planned_qty.normalize():f}', 'previousQty': f'{prev.normalize():f}',
                     'balanceQty': None if a.planned_qty is None else f'{(a.planned_qty - prev).normalize():f}',
                     'plannedStart': a.start, 'plannedFinish': a.finish, 'percent': f'{(p.percent_complete if p else 0):f}',
                     'drawings': [{'id': str(r.pk), 'label': f'{r.drawing.number} {r.revision_code}', 'purpose': r.purpose}
                                  for r in issued_for(project, a.wbs_id)] if a.wbs_id else []})
    last = Dpr.objects.filter(project=project, site=site, status='approved').order_by('-report_date', '-created_at').first()
    res = [{'kind': r.kind, 'category': r.category, 'contractor': r.contractor, 'count': r.count, 'hours': f'{r.hours.normalize():f}'}
           for r in (last.resources.all() if last else [])]
    existing = Dpr.objects.filter(project=project, site=site, report_date=on, shift=shift).exclude(status__in=['cancelled', 'rejected']).first()
    from contracts.models import LabourReport
    from django.db.models import Q
    deployments=LabourReport.objects.filter(project=project,report_date=on,shift=shift,status='approved').filter(Q(site__isnull=True)|Q(site=site)).select_related('vendor')
    if authz:deployments=deployments.filter(authz.scope_q('labour_report','view'))
    source=[{'id':str(r.pk),'documentNo':r.document_no,'contractor':r.vendor.legal_name,'workArea':r.work_area,'snapshot':r.snapshot} for r in deployments]
    # AUTO-02 copy previous DPR: the latest earlier report of this site (any live status) as an editable starting point
    prev_dpr = Dpr.objects.filter(project=project, site=site, report_date__lt=on).exclude(status__in=['cancelled', 'rejected']).order_by('-report_date', '-created_at').first()
    open_keys = {a['activityKey'] for a in acts}
    previous = {'id': str(prev_dpr.pk), 'documentNo': prev_dpr.document_no, 'reportDate': prev_dpr.report_date, 'shift': prev_dpr.shift, 'status': prev_dpr.status,
                'weather': prev_dpr.weather,
                'lines': [{'activityKey': l.activity_key, 'qty': f'{l.qty.normalize():f}', 'constraintNote': l.constraint_note} for l in prev_dpr.lines.all() if l.activity_key in open_keys],
                'resources': [{'kind': r.kind, 'category': r.category, 'contractor': r.contractor, 'count': r.count, 'hours': f'{r.hours.normalize():f}',
                               'idleHours': f'{r.idle_hours.normalize():f}', 'idleReason': r.idle_reason} for r in prev_dpr.resources.all()],
                'delays': [{'activityKey': x.activity_key if x.activity_key in open_keys else '', 'category': x.category, 'hoursLost': f'{x.hours_lost.normalize():f}',
                            'description': x.description} for x in prev_dpr.delays.all()]} if prev_dpr else None
    return {'previous': previous, 'labourDeployments':source, 'schedule': {'id': str(sched.pk), 'documentNo': sched.document_no, 'revision': sched.revision_no}, 'activities': acts,
            'resources': res, 'resourcesFrom': last.document_no if last else None,
            'existing': {'id': str(existing.pk), 'documentNo': existing.document_no, 'status': existing.status} if existing else None}


def _apply(dpr, data):
    project = dpr.project
    sched = dpr.schedule
    acts = {a.key: a for a in sched.activities.select_related('wbs', 'uom')}
    dpr.lines.all().delete()
    dpr.resources.all().delete()
    dpr.delays.all().delete()
    seen = set()
    for ln in data.get('lines', []):
        key = ln['activity_key'].upper()
        a = acts.get(key)
        if not a:
            raise DomainError(f'{key} is not in the current plan', code='UNKNOWN_ACTIVITY', field_errors={'lines': [key]})
        if key in seen:
            raise DomainError(f'{key} is reported twice', field_errors={'lines': ['Duplicate activity']})
        seen.add(key)
        qty = Decimal(ln.get('qty') or 0)
        if qty < 0:
            raise DomainError('Quantities cannot be negative', field_errors={'lines': ['Negative']})
        prev = booked(project, key, exclude=dpr)
        if a.planned_qty is not None and prev + qty > a.planned_qty:
            raise DomainError(f'{key}: cumulative {prev + qty:f} {a.uom.code if a.uom_id else ""} exceeds the planned {a.planned_qty:f}',
                              code='DPR_EXCEEDS_LIMIT', status=409, field_errors={'lines': [key]})
        drg, ref = None, (ln.get('drawing_ref') or '')[:120]
        if ln.get('drawing_revision'):
            from .models import DrawingRevision
            drg = DrawingRevision.objects.filter(pk=ln['drawing_revision'], project=project).select_related('drawing').first()
            if not drg or drg.status != 'issued':
                raise DomainError(f'{key}: choose the current issued drawing revision', code='DRAWING_NOT_CURRENT', status=409, field_errors={'lines': [key]})
            ref = f'{drg.drawing.number} {drg.revision_code}'
        ln['drawing_ref'] = ref
        pct = Decimal('100') if ln.get('completed') else (min(Decimal('100'), ((prev + qty) / a.planned_qty * 100).quantize(Decimal('0.01'))) if a.planned_qty else Decimal('0'))
        DprLine.objects.create(dpr=dpr, activity_key=key, activity_name=a.name, wbs=a.wbs, uom=a.uom.code if a.uom_id else '', planned_qty=a.planned_qty,
                               previous_qty=prev, qty=qty, percent_after=pct, completed=bool(ln.get('completed')),
                               constraint_note=(ln.get('constraint_note') or '')[:1000], drawing_ref=ref, drawing_revision=drg)
    for r in data.get('resources', []):
        if r['kind'] not in ('manpower', 'equipment') or not (r.get('category') or '').strip():
            raise DomainError('Each resource needs a kind and category', field_errors={'resources': ['Invalid']})
        DprResource.objects.create(dpr=dpr, kind=r['kind'], category=r['category'].strip()[:100], contractor=(r.get('contractor') or '').strip()[:200],
                                   count=r.get('count') or 0, hours=r.get('hours') or 0, idle_hours=r.get('idle_hours') or 0, idle_reason=(r.get('idle_reason') or '')[:300])
    for d in data.get('delays', []):
        if d['category'] not in DELAY_CATEGORIES or not (d.get('description') or '').strip():
            raise DomainError('Each delay needs a category and description', field_errors={'delays': ['Invalid']})
        DprDelay.objects.create(dpr=dpr, activity_key=(d.get('activity_key') or '').upper()[:30], category=d['category'], hours_lost=d.get('hours_lost') or 0,
                                description=d['description'].strip()[:1000])


@transaction.atomic
def create(user, authz, project, site, data):
    project = Project.objects.select_for_update().get(pk=project.pk)
    op = (data.get('operation_id') or '').strip()
    if not op:
        raise DomainError('operationId is required for offline-safe capture', field_errors={'operationId': ['Required']})
    replay = Dpr.objects.filter(project=project, operation_id=op).first()
    if replay:
        return replay, False  # offline retry: same DPR, no second record
    obj = Dpr(org_id=project.org_id, entity_id=project.entity_id, project=project, site=site, created_by=user, updated_by=user,
              report_date=data['report_date'], shift=data.get('shift') or 'day', weather=(data.get('weather') or '')[:60],
              remarks=data.get('remarks') or '', operation_id=op)
    if not authz.can(obj.RESOURCE, 'create_draft', obj).allowed:
        deny('Not permitted to report progress for this site')
    if project.status != 'active':
        raise DomainError('DPRs are reported on active projects', code='PROJECT_NOT_ACTIVE', status=409)
    if site.project_id != project.pk or not site.is_active:
        raise DomainError('Choose an active site of this project', field_errors={'siteId': ['Invalid']})
    if obj.shift not in SHIFTS:
        raise DomainError('Choose day, night or general shift', field_errors={'shift': ['Invalid']})
    if obj.report_date > business_date():
        raise DomainError('A DPR cannot be dated in the future', code='INVALID_DATES')
    sched = current(project)
    if not sched:
        raise DomainError('Approve a schedule before reporting progress', code='NO_CURRENT_SCHEDULE', status=409)
    obj.schedule = sched
    if Dpr.objects.filter(project=project, site=site, report_date=obj.report_date, shift=obj.shift).exclude(status__in=['cancelled', 'rejected']).exists():
        raise DomainError('A DPR already exists for this site, date and shift', code='DUPLICATE_DPR', status=409)
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        return Dpr.objects.get(project=project, operation_id=op), False
    _apply(obj, data)
    audit('dpr.create', obj, actor=user)
    return obj, True


@transaction.atomic
def update(user, authz, dpr, version, data):
    obj = Dpr.objects.select_for_update().get(pk=dpr.pk)
    check_version(obj, version)
    if obj.status not in EDITABLE:
        raise DomainError('Only draft or returned DPRs can be edited', code='NOT_EDITABLE', status=409)
    if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
        deny()
    for k in ('weather', 'remarks'):
        if k in data:
            setattr(obj, k, data[k])
    _apply(obj, data)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    return obj


@transaction.atomic
def transition(user, authz, dpr, action, version, note=''):
    obj = Dpr.objects.select_for_update().get(pk=dpr.pk)
    check_version(obj, version)
    if action == 'submit' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'submit', obj).allowed:
            deny()
        if not obj.lines.exists():
            raise DomainError('Report at least one activity', code='EMPTY_DPR', status=409)
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            # Re-check work limits at approval, then feed progress once per line.
            for ln in obj.lines.all():
                a = Activity.objects.filter(schedule__project=obj.project, schedule__is_current=True, key=ln.activity_key).select_related('uom').first()
                prev = DprLine.objects.filter(dpr__project=obj.project, activity_key=ln.activity_key, dpr__status='approved').aggregate(q=Sum('qty'))['q'] or Decimal('0')
                limit = a.planned_qty if a else ln.planned_qty
                if limit is not None and prev + ln.qty > limit:
                    raise DomainError(f'{ln.activity_key}: approved cumulative would exceed the planned quantity', code='DPR_EXCEEDS_LIMIT', status=409)
                pct = Decimal('100') if ln.completed else (min(Decimal('100'), ((prev + ln.qty) / limit * 100).quantize(Decimal('0.01'))) if limit else ln.percent_after)
                lp = latest_progress(obj.project).get(ln.activity_key)
                if lp and pct < lp.percent_complete:
                    pct = lp.percent_complete
                if ln.qty > 0 or ln.completed:
                    start = (lp.actual_start if lp and lp.actual_start else obj.report_date)
                    record_progress(user, authz, obj.project, ln.activity_key, start, obj.report_date if pct >= 100 else None, pct,
                                    source=f'dpr:{obj.document_no}', source_key=f'dpr:{obj.pk}:{ln.activity_key}', note=f'DPR {obj.document_no}')
            obj.approved_at = timezone.now()
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
            deny()
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid DPR transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'dpr.{action}', obj, actor=user, reason=note)
    emit(f'dpr.{action}', f'dpr:{obj.pk}:{obj.version}', {'id': str(obj.pk), 'project': str(obj.project_id)})
    return obj


def summary(project, frm, to):
    """Daily register for MIS: quantities, manpower, equipment idle and hours lost by delay category."""
    qs = Dpr.objects.filter(project=project, status='approved', report_date__gte=frm, report_date__lte=to)
    lines = DprLine.objects.filter(dpr__in=qs).values('activity_key', 'activity_name', 'uom').annotate(qty=Sum('qty')).order_by('activity_key')
    man = DprResource.objects.filter(dpr__in=qs, kind='manpower').aggregate(n=Sum('count'))['n'] or 0
    idle = DprResource.objects.filter(dpr__in=qs, kind='equipment').aggregate(h=Sum('idle_hours'))['h'] or Decimal('0')
    delays = DprDelay.objects.filter(dpr__in=qs).values('category').annotate(h=Sum('hours_lost')).order_by('-h')
    return {'reports': qs.count(), 'quantities': [{**l, 'qty': f"{l['qty'].normalize():f}"} for l in lines], 'manDays': man,
            'equipmentIdleHours': f'{idle.normalize():f}', 'delayHours': [{'category': d['category'], 'hours': f"{d['h'].normalize():f}"} for d in delays]}
