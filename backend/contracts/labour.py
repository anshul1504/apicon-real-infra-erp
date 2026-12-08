"""WK-02 reconciled deployment snapshots; individual attendance and manual aggregates never overlap."""
from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from core.services import DomainError, audit, check_version, emit, next_document_no, business_date
from .common import need, can_on, deny, open_project, stamp, decide, EDITABLE
from .models import ContractWorker, WorkerAttendance, LabourReport, LabourReportLine, SHIFTS, TRADES
from .work_orders import _check_vendor
from workflow import engine


def allowed(authz, p, action):
    if not can_on(authz, 'labour_report', action, p): deny()


@transaction.atomic
def worker_create(user, authz, project, vendor, name, trade, card):
    project = open_project(project); allowed(authz, project, 'create_draft'); _check_vendor(vendor)
    card = ''.join(card.upper().split())
    if vendor.entity_id != project.entity_id or trade not in TRADES or not name.strip() or not card:
        raise DomainError('Choose a project contractor, trade, worker name and labour card')
    if ContractWorker.objects.filter(project=project, id_no=card).exists():
        raise DomainError('Labour card already exists in this project', code='DUPLICATE_WORKER', status=409)
    w = ContractWorker.objects.create(project=project, vendor=vendor, name=name.strip(), trade=trade, id_no=card, created_by=user)
    audit('contract_worker.create', None, actor=user, org_id=project.org_id, object_type='contracts.contractworker', object_id=str(w.pk))
    emit('contract_worker.created', f'worker:{w.pk}', {'projectId': str(project.pk)})
    return w


@transaction.atomic
def attendance_create(user, authz, worker, on, shift, hours):
    p = open_project(worker.project); allowed(authz, p, 'create_draft')
    if not worker.is_active or shift not in SHIFTS or on > business_date() or not Decimal(0) <= hours <= Decimal(24):
        raise DomainError('Active worker, valid shift, non-future date and 0–24 hours required')
    if WorkerAttendance.objects.filter(worker=worker, date=on, shift=shift).exists():
        raise DomainError('Worker attendance already exists for this shift', code='DUPLICATE_ATTENDANCE', status=409)
    if LabourReport.objects.filter(project=p, vendor=worker.vendor, report_date=on, shift=shift, status__in=['in_review','approved']).exists():
        raise DomainError('Deployment is already submitted; do not alter its source attendance', code='DEPLOYMENT_FROZEN', status=409)
    a = WorkerAttendance.objects.create(worker=worker, date=on, shift=shift, hours=hours, marked_by=user, document_no=next_document_no(p.entity,'CATT'))
    engine.submit(a,user)
    audit('contract_attendance.create', None, actor=user, org_id=p.org_id, object_type='contracts.workerattendance', object_id=str(a.pk))
    emit('contract_attendance.created', f'attendance:{a.pk}', {'projectId': str(p.pk)})
    return a


@transaction.atomic
def attendance_approve(user, authz, a, version):
    p = open_project(a.worker.project); allowed(authz, p, 'approve_attendance')
    a = WorkerAttendance.objects.select_for_update().get(pk=a.pk)
    check_version(a, version)
    if a.approved_at: raise DomainError('Attendance already approved', code='INVALID_TRANSITION', status=409)
    if a.marked_by_id == user.pk: deny('An independent supervisor must approve attendance')
    if LabourReport.objects.filter(project=p, vendor=a.worker.vendor, report_date=a.date, shift=a.shift, status__in=['in_review','approved']).exists():
        raise DomainError('Deployment has already been submitted', code='DEPLOYMENT_FROZEN', status=409)
    outcome=engine.decide(a,user,'approve',authz=authz)
    if outcome!='approved':raise DomainError('Attendance review remains incomplete',code='NOT_APPROVED',status=409)
    a.approved_by, a.approved_at, a.version = user, timezone.now(), a.version+1
    a.save()
    audit('contract_attendance.approve', None, actor=user, org_id=p.org_id, object_type='contracts.workerattendance', object_id=str(a.pk))
    emit('contract_attendance.approved', f'attendance:{a.pk}:approved', {'projectId': str(p.pk)})
    return a


def roster(p, vendor, on, shift):
    return WorkerAttendance.objects.filter(worker__project=p, worker__vendor=vendor, date=on, shift=shift, hours__gt=0, approved_at__isnull=False).select_related('worker')


def reconcile(report, lines):
    if not lines: raise DomainError('Add at least one deployment trade')
    report.lines.all().delete(); seen=set()
    for d in lines:
        trade, basis = d['trade'], d['basis']
        if trade not in TRADES or basis not in ['roster','aggregate'] or trade in seen: raise DomainError('Valid unique trade and count basis required')
        seen.add(trade)
        rows = list(roster(report.project, report.vendor, report.report_date, report.shift).filter(worker__trade=trade))
        # Unapproved individual rows cannot be disguised as aggregate labour.
        any_roster = WorkerAttendance.objects.filter(worker__project=report.project, worker__vendor=report.vendor, worker__trade=trade, date=report.report_date, shift=report.shift).exists()
        count, claimed = int(d['approvedCount']), int(d['claimedCount'])
        hours=Decimal(str(d['manHours'])); note=d.get('exception','').strip()
        if count < 0 or claimed < 0 or hours < 0 or hours > count*24: raise DomainError('Headcount and hours are invalid')
        if basis=='roster' and (not rows or count!=len(rows) or hours!=sum((a.hours for a in rows),Decimal(0))):
            raise DomainError('Individual approved attendance must reconcile exactly', code='ATTENDANCE_MISMATCH', status=409)
        if basis=='aggregate' and any_roster:
            raise DomainError('Individual attendance exists for this trade/shift; reconcile it instead of adding an aggregate', code='DOUBLE_COUNT', status=409)
        if (basis=='aggregate' or claimed!=count) and not note: raise DomainError('Explain manual aggregates and claimed / approved differences', field_errors={'exception':['Required']})
        LabourReportLine.objects.create(report=report, trade=trade, basis=basis, roster_count=len(rows), claimed_count=claimed, approved_count=count, man_hours=hours,
                                       work_area=d.get('workArea','')[:200], exception=note[:1000])


@transaction.atomic
def report_create(user, authz, wo, on, shift, area, remarks, lines):
    p = open_project(wo.project); _check_vendor(wo.vendor)
    if wo.status!='released' or shift not in SHIFTS or on>business_date(): raise DomainError('Choose released work and a non-future date / shift')
    r=LabourReport(org=wo.org, entity=wo.entity, project=p, work_order=wo, vendor=wo.vendor, report_date=on, shift=shift, work_area=area, remarks=remarks, created_by=user, updated_by=user)
    need(authz,r,'create_draft')
    if LabourReport.objects.filter(project=p,vendor=wo.vendor,report_date=on,shift=shift).exclude(status__in=['cancelled','rejected']).exists():
        raise DomainError('Deployment already exists for this contractor / date / shift',code='DUPLICATE_DEPLOYMENT',status=409)
    r.document_no=next_document_no(p.entity,'DLR');r.save();reconcile(r,lines)
    audit('labour_report.create',r,actor=user);emit('labour_report.created',f'dlr:{r.pk}',{'id':str(r.pk)})
    return r


@transaction.atomic
def report_update(user,authz,r,version,lines,area,remarks):
    open_project(r.project);r=LabourReport.objects.select_for_update().get(pk=r.pk);check_version(r,version);need(authz,r,'edit_draft')
    if r.status not in EDITABLE: raise DomainError('Deployment is frozen after submission',code='NOT_EDITABLE',status=409)
    reconcile(r,lines);r.work_area=area;r.remarks=remarks;stamp(r,user,'update');return r


@transaction.atomic
def report_transition(user,authz,r,version,action,note=''):
    open_project(r.project);r=LabourReport.objects.select_for_update().get(pk=r.pk);check_version(r,version)
    def freeze(o):
        lines=[{'trade':l.trade,'basis':l.basis,'approvedCount':l.approved_count,'claimedCount':l.claimed_count,'manHours':str(l.man_hours),'exception':l.exception,'workArea':l.work_area} for l in o.lines.all()]
        reconcile(o,lines)
        o.snapshot={'date':str(o.report_date),'shift':o.shift,'vendorId':str(o.vendor_id),'lines':lines,
                    'attendanceIds':[str(a.pk) for a in roster(o.project,o.vendor,o.report_date,o.shift)]}
    def approve(o): freeze(o);o.approved_at=timezone.now()
    decide(user,authz,r,action,note,on_submit=freeze,on_approve=approve)
    return r
