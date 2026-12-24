"""SL-01–07 scoped client billing API. Out-of-scope records are concealed (404); every write carries expectedVersion."""
import csv
import json
from decimal import Decimal

from django.db import transaction
from django.http import Http404, HttpResponse
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import Project, Site
from core.services import DomainError, audit
from projects.models import ClientAgreement, BillOfQuantities, PriceVariationClaim, ContractAdvance
from workflow import engine
from . import services as svc
from .models import (SalesOrder, ClientMeasurement, RaBill, BillSubmission, ClientCertificate, WithheldItem, ClientReceipt, ReceiptReversal,
                     ReceivableEvent, BILLING_MODELS, RECEIPT_MODES, DEDUCTIONS)

s = svc.s
D = dict(max_digits=18, decimal_places=3)
M = dict(max_digits=18, decimal_places=2)


def safe(v):
    v = '' if v is None else str(v)
    return "'" + v if v.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else v


def csv_response(name, header, rows):
    r = HttpResponse(content_type='text/csv; charset=utf-8')
    r['Content-Disposition'] = f'attachment; filename="{name}.csv"'
    r.write('﻿')
    w = csv.writer(r)
    w.writerow(header)
    for row in rows: w.writerow([safe(v) for v in row])
    return r


def files(obj):
    return [{'id': str(f.pk), 'filename': f.filename, 'revision': f.revision, 'contentType': f.content_type, 'size': f.size} for f in svc.proof_files(obj)]


class Base(ScopedViewSetMixin, viewsets.ViewSet):
    model = None
    related = ('entity', 'project', 'created_by')

    def qs(self): return self.model.objects.filter(org=self.request.user.org).select_related(*self.related)
    def _get(self, pk): return self.get_object_or_404(self.qs(), pk)

    def agreement(self, pk, act='view', resource=None):
        a = ClientAgreement.objects.filter(pk=pk, org=self.request.user.org).select_related('project', 'tender').first()
        if not a or not self.authz.check(resource or self.resource, act, entity_id=a.entity_id, project_id=a.project_id).allowed: raise Http404
        return a

    def project(self, pk):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check(self.resource, 'view', entity_id=p.entity_id, project_id=p.pk).allowed: raise Http404
        return p

    def filtered(self, act='view'):
        qs = self.scope_filter(self.qs(), act)
        q = self.request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('agreement'): qs = qs.filter(agreement_id=q['agreement'])
        term = q.get('search', '').strip()
        if term: qs = qs.filter(document_no__icontains=term)
        return qs.order_by('-created_at', 'pk')

    def common(self, o):
        return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status, 'version': o.version, 'entityId': str(o.entity_id),
                'projectId': str(o.project_id), 'project': o.project.name, 'projectCode': o.project.code, 'createdBy': svc.who(o.created_by),
                'createdAt': o.created_at, 'company': {'name': o.entity.name, 'address': o.entity.address, 'city': o.entity.city, 'state': o.entity.state, 'gstin': o.entity.gstin, 'pan': o.entity.pan},
                'permittedTransitions': svc.transitions(o, self.authz, self.request.user),
                'canEdit': o.status in svc.EDITABLE and o.created_by_id == self.request.user.pk and self.authz.can(o.RESOURCE, 'edit_draft', o).allowed}

    def approvals(self, o): return engine.history(o)


class Act(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')


# ---- SL-01 ----------------------------------------------------------------------------------------------------------
class OrderLineIn(serializers.Serializer):
    code = serializers.CharField(max_length=40)
    description = serializers.CharField(max_length=4000)
    uom = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    qty = serializers.DecimalField(required=False, **D)
    rate = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)
    weightPct = serializers.DecimalField(max_digits=6, decimal_places=3, required=False)
    group = serializers.CharField(max_length=120, required=False, allow_blank=True, default='')


class OrderIn(serializers.Serializer):
    agreementId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    billingModel = serializers.ChoiceField(choices=BILLING_MODELS, source='billing_model', required=False)
    clientName = serializers.CharField(max_length=200, source='client_name', required=False, allow_blank=True)
    clientDivision = serializers.CharField(max_length=200, source='client_division', required=False, allow_blank=True)
    clientGstin = serializers.CharField(max_length=15, source='client_gstin', required=False, allow_blank=True)
    contractRef = serializers.CharField(max_length=200, source='contract_ref', required=False, allow_blank=True)
    orderDate = serializers.DateField(source='order_date', required=False)
    gstPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='gst_pct', required=False)
    paymentTermsDays = serializers.IntegerField(min_value=0, max_value=365, source='payment_terms_days', required=False)
    deductionRates = serializers.DictField(child=serializers.DecimalField(max_digits=5, decimal_places=2), source='deduction_rates', required=False)
    terms = serializers.CharField(required=False, allow_blank=True)
    revisionReason = serializers.CharField(max_length=1000, source='revision_reason', required=False, allow_blank=True)
    lines = OrderLineIn(many=True, required=False)


def order_line_out(l):
    return {'id': str(l.pk), 'key': l.key, 'code': l.code, 'description': l.description, 'uom': l.uom, 'qty': s(l.qty), 'rate': s(l.rate), 'amount': s(l.amount), 'group': l.group}


class SalesOrderViewSet(Base):
    resource = 'sales_order'
    model = SalesOrder
    related = ('entity', 'project', 'created_by', 'agreement', 'boq')

    def out(self, o, detail=False):
        d = {**self.common(o), 'agreementId': str(o.agreement_id), 'agreementNo': o.agreement.agreement_no, 'revision': o.revision, 'billingModel': o.billing_model,
             'clientName': o.client_name, 'clientDivision': o.client_division, 'clientGstin': o.client_gstin, 'contractRef': o.contract_ref, 'orderDate': o.order_date,
             'gstPct': s(o.gst_pct), 'paymentTermsDays': o.payment_terms_days, 'total': s(o.total), 'approvedAt': o.approved_at,
             'canRevise': o.status == 'approved' and self.authz.can(o.RESOURCE, 'create_draft', o).allowed}
        if detail:
            measured = svc._measured_by_line(o.agreement)
            billed = svc._billed_by_line(o.agreement)
            d.update({'deductionRates': o.deduction_rates, 'terms': o.terms, 'revisionReason': o.revision_reason, 'boqNo': o.boq.document_no if o.boq_id else None,
                      'supersedesId': str(o.supersedes_id) if o.supersedes_id else None, 'contractValue': s(o.agreement.contract_value),
                      'lines': [{**order_line_out(l), 'measuredQty': s(measured.get(l.key, svc.Z)), 'billedQty': s(billed.get(l.key, svc.Z))} for l in o.lines.all()],
                      'revisions': [{'id': str(x.pk), 'revision': x.revision, 'status': x.status, 'total': s(x.total), 'reason': x.revision_reason, 'approvedAt': x.approved_at}
                                    for x in SalesOrder.objects.filter(agreement=o.agreement).order_by('revision')],
                      'approvals': self.approvals(o), 'files': files(o)})
        return d

    def list(self, request): return Response({'items': [self.out(o) for o in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        p = self.project(request.query_params.get('project'))
        out = []
        for a in ClientAgreement.objects.filter(project=p, status='approved').select_related('tender'):
            boq = BillOfQuantities.objects.filter(agreement=a, status='approved').first()
            order = SalesOrder.objects.filter(agreement=a).exclude(status__in=['cancelled', 'rejected']).order_by('-revision').first()
            out.append({'id': str(a.pk), 'agreementNo': a.agreement_no, 'loaNo': a.loa_no, 'authority': a.tender.authority, 'contractValue': s(a.contract_value),
                        'boq': {'id': str(boq.pk), 'documentNo': boq.document_no, 'total': s(boq.total), 'lines': boq.lines.count()} if boq else None,
                        'orderId': str(order.pk) if order else None, 'orderStatus': order.status if order else None,
                        'contractMode': getattr(getattr(p, 'profile', None), 'contract_mode', 'ITEM_RATE')})
        dummy = SalesOrder(org=p.org, entity=p.entity, project=p, created_by=request.user, updated_by=request.user)
        return Response({'agreements': out, 'defaultRates': svc.DEFAULT_RATES, 'deductions': [{'code': c, 'label': l, 'basis': b} for c, l, b in DEDUCTIONS],
                         'canCreate': p.status != 'closed' and self.authz.can(self.resource, 'create_draft', dummy).allowed})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = OrderIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        if not d.get('agreementId'): raise DomainError('Choose the client agreement', field_errors={'agreementId': ['Required']})
        a = self.agreement(d.pop('agreementId'), 'create_draft')
        rows = [dict(x) for x in d.pop('lines', [])]
        return Response(self.out(svc.order_create(request.user, self.authz, a, d, rows), True), status=201)

    def partial_update(self, request, pk=None):
        ser = OrderIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        rows = [dict(x) for x in d.pop('lines')] if 'lines' in d else None
        d.pop('agreementId', None)
        return Response(self.out(svc.order_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d, rows), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.order_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))

    @action(detail=True, methods=['post'])
    def revise(self, request, pk=None):
        reason = str(request.data.get('reason', ''))
        return Response(self.out(svc.order_revise(request.user, self.authz, self._get(pk), reason), True), status=201)

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        rows = []
        for o in self.filtered('export'):
            for l in o.lines.all(): rows.append([o.document_no, o.revision, o.status, o.project.code, o.client_name, o.billing_model, l.code, l.description, l.uom, s(l.qty), s(l.rate), s(l.amount)])
        return csv_response('sales-orders', ['Order', 'Revision', 'Status', 'Project', 'Client', 'Billing model', 'Line', 'Description', 'Unit', 'Qty', 'Rate', 'Amount'], rows)


# ---- joint measurements -----------------------------------------------------------------------------------------------
class MeasureRow(serializers.Serializer):
    description = serializers.CharField(max_length=300)
    nos = serializers.DecimalField(required=False, allow_null=True, **D)
    length = serializers.DecimalField(required=False, allow_null=True, **D)
    breadth = serializers.DecimalField(required=False, allow_null=True, **D)
    depth = serializers.DecimalField(required=False, allow_null=True, **D)


class MeasureIn(serializers.Serializer):
    agreementId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    lineKey = serializers.CharField(max_length=40, source='line_key', required=False)
    measuredOn = serializers.DateField(source='measured_on', required=False)
    location = serializers.CharField(max_length=300, required=False)
    chainage = serializers.CharField(max_length=60, required=False, allow_blank=True)
    rows = MeasureRow(many=True, required=False)
    qty = serializers.DecimalField(required=False, **D)
    jointRef = serializers.CharField(max_length=200, source='joint_ref', required=False)
    clientWitness = serializers.CharField(max_length=200, source='client_witness', required=False, allow_blank=True)
    remarks = serializers.CharField(required=False, allow_blank=True)


class MeasurementViewSet(Base):
    resource = 'client_measurement'
    model = ClientMeasurement
    related = ('entity', 'project', 'created_by', 'agreement', 'site', 'verified_by')

    def out(self, m, detail=False):
        al = m.allocations.filter(active=True).select_related('bill').first()
        d = {**self.common(m), 'agreementId': str(m.agreement_id), 'agreementNo': m.agreement.agreement_no, 'lineKey': m.line_key, 'line': m.line_snapshot,
             'measuredOn': m.measured_on, 'location': m.location, 'chainage': m.chainage, 'qty': s(m.qty), 'jointRef': m.joint_ref, 'site': m.site.name if m.site_id else None,
             'verifiedAt': m.verified_at, 'verifiedBy': svc.who(m.verified_by), 'billId': str(al.bill_id) if al else None, 'billNo': f'{al.bill.document_no} · RA {al.bill.ra_no}' if al else None}
        if detail: d.update({'rows': m.rows, 'clientWitness': m.client_witness, 'remarks': m.remarks, 'siteId': str(m.site_id) if m.site_id else None, 'approvals': self.approvals(m), 'files': files(m)})
        return d

    def filtered(self, act='view'):
        qs = super().filtered(act)
        if self.request.query_params.get('unbilled') == 'true': qs = qs.filter(status='approved').exclude(allocations__active=True)
        return qs

    def list(self, request): return Response({'items': [self.out(m) for m in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        p = self.project(request.query_params.get('project'))
        out = []
        for a in ClientAgreement.objects.filter(project=p, status='approved'):
            o = svc.current_order(a)
            if not o: continue
            measured = svc._measured_by_line(a, ('in_review', 'approved'))
            out.append({'id': str(a.pk), 'agreementNo': a.agreement_no, 'orderNo': o.document_no, 'orderRevision': o.revision, 'billingModel': o.billing_model,
                        'lines': [{**order_line_out(l), 'measuredQty': s(measured.get(l.key, svc.Z)), 'balanceQty': s(l.qty - measured.get(l.key, svc.Z))} for l in o.lines.all()]})
        dummy = ClientMeasurement(org=p.org, entity=p.entity, project=p, created_by=request.user, updated_by=request.user)
        pending = SalesOrder.objects.filter(project=p, status__in=('draft', 'in_review', 'returned')).order_by('-updated_at')
        return Response({'agreements': out, 'sites': [{'id': str(x.pk), 'name': x.name} for x in p.sites.filter(is_active=True)],
                         'approvedAgreements': ClientAgreement.objects.filter(project=p, status='approved').count(),
                         'pendingOrders': [{'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status} for o in pending[:5]],
                         'canCreate': p.status != 'closed' and self.authz.can(self.resource, 'create_draft', dummy).allowed})

    def _data(self, d, project_id):
        sid = d.pop('siteId', None)
        if sid:
            site = Site.objects.filter(pk=sid, project_id=project_id).first()
            if not site: raise DomainError('Site must belong to the project', field_errors={'siteId': ['Invalid']})
            d['site'] = site
        if 'rows' in d: d['rows'] = [dict(r) for r in d['rows']]
        return d

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = MeasureIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        for f in ('agreementId', 'lineKey', 'measuredOn', 'location', 'jointRef'):
            if f not in request.data: raise DomainError('Agreement, line, date, location and joint reference are required', field_errors={f: ['Required']})
        a = self.agreement(d.pop('agreementId'), 'create_draft')
        return Response(self.out(svc.measure_create(request.user, self.authz, a, self._data(d, a.project_id)), True), status=201)

    def partial_update(self, request, pk=None):
        ser = MeasureIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('agreementId', None)
        m = self._get(pk)
        return Response(self.out(svc.measure_update(request.user, self.authz, m, d.pop('expectedVersion', None), self._data(d, m.project_id)), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.measure_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        rows = [[m.document_no, m.status, m.project.code, m.line_snapshot.get('code'), m.line_snapshot.get('description'), s(m.qty), m.line_snapshot.get('uom'),
                 m.measured_on, m.location, m.chainage, m.joint_ref] for m in self.filtered('export')]
        return csv_response('joint-measurements', ['Measurement', 'Status', 'Project', 'Line', 'Description', 'Qty', 'Unit', 'Measured on', 'Location', 'Chainage', 'Joint ref'], rows)


# ---- SL-02/03/04 running bills --------------------------------------------------------------------------------------
class ExtraDed(serializers.Serializer):
    code = serializers.ChoiceField(choices=svc.MANUAL_DEDUCTIONS)
    amount = serializers.DecimalField(**M)
    reason = serializers.CharField(max_length=500)


class BillIn(serializers.Serializer):
    agreementId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=['ra', 'final'], required=False)
    billDate = serializers.DateField(source='bill_date', required=False)
    periodFrom = serializers.DateField(source='period_from', required=False, allow_null=True)
    periodTo = serializers.DateField(source='period_to', required=False, allow_null=True)
    measurementIds = serializers.ListField(child=serializers.UUIDField(), source='measurement_ids', required=False)
    withheldIds = serializers.ListField(child=serializers.UUIDField(), source='withheld_ids', required=False)
    pvClaimIds = serializers.ListField(child=serializers.UUIDField(), source='pv_claim_ids', required=False)
    extraDeductions = ExtraDed(many=True, source='extra_deductions', required=False)
    remarks = serializers.CharField(required=False, allow_blank=True)


def submission_out(x):
    if not x: return None
    return {'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'version': x.version, 'submittedOn': x.submitted_on, 'recipient': x.recipient,
            'office': x.recipient_office, 'letterRef': x.letter_ref, 'mode': x.mode, 'packetHash': x.packet_hash, 'acknowledgedOn': x.acknowledged_on, 'ackRef': x.ack_ref,
            'returnedOn': x.returned_on, 'returnReason': x.return_reason, 'returnRef': x.return_ref, 'nextRevisionId': str(x.next_revision_id) if x.next_revision_id else None,
            'history': x.history, 'evidence': x.evidence}


def json_dec(v): return {k: (str(x) if isinstance(x, Decimal) else x) for k, x in v.items()}


class RaBillViewSet(Base):
    resource = 'ra_bill'
    model = RaBill
    related = ('entity', 'project', 'created_by', 'agreement', 'order')

    def out(self, b, detail=False):
        sub = BillSubmission.objects.filter(bill=b).first()
        can_dispatch = self.authz.can('ra_bill', 'dispatch', b).allowed
        d = {**self.common(b), 'agreementId': str(b.agreement_id), 'agreementNo': b.agreement.agreement_no, 'client': b.order.client_name, 'orderNo': b.order.document_no,
             'orderRevision': b.order.revision, 'raNo': b.ra_no, 'revision': b.revision, 'kind': b.kind, 'billDate': b.bill_date, 'periodFrom': b.period_from, 'periodTo': b.period_to,
             'gross': s(b.gross), 'priorGross': s(b.prior_gross), 'cumulativeGross': s(b.cumulative_gross), 'pvAmount': s(b.pv_amount), 'gstAmount': s(b.gst_amount),
             'invoiceTotal': s(b.invoice_total), 'deductionTotal': s(b.deduction_total), 'netReceivable': s(b.net_receivable),
             'submission': submission_out(sub),
             'canDispatch': b.status == 'approved' and not sub and can_dispatch,
             'canAcknowledge': bool(sub) and sub.status == 'submitted' and can_dispatch,
             'canReturn': bool(sub) and sub.status in ('submitted', 'acknowledged') and can_dispatch and not b.certificates.exclude(status__in=['cancelled', 'rejected']).exists(),
             'canCertify': bool(sub) and sub.status in ('submitted', 'acknowledged') and self.authz.can('client_certificate', 'create_draft', b).allowed
                           and not b.certificates.exclude(status__in=['cancelled', 'rejected', 'superseded']).exists()}
        if detail:
            try:
                live = b.abstract_snapshot if b.status not in svc.EDITABLE + ('in_review',) and b.abstract_snapshot else svc.abstract(b)
            except DomainError as e:
                live = {'error': str(e)}
            d.update({'lines': [{'lineKey': l.line_key, 'code': l.code, 'description': l.description, 'uom': l.uom, 'group': l.group, 'rate': s(l.rate),
                                 'rateRevision': l.rate_order_revision, 'orderedQty': s(l.ordered_qty), 'priorQty': s(l.prior_qty), 'currentQty': s(l.current_qty),
                                 'reclaimedQty': s(l.reclaimed_qty), 'cumulativeQty': s(l.cumulative_qty), 'priorAmount': s(l.prior_amount), 'currentAmount': s(l.current_amount),
                                 'cumulativeAmount': s(l.cumulative_amount), 'sources': l.sources} for l in b.lines.all()],
                      'deductions': b.deductions, 'extraDeductions': b.extra_deductions, 'taxable': s(b.taxable), 'gstPct': s(b.gst_pct), 'pvClaims': b.pv_claims,
                      'measurementIds': [str(x) for x in b.allocations.filter(active=True).values_list('measurement_id', flat=True)],
                      'withheldIds': [str(x) for x in WithheldItem.objects.filter(reclaimed_by=b, status='open').values_list('pk', flat=True)],
                      'abstract': live, 'abstractHash': b.abstract_hash, 'remarks': b.remarks, 'approvedAt': b.approved_at,
                      'supersedesId': str(b.supersedes_id) if b.supersedes_id else None,
                      'revisions': [{'id': str(x.pk), 'revision': x.revision, 'status': x.status, 'netReceivable': s(x.net_receivable)} for x in RaBill.objects.filter(agreement=b.agreement, ra_no=b.ra_no).order_by('revision')],
                      'certificates': [{'id': str(c.pk), 'documentNo': c.document_no, 'certNo': c.cert_no, 'status': c.status, 'netCertified': s(c.net_certified)} for c in b.certificates.order_by('created_at')],
                      'client': {'name': b.order.client_name, 'division': b.order.client_division, 'gstin': b.order.client_gstin, 'contractRef': b.order.contract_ref},
                      'company': {'name': b.entity.name, 'address': b.entity.address, 'city': b.entity.city, 'state': b.entity.state, 'gstin': b.entity.gstin, 'pan': b.entity.pan},
                      'agreement': {'agreementNo': b.agreement.agreement_no, 'loaNo': b.agreement.loa_no, 'contractValue': s(b.agreement.contract_value), 'name': b.project.name},
                      'approvals': self.approvals(b), 'files': files(b),
                      'einvoice': {'irn': b.irn, 'ackNo': b.irn_ack_no, 'ackDate': b.irn_ack_date, 'signedQr': b.irn_signed_qr,
                                   'canRecord': b.status == 'approved' and not b.irn and can_dispatch}})
        return d

    def list(self, request): return Response({'items': [self.out(b) for b in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['get', 'post'])
    def einvoice(self, request, pk=None):
        # ⭐ GET: NIC IRP schema JSON for upload; POST: record IRN / ack / signed QR returned by the IRP
        from . import einvoice as ei
        b = self._get(pk)
        if request.method == 'GET': return Response(ei.payload(b))
        if not self.authz.can('ra_bill', 'dispatch', b).allowed: raise DomainError('Not allowed', code='FORBIDDEN', status=403)
        if b.status != 'approved': raise DomainError('Only an approved bill can carry an IRN', code='NOT_APPROVED', status=409)
        ei.record(b, request.data)
        audit('ra_bill.irn_recorded', b, actor=request.user, data={'irn': b.irn, 'ackNo': b.irn_ack_no})
        return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def available(self, request):
        a = self.agreement(request.query_params.get('agreement'))
        bill = request.query_params.get('bill')
        ms = ClientMeasurement.objects.filter(agreement=a, status='approved').filter(self.authz.scope_q('client_measurement', 'view'))
        ms = ms.exclude(allocations__active=True) if not bill else ms.exclude(pk__in=ClientMeasurement.objects.filter(allocations__active=True).exclude(allocations__bill_id=bill))
        ws = WithheldItem.objects.filter(agreement=a, status='open').select_related('certificate')
        ws = ws.filter(reclaimed_by__isnull=True) if not bill else ws.filter(reclaimed_by__isnull=True) | ws.filter(reclaimed_by_id=bill)
        used = {c for b in RaBill.objects.filter(agreement=a, status__in=svc.LIVE_BILL).exclude(pk=bill) for c in b.pv_claims} if bill else {c for b in RaBill.objects.filter(agreement=a, status__in=svc.LIVE_BILL) for c in b.pv_claims}
        order = svc.current_order(a)
        return Response({'order': {'id': str(order.pk), 'documentNo': order.document_no, 'revision': order.revision, 'gstPct': s(order.gst_pct), 'deductionRates': order.deduction_rates} if order else None,
                         'measurements': [{'id': str(m.pk), 'documentNo': m.document_no, 'lineKey': m.line_key, 'line': m.line_snapshot, 'qty': s(m.qty), 'measuredOn': m.measured_on,
                                           'location': m.location, 'jointRef': m.joint_ref} for m in ms.order_by('measured_on')],
                         'withheld': [{'id': str(w.pk), 'certificateNo': w.certificate.document_no, 'code': w.code, 'description': w.description, 'qty': s(w.qty), 'uom': w.uom,
                                       'amount': s(w.amount), 'reason': w.reason} for w in ws.distinct()],
                         'pvClaims': [{'id': str(c.pk), 'documentNo': c.document_no, 'period': c.period, 'amount': s(c.amount)} for c in PriceVariationClaim.objects.filter(project=a.project, status='approved') if str(c.pk) not in used],
                         'advances': [{'id': str(x.pk), 'documentNo': x.document_no, 'kind': x.kind, 'amount': s(x.amount)} for x in ContractAdvance.objects.filter(project=a.project, status='approved')]})

    def _write(self, d):
        if 'extra_deductions' in d: d['extra_deductions'] = [{'code': x['code'], 'amount': s(x['amount']), 'reason': x['reason']} for x in d['extra_deductions']]
        for k in ('measurement_ids', 'withheld_ids', 'pv_claim_ids'):
            if k in d: d[k] = [str(x) for x in d[k]]
        return d

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = BillIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        if not d.get('agreementId') or not d.get('bill_date'): raise DomainError('Agreement and bill date are required', field_errors={'billDate': ['Required']})
        a = self.agreement(d.pop('agreementId'), 'create_draft')
        return Response(self.out(svc.bill_create(request.user, self.authz, a, self._write(d)), True), status=201)

    def partial_update(self, request, pk=None):
        ser = BillIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('agreementId', None)
        return Response(self.out(svc.bill_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), self._write(d)), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.bill_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))

    @action(detail=True, methods=['post'], url_path='dispatch')
    def submit_to_client(self, request, pk=None):
        class Body(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            submittedOn = serializers.DateField()
            recipient = serializers.CharField(max_length=200)
            recipientOffice = serializers.CharField(max_length=300)
            letterRef = serializers.CharField(max_length=200)
            mode = serializers.ChoiceField(choices=['hand_delivery', 'speed_post', 'email', 'portal'], default='hand_delivery')
        ser = Body(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        svc.dispatch(request.user, self.authz, self._get(pk), d['expectedVersion'], {'submitted_on': d['submittedOn'], 'recipient': d['recipient'],
                     'recipient_office': d['recipientOffice'], 'letter_ref': d['letterRef'], 'mode': d['mode']})
        return Response(self.out(self._get(pk), True))

    def _sub(self, pk):
        b = self._get(pk)
        x = BillSubmission.objects.filter(bill=b).first()
        if not x: raise DomainError('This bill revision is not submitted', code='NOT_SUBMITTED', status=409)
        return b, x

    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        class Body(serializers.Serializer):
            submissionVersion = serializers.IntegerField(min_value=1)
            on = serializers.DateField()
            ref = serializers.CharField(max_length=200)
        ser = Body(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        b, x = self._sub(pk)
        svc.acknowledge(request.user, self.authz, x, d['submissionVersion'], d['on'], d['ref'])
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'], url_path='client-return')
    def client_return(self, request, pk=None):
        class Body(serializers.Serializer):
            submissionVersion = serializers.IntegerField(min_value=1)
            on = serializers.DateField()
            reason = serializers.CharField(max_length=4000)
            ref = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
        ser = Body(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        b, x = self._sub(pk)
        n = svc.client_return(request.user, self.authz, x, d['submissionVersion'], d['on'], d['reason'], d['ref'])
        return Response(self.out(n, True), status=201)

    @action(detail=True, methods=['get'])
    def packet(self, request, pk=None):
        b, x = self._sub(pk)
        return Response({'packet': x.packet, 'packetHash': x.packet_hash, 'verified': svc.digest(x.packet) == x.packet_hash})

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        rows = [[b.document_no, b.ra_no, b.revision, b.status, b.project.code, b.order.client_name, b.bill_date, s(b.prior_gross), s(b.gross), s(b.cumulative_gross),
                 s(b.pv_amount), s(b.gst_amount), s(b.invoice_total), s(b.deduction_total), s(b.net_receivable)] for b in self.filtered('export')]
        return csv_response('running-bills', ['Bill', 'RA', 'Revision', 'Status', 'Project', 'Client', 'Bill date', 'Up to previous', 'This bill', 'Cumulative',
                                              'Price variation', 'GST', 'Invoice total', 'Deductions', 'Net receivable'], rows)


# ---- SL-05 certificates -----------------------------------------------------------------------------------------------
class CertLineIn(serializers.Serializer):
    lineKey = serializers.CharField(max_length=40)
    certifiedQty = serializers.DecimalField(**D)
    withheldReason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default='')


class CertIn(serializers.Serializer):
    billId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    certNo = serializers.CharField(max_length=100, source='cert_no', required=False)
    certDate = serializers.DateField(source='cert_date', required=False)
    certifiedByName = serializers.CharField(max_length=200, source='certified_by_name', required=False)
    correctsId = serializers.UUIDField(source='corrects_id', required=False, allow_null=True)
    correctionReason = serializers.CharField(source='correction_reason', required=False, allow_blank=True)
    remarks = serializers.CharField(required=False, allow_blank=True)
    lines = CertLineIn(many=True, required=False)
    overrides = serializers.DictField(required=False)


class CertificateViewSet(Base):
    resource = 'client_certificate'
    model = ClientCertificate
    related = ('entity', 'project', 'created_by', 'agreement', 'bill', 'submission', 'bill__order')

    def out(self, c, detail=False):
        col = svc.collected(c)
        d = {**self.common(c), 'agreementId': str(c.agreement_id), 'agreementNo': c.agreement.agreement_no, 'billId': str(c.bill_id), 'billNo': c.bill.document_no,
             'raNo': c.bill.ra_no, 'billRevision': c.bill.revision, 'client': c.bill.order.client_name, 'certNo': c.cert_no, 'certDate': c.cert_date,
             'certifiedByName': c.certified_by_name, 'submittedGross': s(c.bill.gross), 'certifiedGross': s(c.certified_gross), 'withheldGross': s(c.withheld_gross),
             'netCertified': s(c.net_certified), 'retentionHeld': s(c.retention_held), 'collected': s(col), 'outstanding': s(svc.outstanding(c)), 'dueDate': c.due_date,
             'correctsId': str(c.corrects_id) if c.corrects_id else None, 'partial': c.withheld_gross > 0,
             'canCorrect': c.status == 'approved' and col == 0 and self.authz.can(c.RESOURCE, 'create_draft', c).allowed}
        if detail:
            d.update({'lines': [{'lineKey': l.line_key, 'code': l.code, 'description': l.description, 'uom': l.uom, 'rate': s(l.rate), 'submittedQty': s(l.submitted_qty),
                                 'certifiedQty': s(l.certified_qty), 'withheldQty': s(l.withheld_qty), 'withheldReason': l.withheld_reason, 'certifiedAmount': s(l.certified_amount),
                                 'withheldAmount': s(l.withheld_amount)} for l in c.lines.all()],
                      'pvAmount': s(c.pv_amount), 'gstAmount': s(c.gst_amount), 'deductions': c.deductions, 'deductionTotal': s(c.deduction_total), 'remarks': c.remarks,
                      'correctionReason': c.correction_reason, 'submittedDeductions': c.bill.deductions, 'submittedNet': s(c.bill.net_receivable),
                      'withheld': [{'id': str(w.pk), 'code': w.code, 'qty': s(w.qty), 'uom': w.uom, 'amount': s(w.amount), 'reason': w.reason, 'status': w.status,
                                    'reclaimedBy': w.reclaimed_by.document_no if w.reclaimed_by_id else None, 'closedNote': w.closed_note} for w in c.withheld_items.select_related('reclaimed_by')],
                      'collections': [{'receiptId': str(a.receipt_id), 'receiptNo': a.receipt.document_no, 'amount': s(a.amount), 'kind': a.kind, 'appliedOn': a.applied_on,
                                       'effective': a.effective and a.active} for a in c.receipt_allocations.select_related('receipt')],
                      'events': [{'kind': e.kind, 'on': e.on, 'entries': e.entries, 'total': s(e.debit_total)} for e in c.ar_events.order_by('at')],
                      'approvals': self.approvals(c), 'files': files(c)})
        return d

    def filtered(self, act='view'):
        qs = super().filtered(act)
        if self.request.query_params.get('outstanding') == 'true': qs = [c for c in qs.filter(status='approved') if svc.outstanding(c) > 0]
        return qs

    def list(self, request): return Response({'items': [self.out(c) for c in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    def _bill(self, pk):
        b = RaBill.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('ra_bill', 'view')).first()
        if not b: raise Http404
        return b

    def _data(self, d):
        if 'lines' in d: d['lines'] = [dict(x) for x in d['lines']]
        if 'corrects_id' in d and d['corrects_id']: d['corrects_id'] = str(d['corrects_id'])
        return d

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = CertIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        for f in ('billId', 'certNo', 'certDate', 'certifiedByName'):
            if f not in request.data: raise DomainError('Bill, certificate number, date and certifying engineer are required', field_errors={f: ['Required']})
        b = self._bill(d.pop('billId'))
        return Response(self.out(svc.cert_create(request.user, self.authz, b, self._data(d)), True), status=201)

    def partial_update(self, request, pk=None):
        ser = CertIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('billId', None); d.pop('corrects_id', None)
        return Response(self.out(svc.cert_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), self._data(d)), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.cert_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))

    @action(detail=False, methods=['get'])
    def withheld(self, request):
        qs = WithheldItem.objects.filter(certificate__org=request.user.org).filter(self.authz.scope_q('client_certificate', 'view', entity_field='certificate__entity_id',
                                                                                                    project_field='project_id', site_field='certificate__site_id', owner_field='certificate__created_by_id'))
        if request.query_params.get('project'): qs = qs.filter(project_id=request.query_params['project'])
        if request.query_params.get('status'): qs = qs.filter(status=request.query_params['status'])
        return Response({'items': [{'id': str(w.pk), 'certificateId': str(w.certificate_id), 'certificateNo': w.certificate.document_no, 'certNo': w.certificate.cert_no,
                                    'project': w.project.name, 'code': w.code, 'description': w.description, 'qty': s(w.qty), 'uom': w.uom, 'amount': s(w.amount), 'reason': w.reason,
                                    'status': w.status, 'reclaimedBy': w.reclaimed_by.document_no if w.reclaimed_by_id else None, 'closedNote': w.closed_note, 'at': w.at,
                                    'canWriteOff': w.status == 'open' and not w.reclaimed_by_id and self.authz.can('client_certificate', 'approve', w.certificate).allowed}
                                   for w in qs.select_related('certificate', 'project', 'reclaimed_by').order_by('-at')]})

    @action(detail=False, methods=['post'], url_path=r'withheld/(?P<wid>[^/.]+)/write-off')
    def write_off(self, request, wid=None):
        w = WithheldItem.objects.filter(pk=wid, certificate__org=request.user.org).select_related('certificate').first()
        if not w or not self.authz.can('client_certificate', 'view', w.certificate).allowed: raise Http404
        svc.withheld_close(request.user, self.authz, w, str(request.data.get('note', '')))
        return Response({'ok': True})

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        rows = [[c.document_no, c.cert_no, c.cert_date, c.status, c.project.code, c.bill.document_no, c.bill.ra_no, s(c.bill.gross), s(c.certified_gross), s(c.withheld_gross),
                 s(c.deduction_total), s(c.net_certified), s(svc.collected(c)), s(svc.outstanding(c)), c.due_date] for c in self.filtered('export')]
        return csv_response('client-certificates', ['Certificate', 'Client cert no', 'Cert date', 'Status', 'Project', 'Bill', 'RA', 'Submitted value', 'Certified value',
                                                    'Withheld value', 'Deductions', 'Net certified', 'Collected', 'Outstanding', 'Due date'], rows)


# ---- SL-07 receipts -------------------------------------------------------------------------------------------------
class AllocIn(serializers.Serializer):
    certificateId = serializers.UUIDField()
    amount = serializers.DecimalField(**M)


class ReceiptIn(serializers.Serializer):
    agreementId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    bankRef = serializers.CharField(max_length=100, source='bank_ref', required=False)
    receivedOn = serializers.DateField(source='received_on', required=False)
    amount = serializers.DecimalField(required=False, **M)
    mode = serializers.ChoiceField(choices=RECEIPT_MODES, required=False)
    bankAccount = serializers.CharField(max_length=200, source='bank_account', required=False)
    payer = serializers.CharField(max_length=200, required=False, allow_blank=True)
    remarks = serializers.CharField(required=False, allow_blank=True)
    duplicateNote = serializers.CharField(max_length=1000, source='duplicate_note', required=False, allow_blank=True)
    allocations = AllocIn(many=True, required=False)


class ReceiptViewSet(Base):
    resource = 'client_receipt'
    model = ClientReceipt
    related = ('entity', 'project', 'created_by', 'agreement', 'duplicate_of', 'posted_by', 'reconciled_by')

    def out(self, r, detail=False):
        az = self.authz
        d = {**self.common(r), 'agreementId': str(r.agreement_id), 'agreementNo': r.agreement.agreement_no, 'bankRef': r.bank_ref, 'receivedOn': r.received_on,
             'amount': s(r.amount), 'mode': r.mode, 'bankAccount': r.bank_account, 'payer': r.payer, 'allocated': s(r.allocated), 'onAccount': s(r.on_account),
             'creditApplied': s(r.credit_applied), 'creditAvailable': s(r.on_account - r.credit_applied) if r.status == 'posted' else '0',
             'duplicateOf': {'id': str(r.duplicate_of_id), 'documentNo': r.duplicate_of.document_no, 'status': r.duplicate_of.status} if r.duplicate_of_id else None,
             'duplicateNote': r.duplicate_note, 'postedAt': r.posted_at, 'postedBy': svc.who(r.posted_by), 'reconciledOn': r.reconciled_on, 'statementRef': r.statement_ref,
             'reversedAt': r.reversed_at,
             'canReconcile': r.status == 'posted' and not r.reconciled_on and az.can(r.RESOURCE, 'reconcile', r).allowed,
             'canCredit': r.status == 'posted' and r.on_account > r.credit_applied and az.can(r.RESOURCE, 'credit', r).allowed,
             'canReverse': r.status == 'posted' and not r.reversals.exclude(status__in=['cancelled', 'rejected']).exists() and az.can(r.RESOURCE, 'create_draft', r).allowed}
        if detail:
            d.update({'remarks': r.remarks, 'reconciledBy': svc.who(r.reconciled_by),
                      'allocations': [{'id': str(a.pk), 'certificateId': str(a.certificate_id), 'certificateNo': a.certificate.document_no, 'certNo': a.certificate.cert_no,
                                       'amount': s(a.amount), 'kind': a.kind, 'effective': a.effective, 'active': a.active, 'appliedOn': a.applied_on}
                                      for a in r.allocations.select_related('certificate').order_by('at')],
                      'reversals': [{'id': str(v.pk), 'documentNo': v.document_no, 'status': v.status, 'version': v.version, 'reason': v.reason,
                                     'permittedTransitions': svc.transitions(v, az, self.request.user), 'approvals': engine.history(v)} for v in r.reversals.order_by('created_at')],
                      'events': [{'kind': e.kind, 'on': e.on, 'entries': e.entries, 'total': s(e.debit_total)} for e in r.ar_events.order_by('at')],
                      'approvals': self.approvals(r), 'files': files(r)})
        return d

    def list(self, request): return Response({'items': [self.out(r) for r in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        a = self.agreement(request.query_params.get('agreement'))
        certs = [c for c in ClientCertificate.objects.filter(agreement=a, status='approved').select_related('bill') if svc.outstanding(c) > 0]
        return Response({'certificates': [{'id': str(c.pk), 'documentNo': c.document_no, 'certNo': c.cert_no, 'raNo': c.bill.ra_no, 'netCertified': s(c.net_certified),
                                           'outstanding': s(svc.outstanding(c)), 'dueDate': c.due_date} for c in certs], 'modes': RECEIPT_MODES})

    @action(detail=False, methods=['get'])
    def agreements(self, request):
        """Agreements with an approved order, authorised by the receipt grant (accounts users need no measurement access)."""
        p = self.project(request.query_params.get('project'))
        out = []
        for a in ClientAgreement.objects.filter(project=p, status='approved'):
            o = svc.current_order(a)
            if o: out.append({'id': str(a.pk), 'agreementNo': a.agreement_no, 'orderNo': o.document_no, 'orderRevision': o.revision, 'client': o.client_name})
        dummy = ClientReceipt(org=p.org, entity=p.entity, project=p, created_by=request.user, updated_by=request.user)
        return Response({'agreements': out, 'canCreate': p.status != 'closed' and self.authz.can(self.resource, 'create_draft', dummy).allowed})

    @action(detail=False, methods=['get'], url_path='check-ref')
    def check_ref(self, request):
        k = svc.key_of(request.query_params.get('ref', ''))
        e = request.query_params.get('entity')
        hit = ClientReceipt.objects.filter(org=request.user.org, entity_id=e, bank_ref_key=k).exclude(status__in=['cancelled', 'rejected']).first() if k and e else None
        return Response({'duplicate': bool(hit), 'documentNo': hit.document_no if hit and self.authz.can(hit.RESOURCE, 'view', hit).allowed else None, 'status': hit.status if hit else None})

    def _data(self, d):
        if 'allocations' in d: d['allocations'] = [{'certificateId': str(x['certificateId']), 'amount': s(x['amount'])} for x in d['allocations']]
        return d

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = ReceiptIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        for f in ('agreementId', 'bankRef', 'receivedOn', 'amount', 'bankAccount'):
            if f not in request.data: raise DomainError('Agreement, bank reference, date, amount and account are required', field_errors={f: ['Required']})
        a = self.agreement(d.pop('agreementId'), 'create_draft')
        return Response(self.out(svc.receipt_create(request.user, self.authz, a, self._data(d)), True), status=201)

    def partial_update(self, request, pk=None):
        ser = ReceiptIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('agreementId', None)
        return Response(self.out(svc.receipt_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), self._data(d)), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.receipt_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))

    @action(detail=True, methods=['post'], url_path='apply-credit')
    def apply_credit(self, request, pk=None):
        class Body(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            certificateId = serializers.UUIDField()
            amount = serializers.DecimalField(**M)
        ser = Body(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        r = self._get(pk)
        c = ClientCertificate.objects.filter(pk=d['certificateId'], agreement=r.agreement).first()
        if not c: raise DomainError('Choose a certificate of this agreement', code='CERT_NOT_ELIGIBLE', status=409)
        return Response(self.out(svc.apply_credit(request.user, self.authz, r, d['expectedVersion'], c, d['amount']), True))

    @action(detail=True, methods=['post'])
    def reconcile(self, request, pk=None):
        class Body(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            on = serializers.DateField()
            statementRef = serializers.CharField(max_length=200)
        ser = Body(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.reconcile(request.user, self.authz, self._get(pk), d['expectedVersion'], d['on'], d['statementRef']), True))

    @action(detail=True, methods=['post'])
    def reversal(self, request, pk=None):
        svc.reversal_create(request.user, self.authz, self._get(pk), str(request.data.get('reason', '')))
        return Response(self.out(self._get(pk), True), status=201)

    @action(detail=True, methods=['post'], url_path=r'reversals/(?P<rid>[^/.]+)/transitions')
    def reversal_transitions(self, request, pk=None, rid=None):
        r = self._get(pk)
        v = ReceiptReversal.objects.filter(pk=rid, receipt=r).first()
        if not v: raise Http404
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        svc.reversal_transition(request.user, self.authz, v, d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        rows = [[r.document_no, r.status, r.project.code, r.bank_ref, r.received_on, r.mode, s(r.amount), s(r.allocated), s(r.on_account), s(r.credit_applied),
                 r.reconciled_on, r.statement_ref, r.duplicate_of.document_no if r.duplicate_of_id else ''] for r in self.filtered('export')]
        return csv_response('client-receipts', ['Receipt', 'Status', 'Project', 'Bank ref', 'Received on', 'Mode', 'Amount', 'Allocated', 'On account', 'Credit applied',
                                                'Reconciled on', 'Statement ref', 'Duplicate of'], rows)


# ---- SL-06 MIS --------------------------------------------------------------------------------------------------------
class SalesMisViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'sales_mis'

    def _agreements(self, act='view'):
        q = self.request.query_params
        qs = ClientAgreement.objects.filter(org=self.request.user.org, status='approved').filter(self.authz.scope_q('sales_mis', act)).select_related('project', 'tender')
        if q.get('project'): qs = qs.filter(project_id=q['project'])
        if q.get('entity'): qs = qs.filter(entity_id=q['entity'])
        return qs.order_by('project__code')

    def _params(self):
        class P(serializers.Serializer):
            date_from = serializers.DateField(required=False)
            date_to = serializers.DateField(required=False)
        q = self.request.query_params
        p = P(data={k: v for k, v in {'date_from': q.get('from'), 'date_to': q.get('to')}.items() if v}); p.is_valid(raise_exception=True)
        d = p.validated_data
        if d.get('date_from') and d.get('date_to') and d['date_from'] > d['date_to']: raise DomainError('From date is after the to date')
        return d.get('date_from'), d.get('date_to')

    def list(self, request):
        f, t = self._params()
        return Response(svc.mis(self._agreements(), f, t))

    @action(detail=False, methods=['get'])
    def drilldown(self, request):
        a = ClientAgreement.objects.filter(pk=request.query_params.get('agreement'), org=request.user.org).first()
        if not a or not self.authz.check('sales_mis', 'view', entity_id=a.entity_id, project_id=a.project_id).allowed: raise Http404
        kind = request.query_params.get('kind', 'certified')
        f, t = self._params()
        rows = []
        if kind == 'billed':
            qs = RaBill.objects.filter(agreement=a, status__in=svc.SUBMITTED_BILL).filter(self.authz.scope_q('ra_bill', 'view'))
            if f: qs = qs.filter(bill_date__gte=f)
            if t: qs = qs.filter(bill_date__lte=t)
            rows = [{'id': str(b.pk), 'link': f'/sales/running-bills/{b.pk}', 'documentNo': b.document_no, 'date': b.bill_date, 'label': f'RA {b.ra_no} rev {b.revision}', 'amount': s(b.gross)} for b in qs]
        elif kind in ('certified', 'outstanding', 'retention'):
            qs = ClientCertificate.objects.filter(agreement=a, status='approved').filter(self.authz.scope_q('client_certificate', 'view'))
            if kind == 'certified':
                if f: qs = qs.filter(cert_date__gte=f)
                if t: qs = qs.filter(cert_date__lte=t)
            val = {'certified': lambda c: c.certified_gross, 'outstanding': svc.outstanding, 'retention': lambda c: c.retention_held}[kind]
            rows = [{'id': str(c.pk), 'link': f'/sales/certified/{c.pk}', 'documentNo': c.document_no, 'date': c.cert_date, 'label': f'Cert {c.cert_no}', 'amount': s(val(c)),
                     'dueDate': c.due_date, 'bucket': svc.bucket(c.due_date, svc.business_date())} for c in qs if val(c) > 0]
        elif kind == 'collected':
            from .models import ReceiptAllocation
            qs = ReceiptAllocation.objects.filter(receipt__agreement=a, receipt__status='posted', effective=True, active=True).select_related('receipt', 'certificate')
            qs = qs.filter(receipt__in=ClientReceipt.objects.filter(self.authz.scope_q('client_receipt', 'view')))
            if f: qs = qs.filter(applied_on__gte=f)
            if t: qs = qs.filter(applied_on__lte=t)
            rows = [{'id': str(x.receipt_id), 'link': f'/sales/collections/{x.receipt_id}', 'documentNo': x.receipt.document_no, 'date': x.applied_on,
                     'label': f'{x.kind} → {x.certificate.document_no}', 'amount': s(x.amount)} for x in qs]
        else:
            raise DomainError('Unknown drill-down')
        return Response({'kind': kind, 'items': rows})

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        f, t = self._params()
        data = svc.mis(self._agreements('export'), f, t)
        keys = ['projectCode', 'agreementNo', 'client', 'ordered', 'billed', 'certified', 'withheldOpen', 'retentionHeld', 'collected', 'onAccountBalance', 'outstanding', 'backlog']
        rows = [[r[k] for k in keys] + [r['ageing'][b['key']] for b in data['buckets']] for r in data['rows']]
        return csv_response('sales-mis', ['Project', 'Agreement', 'Client', 'Ordered', 'Billed (bill date)', 'Certified (cert date)', 'Withheld open', 'Retention held',
                                          'Collected (receipt date)', 'On-account balance', 'Outstanding', 'Backlog'] + [b['label'] for b in data['buckets']], rows)
