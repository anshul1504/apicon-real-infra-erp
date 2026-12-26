"""PL-12 Projects MIS: role-scoped portfolio roll-up of schedule, budget, progress, approvals and risk flags.

Rules (shown with the report):
  * Only projects the user may view in Project Master are listed and totalled (role assignment decides the portfolio).
  * Draft and active projects are listed by default; closed projects are listed only when requested and are never
    included in portfolio totals.
  * Slip = current-plan finish − original-baseline finish in calendar days; % complete = duration-weighted latest progress.
  * Budget exposure = EAC − current budget from PL-07 controls; overrun when EAC > budget for any WBS.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from core.models import Project
from core.services import business_date
from workflow.models import WorkflowTask

from . import budgets, schedule
from .models import Dpr, DprDelay, DrawingDistribution, ProjectProfile, WbsChange

Z = Decimal('0')


def scoped_projects(authz, user, entity=None, include_closed=False):
    qs = Project.objects.filter(org=user.org).filter(authz.scope_q('project_master', 'view', entity_field='entity_id', project_field='id', site_field=None, owner_field=None))
    if entity:
        qs = qs.filter(entity_id=entity)
    if not include_closed:
        qs = qs.exclude(status='closed')
    return qs.select_related('entity').order_by('code')


def project_row(p, as_of):
    prof = ProjectProfile.objects.filter(project=p).first()
    cur, base = schedule.current(p), schedule.baseline(p)
    prog = schedule.latest_progress(p)
    pct, late, nxt, slip = None, 0, None, None
    if cur:
        acts = list(cur.activities.all())
        total = sum(max(a.duration, 1) for a in acts if not a.is_milestone) or 0
        done = sum(max(a.duration, 1) * float(prog[a.key].percent_complete) / 100 for a in acts if not a.is_milestone and a.key in prog)
        pct = round(done / total * 100, 1) if total else 0.0
        snap = base.approved_snapshot if base else {}
        for a in acts:
            b = snap.get(a.key)
            if a.is_milestone and b and a.finish and str(a.finish) > b['finish'] and not (a.key in prog and prog[a.key].actual_finish):
                late += 1
        ms = sorted([a for a in acts if a.is_milestone and a.finish and a.finish >= as_of and not (a.key in prog and prog[a.key].actual_finish)], key=lambda a: a.finish)
        nxt = {'key': ms[0].key, 'name': ms[0].name, 'date': str(ms[0].finish)} if ms else None
        if base and base.finish_date and cur.finish_date:
            slip = (cur.finish_date - base.finish_date).days
    ctl = budgets.controls(p, as_of)
    t = ctl['totals']
    last_dpr = Dpr.objects.filter(project=p, status='approved').order_by('-report_date').first()
    hours_lost = DprDelay.objects.filter(dpr__project=p, dpr__status='approved', dpr__report_date__gte=as_of - timedelta(days=30)).aggregate(h=Sum('hours_lost'))['h'] or Z
    tasks = WorkflowTask.objects.filter(status='pending', instance__status='in_review', instance__project_id=p.pk)
    cutoff = timezone.make_aware(datetime.combine(as_of, time.min))
    overdue = tasks.filter(due_at__lt=cutoff).count()
    oldest = tasks.order_by('instance__submitted_at').first()
    acks = DrawingDistribution.objects.filter(revision__project=p, revision__status='issued', acknowledged_at__isnull=True).count()
    open_wbs = WbsChange.objects.filter(project=p, status__in=['draft', 'returned', 'in_review']).count()
    budget, eac = t.get('budget', Z), t.get('eac', Z)
    flags = []
    if slip and slip > 0:
        flags.append(f'Forecast finish {slip} day(s) beyond baseline')
    if late:
        flags.append(f'{late} milestone(s) late vs baseline')
    if ctl['overruns']:
        flags.append(f'{ctl["overruns"]} WBS over budget')
    if p.status == 'active' and cur and (not last_dpr or (as_of - last_dpr.report_date).days > 7):
        flags.append('No approved DPR in the last 7 days')
    if overdue:
        flags.append(f'{overdue} approval(s) past SLA')
    if p.end_date and cur and cur.finish_date and cur.finish_date > p.end_date:
        flags.append(f'Plan finishes after contract completion {p.end_date}')
    return {'id': str(p.pk), 'code': p.code, 'name': p.name, 'status': p.status, 'entity': p.entity.code, 'client': p.client_name,
            'clientAuthority': prof.client_authority if prof else None, 'contractValue': prof.contract_value if prof else None,
            'contractCompletion': p.end_date, 'baselineFinish': base.finish_date if base else None, 'currentFinish': cur.finish_date if cur else None,
            'slipDays': slip, 'percentComplete': pct, 'lateMilestones': late, 'nextMilestone': nxt,
            'budget': budget, 'actual': t.get('actual', Z), 'committed': t.get('committed', Z), 'eac': eac, 'exposure': eac - budget,
            'overruns': ctl['overruns'], 'lastDpr': last_dpr.report_date if last_dpr else None, 'hoursLost30d': hours_lost,
            'pendingApprovals': tasks.count(), 'overdueApprovals': overdue, 'oldestApproval': oldest.instance.submitted_at if oldest else None,
            'pendingDrawingAcks': acks, 'openWbsRevisions': open_wbs, 'flags': flags}


def portfolio(authz, user, entity=None, include_closed=False, as_of=None):
    as_of = as_of or business_date()
    rows = [project_row(p, as_of) for p in scoped_projects(authz, user, entity, include_closed)]
    from .project_master import sees_commercials
    hidden = not sees_commercials(authz)
    if hidden:  # client rule: contract value only for management / admins / PMO / finance
        for r in rows: r['contractValue'] = None
    live = [r for r in rows if r['status'] != 'closed']
    tot = {k: sum((r[k] or Z) for r in live) for k in ('contractValue', 'budget', 'actual', 'committed', 'eac', 'exposure')}
    tot.update({'projects': len(live), 'atRisk': sum(1 for r in live if r['flags']), 'lateMilestones': sum(r['lateMilestones'] for r in live),
                'pendingApprovals': sum(r['pendingApprovals'] for r in live), 'closedListed': len(rows) - len(live)})
    return {'asOf': str(as_of), 'rows': rows, 'totals': tot, 'commercialHidden': hidden,
            'rules': {'scope': 'Projects you may view in Project Master (role assignment); totals exclude closed projects',
                      'slip': 'Current-plan finish − original-baseline finish (calendar days)',
                      'percentComplete': 'Duration-weighted latest recorded progress on the current plan',
                      'exposure': 'EAC − current budget (PL-07 controls)'}}
