"""WK-01 scoped work orders and effective-dated variation proposals."""
from decimal import Decimal
from django.db import transaction
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import Project
from procurement.purchase_return_api import page
from projects.models import WbsNode, BoqLine
from vendors.models import Vendor
from workflow import engine
from . import work_orders as svc
from .common import EDITABLE, transitions, verified_qty
from .models import WorkOrder, WorkOrderVariation

q = lambda v: f'{Decimal(v).normalize():f}'


class RegisterQuery(serializers.Serializer):
    project = serializers.UUIDField(required=False)
    entity = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=['draft','returned','rejected','in_review','approved','released','closed','cancelled'], required=False)
    search = serializers.CharField(max_length=200, required=False, allow_blank=True)


class LineIn(serializers.Serializer):
    wbsId = serializers.UUIDField()
    boqLineId = serializers.UUIDField(required=False, allow_null=True)
    elementId = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)
    uom = serializers.CharField(max_length=12)
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))
    rate = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal(0))


class MilestoneIn(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    dueDate = serializers.DateField()
    pctOfValue = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100))


class WoIn(serializers.Serializer):
    projectId = serializers.UUIDField()
    vendorId = serializers.UUIDField()
    title = serializers.CharField(max_length=200)
    scope = serializers.CharField(required=False, allow_blank=True)
    startDate = serializers.DateField(source='start_date')
    endDate = serializers.DateField(source='end_date')
    retentionPct = serializers.DecimalField(source='retention_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    gstPct = serializers.DecimalField(source='gst_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    tdsPct = serializers.DecimalField(source='tds_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    advancePct = serializers.DecimalField(source='advance_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    advanceRecoveryPct = serializers.DecimalField(source='advance_recovery_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    ldRatePct = serializers.DecimalField(source='ld_rate_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    ldCapPct = serializers.DecimalField(source='ld_cap_pct', max_digits=5, decimal_places=2, min_value=Decimal(0), max_value=Decimal(100), required=False)
    paymentTermsDays = serializers.IntegerField(source='payment_terms_days', min_value=0, max_value=3650, required=False)
    dlpMonths = serializers.IntegerField(source='dlp_months', min_value=0, max_value=120, required=False)
    variationTerms = serializers.CharField(source='variation_terms', max_length=4000, required=False, allow_blank=True)
    termsNotes = serializers.CharField(source='terms_notes', max_length=8000, required=False, allow_blank=True)
    lines = LineIn(many=True, allow_empty=False)
    milestones = MilestoneIn(many=True, required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)


class VariationLineIn(serializers.Serializer):
    lineId = serializers.UUIDField(required=False)
    wbsId = serializers.UUIDField(required=False)
    description = serializers.CharField(max_length=500, required=False)
    uom = serializers.CharField(max_length=12, required=False)
    qtyAfter = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal(0))
    rateAfter = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal(0))
    rateBasis = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class VariationIn(serializers.Serializer):
    woId = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=WorkOrderVariation.KINDS)
    reason = serializers.CharField(max_length=2000)
    clientRef = serializers.CharField(source='client_ref', max_length=200, required=False, allow_blank=True)
    effectiveFrom = serializers.DateField(source='effective_from')
    lines = VariationLineIn(many=True, allow_empty=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)


class Decision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel', 'release', 'close'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')
    signedRef = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')


def wo_out(o, view, detail=False):
    can = lambda a: view.authz.can(o.RESOURCE, a, o).allowed
    final_certified=o.certificates.filter(kind='final',status='approved').exists()
    out = {'id': str(o.pk), 'documentNo': o.document_no, 'title': o.title, 'status': o.status, 'version': o.version, 'revision': o.revision,
           'entityId': str(o.entity_id), 'projectId': str(o.project_id), 'project': o.project.code, 'entity': o.entity.name,
           'contractor': o.vendor.legal_name, 'vendorId': str(o.vendor_id), 'startDate': o.start_date, 'endDate': o.end_date,
           'finalCertified':final_certified,'executionOpen':o.status=='released' and not final_certified,'total': q(o.total), 'originalTotal': q(o.original_total), 'createdAt': o.created_at, 'releasedAt': o.released_at,
           'permissions': {'attach': o.status in (*EDITABLE, 'approved') and can('edit_draft'), 'export': can('export'), 'edit': o.status in EDITABLE and can('edit_draft'), 'vary': o.status == 'released' and not final_certified and view.authz.can('wo_variation', 'create_draft', o).allowed}}
    if detail:
        acts = transitions(o, view.authz, view.request.user)
        if o.status == 'approved' and can('release'): acts.append('release')
        # Closure depends on the WK-04 final certificate, never a free-text override.
        if o.status == 'released' and can('close'): acts.append('close')
        out.update({'billTo': {'name': o.entity.name, 'address': o.entity.address, 'city': o.entity.city, 'state': o.entity.state, 'pincode': o.entity.pincode, 'gstin': o.entity.gstin, 'pan': o.entity.pan, 'email': o.entity.email, 'phone': o.entity.phone},
                    'vendorInfo': {'name': o.vendor.legal_name, 'address': o.vendor.address, 'city': o.vendor.city, 'state': o.vendor.state, 'gstin': o.vendor.gstin, 'pan': o.vendor.pan, 'code': o.vendor.document_no},
                    'projectName': o.project.name, 'releasedBy': (o.released_by.get_full_name() or o.released_by.username) if o.released_by_id else None,
                    'gstAmount': q(svc.r2(o.total * Decimal(o.gst_pct) / 100)), 'contractValue': q(o.total + svc.r2(o.total * Decimal(o.gst_pct) / 100)),
                    'scope': o.scope, 'signedFiles': o.signed_files, 'signedRef': o.signed_ref, 'variationTerms': o.variation_terms, 'termsNotes': o.terms_notes,
                    'paymentTermsDays': o.payment_terms_days, 'dlpMonths': o.dlp_months, 'approvals': engine.history(o), 'permittedTransitions': acts,
                    'lines': [{'id': str(l.pk), 'lineNo': l.line_no, 'wbsId': str(l.wbs_id), 'wbs': l.wbs.code, 'description': l.description,
                               'uom': l.uom, 'qty': q(l.qty), 'rate': q(l.rate), 'amount': q(l.amount), 'measured': q(verified_qty(l)),
                               'remaining': q(max(l.qty - verified_qty(l), Decimal(0))), 'revision': l.revision,
                               'revisions': [{'revision': r.revision_no, 'qty': q(r.qty), 'rate': q(r.rate), 'effectiveFrom': r.effective_from} for r in l.revisions.all()]} for l in o.lines.select_related('wbs').prefetch_related('revisions')],
                    'milestones': [{'name': m.name, 'dueDate': m.due_date, 'pctOfValue': q(m.pct_of_value)} for m in o.milestones.all()],
                    'variations': [variation_out(v, view) for v in o.variations.all()]})
        out.update({k: q(getattr(o, f)) for k, f in [('retentionPct', 'retention_pct'), ('gstPct', 'gst_pct'), ('tdsPct', 'tds_pct'), ('advancePct', 'advance_pct'),
                    ('advanceRecoveryPct', 'advance_recovery_pct'), ('ldRatePct', 'ld_rate_pct'), ('ldCapPct', 'ld_cap_pct')]})
    if view.request.user.party_id:
        out['permissions']={'edit':False,'attach':False,'export':False,'vary':False}
        out['permittedTransitions']=[]
        if detail:
            out['approvals']=[];out['variations']=[]
            for line in out['lines']:
                line['measured']='—';line['remaining']='—';line['revisions']=[]
    return out


def variation_out(v, view, detail=False):
    out = {'id': str(v.pk), 'woId': str(v.wo_id), 'documentNo': v.document_no, 'status': v.status, 'version': v.version,
           'kind': v.kind, 'reason': v.reason, 'clientRef': v.client_ref, 'effectiveFrom': v.effective_from, 'deltaAmount': q(v.delta_amount)}
    if detail:
        out.update({'approvals': engine.history(v), 'permittedTransitions': transitions(v, view.authz, view.request.user),
                    'permissions': {'edit': v.status in EDITABLE and view.authz.can(v.RESOURCE, 'edit_draft', v).allowed},
                    'lines': [{'lineId': str(l.line_id) if l.line_id else None, 'wbsId': str(l.wbs_id), 'description': l.description, 'uom': l.uom,
                               'qtyBefore': q(l.qty_before), 'rateBefore': q(l.rate_before), 'qtyAfter': q(l.qty_after), 'rateAfter': q(l.rate_after), 'rateBasis': l.rate_basis} for l in v.lines.all()]})
    return out


class WoViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'work_order'

    def _get(self, pk):
        return self.get_object_or_404(WorkOrder.objects.filter(org=self.request.user.org).select_related('vendor', 'project', 'entity'), pk)

    def rows(self, request):
        query = RegisterQuery(data=request.query_params); query.is_valid(raise_exception=True)
        qs = self.scope_filter(WorkOrder.objects.filter(org=request.user.org).select_related('vendor', 'project', 'entity'))
        status = request.query_params.get('status')
        if status: qs = qs.filter(status=status)
        if request.query_params.get('search'):
            from django.db.models import Q
            term = request.query_params['search'][:200]
            qs = qs.filter(Q(document_no__icontains=term) | Q(title__icontains=term) | Q(vendor__legal_name__icontains=term))
        return qs

    def list(self, request):
        return page(self.rows(request), request, lambda o: wo_out(o, self))

    @action(detail=False, methods=['get'], url_path='export')
    def export_register(self, request):
        from core.services import Forbidden
        if not any(r == self.resource and a == 'export' for _, r, a in self.authz.grants):
            raise Forbidden('Not permitted to export work orders')
        return self.csv(self.rows(request).filter(self.authz.scope_q(self.resource, 'export')).order_by('document_no'))

    @action(detail=True, methods=['get'], url_path='export')
    def export_record(self, request, pk=None):
        return self.csv([self._get(pk)])

    def csv(self, rows):
        import csv
        from django.http import HttpResponse
        from core.services import Forbidden
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="work-orders.csv"'
        response.write('\ufeff')
        writer = csv.writer(response)
        writer.writerow(['Work order', 'Project', 'Contractor', 'Status', 'Revision', 'WBS', 'Scope', 'UOM', 'Authorised qty', 'Verified qty', 'Remaining qty', 'Rate (INR)', 'Scope value before tax (INR)'])
        def safe(v):
            value = str(v)
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else value
        for o in rows:
            if not self.authz.can(o.RESOURCE, 'export', o).allowed: raise Forbidden('Not permitted to export work orders')
            for l in o.lines.select_related('wbs'):
                measured = verified_qty(l)
                writer.writerow([safe(x) for x in [o.document_no, o.project.code, o.vendor.legal_name, o.status, o.revision, l.wbs.code, l.description, l.uom,
                                                   q(l.qty), q(measured), q(max(l.qty-measured, Decimal(0))), q(l.rate), q(l.amount)]])
        return response

    def retrieve(self, request, pk=None):
        return Response(wo_out(self._get(pk), self, True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        query = RegisterQuery(data=request.query_params); query.is_valid(raise_exception=True)
        p = Project.objects.filter(pk=request.query_params.get('project'), org=request.user.org).first()
        if not p or not self.authz.check(self.resource, 'view', entity_id=p.entity_id, project_id=p.pk).allowed: raise Http404
        return Response({'contractors': [{'id': str(v.pk), 'name': v.legal_name} for v in Vendor.objects.filter(entity_id=p.entity_id, status='active', vendor_type__in=svc.CONTRACTOR_TYPES)],
                         'wbs': [{'id': str(w.pk), 'code': w.code, 'name': w.name, 'uom': w.uom.code if w.uom_id else ''} for w in WbsNode.objects.filter(project=p, is_active=True, published_at__isnull=False).select_related('uom')],
                         'boq': [{'id': str(b.pk), 'description': b.description, 'uom': b.snapshot.get('work', {}).get('uom', b.work.uom.code), 'rate': q(b.rate)} for b in BoqLine.objects.filter(boq__project=p, boq__status='approved').select_related('work__uom')],
                         'permissions': {'create': p.status != 'closed' and self.authz.check(self.resource, 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed}})

    @transaction.atomic
    def create(self, request):
        r = self._create(request)
        self._get(r.data['id'])
        return r

    @idempotent
    def _create(self, request):
        s = WoIn(data=request.data); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        p = Project.objects.filter(pk=d.pop('projectId'), org=request.user.org).first()
        if not p or not self.authz.check(self.resource, 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed: raise Http404
        v = Vendor.objects.filter(pk=d.pop('vendorId'), entity_id=p.entity_id).first()
        if not v: raise Http404
        o = svc.wo_create(request.user, self.authz, p, v, d, d.pop('lines'), d.pop('milestones', []))
        return Response(wo_out(o, self, True), status=201)

    def partial_update(self, request, pk=None):
        s = WoIn(data=request.data, partial=True); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        v = d.pop('expectedVersion', None)
        if v is None: raise serializers.ValidationError({'expectedVersion': ['Required']})
        if 'projectId' in d or 'vendorId' in d: raise serializers.ValidationError({'vendorId': ['Project and contractor are fixed']})
        o = svc.wo_update(request.user, self.authz, self._get(pk), v, d, d.pop('lines', None), d.pop('milestones', None))
        return Response(wo_out(o, self, True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = Decision(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        o = svc.wo_transition(request.user, self.authz, self._get(pk), d['action'], d['expectedVersion'], d['note'], d['signedRef'])
        return Response(wo_out(o, self, True))


class VariationViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'wo_variation'

    def _get(self, pk):
        return self.get_object_or_404(WorkOrderVariation.objects.filter(org=self.request.user.org).select_related('wo', 'project'), pk)

    def retrieve(self, request, pk=None):
        return Response(variation_out(self._get(pk), self, True))

    @transaction.atomic
    def create(self, request):
        r = self._create(request)
        self._get(r.data['id'])
        return r

    @idempotent
    def _create(self, request):
        s = VariationIn(data=request.data); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        wo_view = WoViewSet(); wo_view.request = request
        wo = wo_view._get(d.pop('woId'))
        v = svc.variation_create(request.user, self.authz, wo, d, d.pop('lines'))
        return Response(variation_out(v, self, True), status=201)

    def partial_update(self, request, pk=None):
        s = VariationIn(data=request.data, partial=True); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        ver = d.pop('expectedVersion', None)
        if ver is None: raise serializers.ValidationError({'expectedVersion': ['Required']})
        if 'woId' in d: raise serializers.ValidationError({'woId': ['Work order is fixed']})
        v = svc.variation_update(request.user, self.authz, self._get(pk), ver, d, d.pop('lines', None))
        return Response(variation_out(v, self, True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = Decision(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        v = svc.variation_transition(request.user, self.authz, self._get(pk), d['action'], d['expectedVersion'], d['note'])
        return Response(variation_out(v, self, True))
