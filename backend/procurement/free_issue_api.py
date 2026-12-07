"""Client free-issue material register API: schedules (workflow-approved, revisable), department receipts into QC,
returns to the department, live position and approved reconciliation statements with penal recovery; CSV exports."""
import csv
import io
from decimal import Decimal

from django.http import Http404, StreamingHttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project
from core.services import audit
from iam.authz import Authz
from masters.models import Bin, Item
from workflow import engine
from . import free_issue as svc
from . import models as m
from .receipts import balance
from .stock import available
from .stock_statement_api import csv_text

Q3 = dict(max_digits=18, decimal_places=3)


class ScheduleLineIn(serializers.Serializer):
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source='item')
    agreedQty = serializers.DecimalField(**Q3, min_value=Decimal('0.001'), source='agreed_qty')
    issueRate = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=Decimal('0'), source='issue_rate')
    wastagePct = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal('0'), max_value=Decimal('100'), source='wastage_pct', required=False, default=Decimal('0'))
    penalRate = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=Decimal('0'), source='penal_rate')


class ScheduleIn(serializers.Serializer):
    department = serializers.CharField(max_length=200, required=False)
    agreementRef = serializers.CharField(max_length=120, required=False, source='agreement_ref')
    clause = serializers.CharField(max_length=300, required=False, allow_blank=True)
    depot = serializers.CharField(max_length=200, required=False, allow_blank=True)
    lines = ScheduleLineIn(many=True, required=False)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    expectedVersion = serializers.IntegerField(min_value=1)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class ReceiptIn(serializers.Serializer):
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source='item')
    voucherNo = serializers.CharField(max_length=80, source='voucher_no')
    voucherDate = serializers.DateField(source='voucher_date')
    voucherQty = serializers.DecimalField(**Q3, source='voucher_qty')
    receivedQty = serializers.DecimalField(**Q3, source='received_qty')
    binId = serializers.PrimaryKeyRelatedField(queryset=Bin.objects.all(), source='bin')
    batch = serializers.CharField(max_length=100)
    heat = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    depot = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    vehicle = serializers.CharField(max_length=40, required=False, allow_blank=True, default='')
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class ReturnIn(serializers.Serializer):
    lotId = serializers.PrimaryKeyRelatedField(queryset=m.StockLot.objects.all(), source='lot')
    qty = serializers.DecimalField(**Q3)
    condition = serializers.ChoiceField(choices=['accepted', 'rejected'])
    acknowledgementNo = serializers.CharField(max_length=80, source='acknowledgement_no')
    returnDate = serializers.DateField(source='return_date')
    reason = serializers.CharField(max_length=500)


class StatementLineIn(serializers.Serializer):
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source='item')
    theoreticalQty = serializers.DecimalField(**Q3, min_value=Decimal('0'), source='theoretical_qty')
    norm = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class StatementIn(serializers.Serializer):
    asOf = serializers.DateField(source='as_of', required=False)
    basis = serializers.CharField(max_length=500, required=False, allow_blank=True)
    lines = StatementLineIn(many=True, required=False)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


def _valid(cls, data):
    s = cls(data=data);s.is_valid(raise_exception=True)
    return s.validated_data


def _project(request, pk, action='view'):
    authz = Authz(request.user)
    p = Project.objects.filter(pk=pk, org=request.user.org).select_related('entity').first()
    if not p or not authz.check('free_issue', action, entity_id=p.entity_id, project_id=p.pk).allowed:raise Http404
    return authz, p


def _agreement(request, family, action='view'):
    authz = Authz(request.user)
    sch = m.FreeIssueSchedule.objects.filter(family=family, org=request.user.org).exclude(status='cancelled').order_by('-revision').first()
    if not sch or not authz.can('free_issue', action, sch).allowed:raise Http404
    return authz, sch


def _doc(request, model, pk):
    authz = Authz(request.user)
    obj = model.objects.filter(pk=pk, org=request.user.org).select_related('project').first()
    if not obj or not authz.can('free_issue', 'view', obj).allowed:raise Http404
    return authz, obj


def _name(u):
    return u.get_full_name() or u.username


def _actions(authz, doc):
    can = lambda a: authz.can('free_issue', a, doc).allowed
    acts = []
    if doc.status in svc.EDITABLE and can('edit_draft'):acts += ['submit', 'cancel']
    if doc.status == 'in_review' and can('approve'):acts += ['approve', 'return', 'reject']
    return acts


def schedule_out(sch, authz):
    lines = sch.lines.select_related('item__base_uom').order_by('item__name')
    return {'id': str(sch.pk), 'family': str(sch.family), 'documentNo': sch.document_no, 'revision': sch.revision, 'status': sch.status,
            'version': sch.version, 'projectId': str(sch.project_id), 'project': sch.project.code, 'entityId': str(sch.entity_id),
            'department': sch.department, 'agreementRef': sch.agreement_ref, 'clause': sch.clause, 'depot': sch.depot,
            'approvedAt': sch.approved_at, 'createdAt': sch.created_at, 'createdBy': _name(sch.created_by),
            'editable': sch.status in svc.EDITABLE and authz.can('free_issue', 'edit_draft', sch).allowed, 'actions': _actions(authz, sch),
            'lines': [{'id': str(l.pk), 'itemId': str(l.item_id), 'itemCode': l.item.code, 'item': l.item.name, 'uom': l.item.base_uom.code,
                       'agreedQty': svc._q(l.agreed_qty), 'issueRate': f'{l.issue_rate:f}', 'wastagePct': f'{l.wastage_pct:f}',
                       'penalRate': f'{l.penal_rate:f}', 'agreedValue': f'{svc._money(l.agreed_qty * l.issue_rate):f}'} for l in lines],
            'history': engine.history(sch)}


def _pos(rows):
    return [{k: v for k, v in r.items() if k != '_d'} for r in rows]


def _receipt_out(r, authz):
    qa = r.lot.inspections.order_by('-created_at').first() if r.lot_id else None
    return {'id': str(r.pk), 'documentNo': r.document_no, 'itemId': str(r.item_id), 'item': r.item.name, 'uom': r.item.base_uom.code,
            'voucherNo': r.voucher_no, 'voucherDate': r.voucher_date, 'depot': r.depot, 'vehicle': r.vehicle,
            'voucherQty': svc._q(r.voucher_qty), 'receivedQty': svc._q(r.received_qty), 'shortQty': svc._q(r.voucher_qty - r.received_qty),
            'bin': f'{r.bin.warehouse.code} / {r.bin.code}', 'batch': r.batch, 'heat': r.heat, 'remarks': r.remarks, 'flags': r.flags,
            'lotId': str(r.lot_id) if r.lot_id else None, 'lotNo': r.lot.document_no if r.lot_id else None,
            'qcId': str(qa.pk) if qa and authz.can('raw_material_qc', 'view', qa).allowed else None, 'qcStatus': qa.status if qa else None,
            'createdAt': r.created_at, 'createdBy': _name(r.created_by)}


def _statement_row(s):
    return {'id': str(s.pk), 'documentNo': s.document_no, 'status': s.status, 'asOf': s.as_of, 'basis': s.basis,
            'totalRecovery': f'{s.total_recovery:f}', 'approvedAt': s.approved_at, 'createdAt': s.created_at, 'createdBy': _name(s.created_by)}


def agreement_out(sch, authz, as_of=None):
    fam = sch.family
    cur = svc.current(fam)
    _, rows = svc.position(fam, as_of=as_of)
    can = lambda a: authz.can('free_issue', a, sch).allowed
    lot_ids = set()
    for r in rows:lot_ids.update(svc._family_lots(fam, sch.project_id, r['itemId']))
    lots = []
    for lot in m.StockLot.objects.filter(pk__in=lot_ids).select_related('item__base_uom', 'bin__warehouse').order_by('created_at'):
        acc, rej = available(lot), balance(lot, 'rejected')
        if acc > 0 or rej > 0:
            lots.append({'id': str(lot.pk), 'lotNo': lot.document_no, 'itemId': str(lot.item_id), 'item': lot.item.name, 'uom': lot.item.base_uom.code,
                         'bin': f'{lot.bin.warehouse.code} / {lot.bin.code}', 'batch': lot.batch, 'heat': lot.heat,
                         'availableQty': svc._q(acc), 'rejectedQty': svc._q(rej), 'quarantineQty': svc._q(balance(lot, 'quarantine'))})
    receipts = m.FreeIssueReceipt.objects.filter(family=fam).select_related('item__base_uom', 'bin__warehouse', 'lot', 'created_by').order_by('-created_at')
    returns = m.FreeIssueReturn.objects.filter(family=fam).select_related('item__base_uom', 'lot', 'created_by').order_by('-created_at')
    statements = m.FreeIssueReconciliation.objects.filter(family=fam).select_related('created_by').order_by('-as_of', '-created_at')
    p = sch.project
    bins = Bin.objects.filter(warehouse__project=p, is_active=True, warehouse__status='active').select_related('warehouse').order_by('warehouse__code', 'code')
    open_rev = m.FreeIssueSchedule.objects.filter(family=fam, status__in=svc.OPEN).first()
    last = statements.filter(status='approved').first()
    return {'family': str(fam), 'project': {'id': str(p.pk), 'code': p.code, 'name': p.name, 'entityId': str(p.entity_id)},
            'department': sch.department, 'agreementRef': sch.agreement_ref, 'clause': sch.clause, 'depot': sch.depot,
            'current': schedule_out(cur, authz) if cur else None, 'openRevision': schedule_out(open_rev, authz) if open_rev else None,
            'revisions': [{'id': str(s.pk), 'documentNo': s.document_no, 'revision': s.revision, 'status': s.status, 'approvedAt': s.approved_at}
                          for s in m.FreeIssueSchedule.objects.filter(family=fam).order_by('-revision')],
            'position': _pos(rows), 'asOf': as_of,
            'receipts': [_receipt_out(r, authz) for r in receipts[:200]],
            'returns': [{'id': str(r.pk), 'documentNo': r.document_no, 'item': r.item.name, 'uom': r.item.base_uom.code, 'lotNo': r.lot.document_no,
                         'qty': svc._q(r.qty), 'condition': r.condition, 'acknowledgementNo': r.acknowledgement_no, 'returnDate': r.return_date,
                         'reason': r.reason, 'createdBy': _name(r.created_by), 'createdAt': r.created_at} for r in returns[:200]],
            'statements': [_statement_row(s) for s in statements[:100]],
            'lastApprovedRecovery': f'{last.total_recovery:f}' if last else '0.00', 'lastApprovedAsOf': last.as_of if last else None,
            'lots': lots, 'bins': [{'id': str(b.pk), 'label': f'{b.warehouse.code} / {b.code}'} for b in bins],
            'permissions': {'receive': bool(cur) and can('receive'), 'returnClient': can('return_client'),
                            'revise': bool(cur) and not open_rev and can('create_draft'),
                            'statement': bool(cur) and can('create_draft') and not statements.filter(status__in=svc.OPEN).exists(),
                            'export': can('export')}}


# ---- register --------------------------------------------------------------------------------------------------------
class _CreateSchedule:
    @idempotent
    def post(self, request, pk):
        authz, p = _project(request, pk)
        d = _valid(ScheduleIn, request.data)
        sch = svc.schedule_create(request.user, p, department=d.get('department', ''), agreement_ref=d.get('agreement_ref', ''),
                                  clause=d.get('clause', ''), depot=d.get('depot', ''), lines=d.get('lines'), authz=authz)
        return Response(schedule_out(sch, authz), status=201)


@api_view(['GET', 'POST'])
def register(request, pk):
    if request.method == 'POST':
        return _CreateSchedule().post(request, pk)
    authz, p = _project(request, pk)
    fams = []
    seen = set()
    for sch in m.FreeIssueSchedule.objects.filter(project=p).exclude(status='cancelled').order_by('-revision', '-created_at'):
        if sch.family in seen:continue
        seen.add(sch.family)
        cur = svc.current(sch.family)
        _, rows = svc.position(sch.family)
        last = m.FreeIssueReconciliation.objects.filter(family=sch.family, status='approved').order_by('-as_of', '-approved_at').first()
        fams.append({'family': str(sch.family), 'department': sch.department, 'agreementRef': sch.agreement_ref, 'clause': sch.clause,
                     'status': cur.status if cur else sch.status, 'revision': cur.revision if cur else sch.revision,
                     'latestStatus': sch.status, 'documentNo': (cur or sch).document_no, 'scheduleId': str((cur or sch).pk),
                     'materials': _pos(rows), 'lastStatement': _statement_row(last) if last else None,
                     'flags': sorted({f for r in rows for f, on in [('UNACCOUNTED', Decimal(r['unaccountedQty']) > 0),
                                                                    ('SHORT_RECEIVED', Decimal(r['shortReceivedQty']) > 0),
                                                                    ('BEYOND_AGREED', Decimal(r['receivedQty']) > Decimal(r['agreedQty']))] if on})})
    probe = m.FreeIssueSchedule(org_id=p.org_id, entity_id=p.entity_id, project=p)
    items = Item.objects.filter(org=p.org, is_active=True).select_related('base_uom').order_by('name')
    return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name}, 'agreements': fams, 'generatedAt': timezone.now(),
                     'items': [{'id': str(i.pk), 'code': i.code, 'name': i.name, 'uom': i.base_uom.code} for i in items],
                     'permissions': {'create': authz.can('free_issue', 'create_draft', probe).allowed}})


# ---- schedules ---------------------------------------------------------------------------------------------------------
@api_view(['GET', 'PATCH'])
def schedule(request, pk):
    authz, sch = _doc(request, m.FreeIssueSchedule, pk)
    if request.method == 'PATCH':
        d = _valid(ScheduleIn, request.data)
        sch = svc.schedule_update(request.user, sch, d.get('expectedVersion'), data=d, authz=authz)
    return Response(schedule_out(sch, authz))


@api_view(['POST'])
def schedule_transition(request, pk):
    authz, sch = _doc(request, m.FreeIssueSchedule, pk)
    d = _valid(TransitionIn, request.data)
    sch = svc.schedule_transition(request.user, sch, d['action'], d['expectedVersion'], d.get('note', ''), authz=authz)
    return Response(schedule_out(sch, authz))


class _Revise:
    @idempotent
    def post(self, request, pk):
        authz, sch = _doc(request, m.FreeIssueSchedule, pk)
        new = svc.schedule_create(request.user, sch.project, department=sch.department, agreement_ref=sch.agreement_ref, clause=sch.clause,
                                  depot=sch.depot, base=sch, authz=authz)
        return Response(schedule_out(new, authz), status=201)


@api_view(['POST'])
def schedule_revise(request, pk):
    return _Revise().post(request, pk)


# ---- agreement (family) ----------------------------------------------------------------------------------------------
@api_view(['GET'])
def agreement(request, family):
    authz, sch = _agreement(request, family)
    as_of = serializers.DateField().to_internal_value(request.query_params['asOf']) if request.query_params.get('asOf') else None
    return Response(agreement_out(sch, authz, as_of))


class _Receive:
    @idempotent
    def post(self, request, family):
        authz, sch = _agreement(request, family)
        d = _valid(ReceiptIn, request.data)
        r = svc.receive(request.user, sch.family, authz=authz, **d)
        return Response(_receipt_out(r, authz), status=201)


@api_view(['POST'])
def receipts(request, family):
    return _Receive().post(request, family)


class _Return:
    @idempotent
    def post(self, request, family):
        authz, sch = _agreement(request, family)
        d = _valid(ReturnIn, request.data)
        r = svc.return_to_client(request.user, sch.family, authz=authz, **d)
        return Response({'id': str(r.pk), 'documentNo': r.document_no, 'qty': svc._q(r.qty)}, status=201)


@api_view(['POST'])
def returns(request, family):
    return _Return().post(request, family)


# ---- statements ------------------------------------------------------------------------------------------------------
def statement_out(s, authz):
    figures, total = svc.live_figures(s)
    prev = svc.previous_recovery(s) if s.status != 'approved' else (
        m.FreeIssueReconciliation.objects.filter(family=s.family, status='approved', as_of__lte=s.as_of).exclude(pk=s.pk)
        .filter(approved_at__lt=s.approved_at).order_by('-as_of', '-approved_at').first())
    prev_total = prev.total_recovery if prev else Decimal('0')
    lines = []
    for l in s.lines.select_related('item__base_uom').order_by('item__name'):
        lines.append({'id': str(l.pk), 'itemId': str(l.item_id), 'itemCode': l.item.code, 'item': l.item.name, 'uom': l.item.base_uom.code,
                      'theoreticalQty': svc._q(l.theoretical_qty), 'norm': l.norm, **figures.get(str(l.item_id), {})})
    sch = s.schedule
    return {'id': str(s.pk), 'documentNo': s.document_no, 'status': s.status, 'version': s.version, 'family': str(s.family),
            'projectId': str(s.project_id), 'project': s.project.code, 'entityId': str(s.entity_id), 'department': sch.department,
            'agreementRef': sch.agreement_ref, 'scheduleNo': f'{sch.document_no} rev {sch.revision}', 'asOf': s.as_of, 'basis': s.basis,
            'frozen': s.status not in svc.EDITABLE, 'fingerprint': s.fingerprint, 'totalRecovery': f'{total:f}',
            'previousRecovery': f'{prev_total:f}', 'previousStatement': prev.document_no if prev else None,
            'incrementalRecovery': f'{svc._money(total - prev_total):f}', 'approvedAt': s.approved_at, 'createdAt': s.created_at,
            'createdBy': _name(s.created_by), 'editable': s.status in svc.EDITABLE and authz.can('free_issue', 'edit_draft', s).allowed,
            'actions': _actions(authz, s), 'lines': lines, 'history': engine.history(s),
            'permissions': {'export': authz.can('free_issue', 'export', s).allowed}}


class _CreateStatement:
    @idempotent
    def post(self, request, family):
        authz, sch = _agreement(request, family)
        d = _valid(StatementIn, request.data)
        s = svc.recon_create(request.user, sch.family, as_of=d.get('as_of') or timezone.localdate(), basis=d.get('basis', ''),
                             lines=d.get('lines') or [], authz=authz)
        return Response(statement_out(s, authz), status=201)


@api_view(['POST'])
def statements(request, family):
    return _CreateStatement().post(request, family)


@api_view(['GET', 'PATCH'])
def statement(request, pk):
    authz, s = _doc(request, m.FreeIssueReconciliation, pk)
    if request.method == 'PATCH':
        d = _valid(StatementIn, request.data)
        s = svc.recon_update(request.user, s, d.get('expectedVersion'), data=d, authz=authz)
    return Response(statement_out(s, authz))


@api_view(['POST'])
def statement_transition(request, pk):
    authz, s = _doc(request, m.FreeIssueReconciliation, pk)
    d = _valid(TransitionIn, request.data)
    s = svc.recon_transition(request.user, s, d['action'], d['expectedVersion'], d.get('note', ''), authz=authz)
    return Response(statement_out(s, authz))


def _stream(name, head, cols, rows):
    def content():
        buf = io.StringIO();w = csv.writer(buf)
        for k, v in head:w.writerow([csv_text(k), csv_text(v)])
        w.writerow([lbl for _, lbl in cols])
        yield '﻿' + buf.getvalue();buf.seek(0);buf.truncate(0)
        for r in rows:
            w.writerow([csv_text(r.get(k)) if isinstance(r.get(k), str) and not _num(r.get(k)) else r.get(k) for k, _ in cols])
            yield buf.getvalue();buf.seek(0);buf.truncate(0)
    resp = StreamingHttpResponse(content(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{name}.csv"';resp['Cache-Control'] = 'private, no-store'
    return resp


def _num(v):
    try:
        Decimal(v);return True
    except Exception:
        return False


STATEMENT_COLS = [('itemCode', 'Code'), ('item', 'Material'), ('uom', 'Base UOM'), ('agreedQty', 'Agreed qty'), ('receivedQty', 'Received from department'),
                  ('consumedQty', 'Net consumed'), ('returnedToClientQty', 'Returned to department'), ('onHandQty', 'On hand'), ('inTransitQty', 'In transit'),
                  ('theoreticalQty', 'Theoretical requirement'), ('norm', 'Norm / basis'), ('wastagePct', 'Permissible wastage %'), ('allowableQty', 'Allowable consumption'),
                  ('excessQty', 'Excess consumption'), ('unaccountedQty', 'Unaccounted'), ('issueRate', 'Issue rate'), ('penalRate', 'Penal rate'),
                  ('valueAtIssueRate', 'Consumed value at issue rate'), ('recovery', 'Recovery')]


@api_view(['GET'])
def statement_export(request, pk):
    authz, s = _doc(request, m.FreeIssueReconciliation, pk)
    if not authz.can('free_issue', 'export', s).allowed:raise Http404
    d = statement_out(s, authz)
    audit('free_issue.statement_exported', s, actor=request.user)
    head = [('Report', 'Free-issue material reconciliation'), ('Statement', f"{s.document_no} ({s.status})"), ('Project', s.project.code),
            ('Department', d['department']), ('Agreement', d['agreementRef']), ('Schedule', d['scheduleNo']), ('As of', s.as_of.isoformat()),
            ('Basis', s.basis), ('Total recovery to date', d['totalRecovery']), ('Previous approved recovery', d['previousRecovery']),
            ('Recovery this statement', d['incrementalRecovery']), ('Fingerprint', s.fingerprint or 'live (draft)')]
    return _stream(s.document_no.replace('/', '-'), head, STATEMENT_COLS, d['lines'])


POSITION_COLS = [('itemCode', 'Code'), ('item', 'Material'), ('uom', 'Base UOM'), ('agreedQty', 'Agreed qty'), ('vouchers', 'Vouchers'),
                 ('voucherQty', 'Voucher qty'), ('receivedQty', 'Received qty'), ('shortReceivedQty', 'Short received'), ('balanceToReceive', 'Balance to receive'),
                 ('issuedQty', 'Issued to WBS'), ('siteReturnedQty', 'Returned from site'), ('consumedQty', 'Net consumed'),
                 ('returnedToClientQty', 'Returned to department'), ('acceptedQty', 'On hand accepted'), ('quarantineQty', 'On hand quarantine'),
                 ('holdQty', 'On hand hold'), ('rejectedQty', 'On hand rejected'), ('inTransitQty', 'In transit'), ('unaccountedQty', 'Unaccounted'),
                 ('issueRate', 'Issue rate'), ('valueAtIssueRate', 'Consumed value at issue rate')]


@api_view(['GET'])
def agreement_export(request, family):
    authz, sch = _agreement(request, family, 'export')
    as_of = serializers.DateField().to_internal_value(request.query_params['asOf']) if request.query_params.get('asOf') else None
    _, rows = svc.position(sch.family, as_of=as_of)
    audit('free_issue.register_exported', sch, actor=request.user)
    head = [('Report', 'Client free-issue material register'), ('Project', sch.project.code), ('Department', sch.department),
            ('Agreement', sch.agreement_ref), ('As of', as_of.isoformat() if as_of else timezone.localtime().strftime('%d %b %Y %H:%M IST')),
            ('Basis', 'Client-owned stock at zero book value; consumption = posted issues − site returns')]
    return _stream(f'free-issue-{sch.project.code}-{sch.agreement_ref}'.replace('/', '-'), head, POSITION_COLS, _pos(rows))
