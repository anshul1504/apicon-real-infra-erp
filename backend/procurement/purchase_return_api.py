"""Scoped PR-08 commands and separately authorised gate/credit queues."""
from decimal import Decimal

from django.core import signing
from django.db.models import Q
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import AuditEvent
from core.services import DomainError
from vendors.models import Vendor
from workflow import engine
from . import purchase_returns as svc
from .models import PurchaseReturn, PurchaseReturnPass, PurchaseReturnCredit, StockLot
from .receipt_api import q


def page(qs, request, output):
    """Keyset pagination is applied after the caller's RBAC scope."""
    cursor = request.query_params.get('cursor')
    if cursor:
        class Cursor(serializers.Serializer):
            at = serializers.DateTimeField()
            id = serializers.UUIDField()
        try:
            value = signing.loads(cursor, salt='supplier-return-cursor')
            s = Cursor(data=value)
            s.is_valid(raise_exception=True)
            value = s.validated_data
        except (signing.BadSignature, serializers.ValidationError, TypeError, ValueError):
            raise DomainError('Invalid list cursor', code='INVALID_CURSOR')
        qs = qs.filter(Q(created_at__lt=value['at']) | Q(created_at=value['at'], pk__lt=value['id']))
    try:
        limit = int(request.query_params.get('limit', 100))
    except ValueError:
        raise DomainError('Page size must be an integer')
    if not 1 <= limit <= 100:
        raise DomainError('Page size must be between 1 and 100')
    rows = list(qs.order_by('-created_at', '-pk')[:limit + 1])
    more = len(rows) > limit
    rows = rows[:limit]
    cursor = signing.dumps({'at': rows[-1].created_at.isoformat(), 'id': str(rows[-1].pk)}, salt='supplier-return-cursor') if more else None
    return Response({'items': [output(row) for row in rows], 'nextCursor': cursor})


class LineIn(serializers.Serializer):
    lotId = serializers.PrimaryKeyRelatedField(queryset=StockLot.objects.all(), source='lot')
    condition = serializers.ChoiceField(choices=['accepted', 'rejected'])
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))


class ReturnIn(serializers.Serializer):
    vendorId = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), source='vendor')
    reason = serializers.CharField(max_length=500)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    lines = LineIn(many=True, allow_empty=False)


class DecisionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    expectedVersion = serializers.IntegerField(min_value=1)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class PassIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    vehicle = serializers.CharField(max_length=40)
    driverName = serializers.CharField(source='driver_name', max_length=100)
    dispatchRef = serializers.CharField(source='dispatch_ref', max_length=100)
    validFrom = serializers.DateTimeField(source='valid_from')
    validUntil = serializers.DateTimeField(source='valid_until')


class CreditIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    creditNoteNo = serializers.CharField(source='credit_note_no', max_length=100)
    creditDate = serializers.DateField(source='credit_date')
    creditedAmount = serializers.DecimalField(source='credited_amount', max_digits=18, decimal_places=2, min_value=Decimal('0'))
    varianceReason = serializers.CharField(source='variance_reason', required=False, allow_blank=True, max_length=500)
    correctionReason = serializers.CharField(source='correction_reason', required=False, allow_blank=True, max_length=500)


def qs():
    return PurchaseReturn.objects.select_related('vendor', 'project', 'created_by').prefetch_related(
        'lines__lot__item', 'lines__lot__uom', 'lines__lot__bin__warehouse', 'lines__lot__receipt_line__receipt', 'passes')


def transitions(obj, authz, editable_states, posted_action='approved'):
    acts = []
    if obj.status in editable_states and authz.can(obj.RESOURCE, 'submit', obj).allowed:
        acts.append('submit')
    if obj.status == 'in_review' and engine.eligible_task(obj, authz.user, authz)[0]:
        acts.extend(['approve', 'return', 'reject'])
    return acts


def pass_row(obj, authz):
    can_cancel = obj.status == 'active' and authz.can('purchase_return', 'submit', obj).allowed
    can_verify = (obj.status == 'active' and authz.can(obj.RESOURCE, 'verify', obj).allowed and
                  obj.purchase_return.created_by_id != authz.user.pk)
    return {
        'id': str(obj.pk), 'documentNo': obj.document_no, 'version': obj.version, 'status': obj.status,
        'entityId': str(obj.entity_id), 'projectId': str(obj.project_id), 'siteId': str(obj.site_id) if obj.site_id else None,
        'returnId': str(obj.purchase_return_id), 'returnNo': obj.purchase_return.document_no,
        'entityName': obj.entity.name, 'projectCode': obj.project.code, 'vendor': obj.purchase_return.vendor.legal_name,
        'lines': [{'id':str(l.pk),'item':l.lot.item.name,'batch':l.lot.batch,'heat':l.lot.heat,'qty':q(l.qty),'uom':l.lot.uom.code,'condition':l.condition} for l in obj.purchase_return.lines.select_related('lot__item','lot__uom')],
        'direction': obj.direction, 'vehicle': obj.vehicle, 'driverName': obj.driver_name, 'dispatchRef': obj.dispatch_ref,
        'validFrom': obj.valid_from.isoformat(), 'validUntil': obj.valid_until.isoformat(),
        'consumedAt': obj.consumed_at.isoformat() if obj.consumed_at else None, 'gateNote': obj.gate_note,
        'consumedBy': (obj.consumed_by.get_full_name() or obj.consumed_by.username) if obj.consumed_by_id else None,
        'permissions': {'edit': obj.status == 'active' and authz.can(obj.RESOURCE, 'edit_draft', obj).allowed},
        'permittedTransitions': (['dispatch'] if can_verify else []) + (['cancel'] if can_cancel else []),
    }


def credit_row(obj, authz):
    return {
        'id': str(obj.pk), 'documentNo': obj.document_no, 'version': obj.version, 'status': obj.status,
        'entityId': str(obj.entity_id), 'projectId': str(obj.project_id), 'siteId': str(obj.site_id) if obj.site_id else None,
        'returnId': str(obj.purchase_return_id), 'returnNo': obj.purchase_return.document_no,
        'vendor': obj.vendor.legal_name, 'expectedAmount': q(obj.expected_amount),
        'creditNoteNo': obj.credit_note_no, 'creditDate': obj.credit_date.isoformat() if obj.credit_date else None,
        'creditedAmount': q(obj.credited_amount) if obj.credited_amount is not None else None,
        'varianceReason': obj.variance_reason,
        'permissions': {'edit': obj.status in ('awaiting_credit', 'returned', 'rejected') and authz.can(obj.RESOURCE, 'edit_draft', obj).allowed},
        'permittedTransitions': transitions(obj, authz, ('awaiting_credit', 'returned')),
        'approvals': engine.history(obj),
    }


def return_row(obj, authz, detail=True):
    acts = transitions(obj, authz, svc.EDITABLE)
    can_submit = authz.can(obj.RESOURCE, 'submit', obj).allowed
    if obj.status in (*svc.EDITABLE, 'in_review', 'approved') and can_submit:
        acts.append('cancel')
    if obj.status == 'approved' and can_submit and not obj.passes.filter(status='active').exists():
        acts.append('create_pass')
    credit = getattr(obj, 'credit_case', None)
    data = {
        'id': str(obj.pk), 'documentNo': obj.document_no, 'status': obj.status, 'version': obj.version,
        'entityId': str(obj.entity_id), 'projectId': str(obj.project_id), 'projectCode': obj.project.code,
        'siteId': str(obj.site_id) if obj.site_id else None,
        'vendor': {'id': str(obj.vendor_id), 'name': obj.vendor.legal_name}, 'reason': obj.reason,
        'expectedCredit': q(svc.expected_credit(obj)), 'lineCount': obj.lines.count(),
        'createdAt': obj.created_at.isoformat(), 'createdBy': obj.created_by.get_full_name() or obj.created_by.username,
        'creditStatus': credit.status if credit else 'not_dispatched',
        'creditCaseId': str(credit.pk) if credit and authz.can(credit.RESOURCE, 'view', credit).allowed else None,
        'permissions': {'edit': obj.status in svc.EDITABLE and authz.can(obj.RESOURCE, 'edit_draft', obj).allowed},
        'permittedTransitions': acts,
    }
    if detail:
        data.update(notes=obj.notes, approvals=engine.history(obj),
            passes=[pass_row(p, authz) for p in obj.passes.all() if authz.can(p.RESOURCE, 'view', p).allowed],
            lines=[{'id': str(ln.pk), 'lotId': str(ln.lot_id), 'lotNo': ln.lot.document_no,
                    'grnId': str(ln.lot.origin_receipt_line.receipt_id) if authz.can('goods_receipt', 'view', ln.lot.origin_receipt_line.receipt).allowed else None, 'grnNo': ln.lot.origin_receipt_line.receipt.document_no,
                    'item': ln.lot.item.name, 'batch': ln.lot.batch, 'heat': ln.lot.heat,
                    'bin': f'{ln.lot.bin.warehouse.code} / {ln.lot.bin.code}', 'qty': q(ln.qty), 'uom': ln.lot.uom.code,
                    'condition': ln.condition, 'expectedCredit': q(svc.money(ln.qty * ln.credit_unit_value)),
                    'dispatchUnitCost': q(ln.dispatch_unit_cost) if ln.dispatch_unit_cost is not None else None,
                    'availableForReturn': q(svc.free_qty(ln.lot, ln.condition, exclude=obj.pk))}
                   for ln in obj.lines.all()])
    return data


class PurchaseReturnViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource = 'purchase_return'

    def _get(self, pk):
        return self.get_object_or_404(qs(), pk)

    def list(self, request):
        queryset = self.scope_filter(qs())
        state = request.query_params.get('status')
        if state:
            queryset = queryset.filter(status=state)
        return page(queryset, request, lambda obj: return_row(obj, self.authz, detail=False))

    def retrieve(self, request, pk=None):
        return Response(return_row(self._get(pk), self.authz))

    @idempotent
    def create(self, request):
        s = ReturnIn(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        for row in data['lines']:
            if not self.authz.can(self.resource, 'create_draft', row['lot']).allowed:
                raise Http404
        obj = svc.create(request.user, **data, authz=self.authz)
        return Response(return_row(qs().get(pk=obj.pk), self.authz), status=201)

    def partial_update(self, request, pk=None):
        class PatchIn(serializers.Serializer):
            class Qty(serializers.Serializer):
                lineId = serializers.UUIDField(source='line_id')
                qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))
            expectedVersion = serializers.IntegerField(min_value=1)
            reason = serializers.CharField(max_length=500)
            notes = serializers.CharField(required=False, allow_blank=True, max_length=5000)
            lines = Qty(many=True, required=False, allow_empty=False)
        s = PatchIn(data=request.data)
        s.is_valid(raise_exception=True)
        data = dict(s.validated_data)
        obj = svc.update(request.user, self._get(pk), data.pop('expectedVersion'), authz=self.authz, **data)
        return Response(return_row(qs().get(pk=obj.pk), self.authz))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = DecisionIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        obj = svc.transition(request.user, self._get(pk), d['action'], d['expectedVersion'], d.get('note', ''), self.authz)
        return Response(return_row(qs().get(pk=obj.pk), self.authz))

    @action(detail=True, methods=['post'], url_path='passes')
    @idempotent
    def create_pass(self, request, pk=None):
        s = PassIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        obj = svc.create_pass(request.user, self._get(pk), d.pop('expectedVersion'), authz=self.authz, **d)
        return Response(pass_row(obj, self.authz), status=201)

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        obj = self._get(pk)
        events = AuditEvent.objects.filter(object_type=obj._meta.label_lower, object_id=str(obj.pk)).order_by('at')
        return Response({'items': [{'action': e.action, 'at': e.at.isoformat(), 'actor': e.actor.get_full_name() if e.actor else '', 'reason': e.reason} for e in events]})

    @action(detail=False, methods=['get'])
    def sources(self, request):
        lots = StockLot.objects.filter(bin__is_active=True,
                                      bin__warehouse__status='active').filter(self.authz.scope_q(self.resource, 'create_draft'))
        if request.query_params.get('project'):
            lots = lots.filter(project_id=request.query_params['project'])
        items = []
        for lot in lots.select_related('item', 'uom', 'bin__warehouse', 'receipt_line__receipt__gate__po__vendor'):
            root = lot.origin_receipt_line
            if not root or root.receipt.status != 'posted': continue
            supplier = root.receipt.gate.po.vendor
            for condition in ('rejected', 'accepted'):
                available = svc.free_qty(lot, condition)
                if available > 0:
                    items.append({'lotId': str(lot.pk), 'lotNo': lot.document_no, 'version': lot.version,
                        'projectId': str(lot.project_id), 'siteId':str(lot.site_id) if lot.site_id else None,'vendorId': str(supplier.pk), 'vendor': supplier.legal_name,
                        'item': lot.item.name, 'batch': lot.batch, 'heat': lot.heat, 'bin': lot.bin.code,
                        'grnNo': root.receipt.document_no, 'condition': condition, 'available': q(available), 'uom': lot.uom.code})
        return Response({'items': items, 'nextCursor': None})


class ReturnPassViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource = 'purchase_return_pass'

    def _get(self, pk):
        return self.get_object_or_404(PurchaseReturnPass.objects.select_related('purchase_return', 'consumed_by'), pk)

    def list(self, request):
        queryset = self.scope_filter(PurchaseReturnPass.objects.select_related('purchase_return', 'consumed_by'))
        return page(queryset, request, lambda obj: pass_row(obj, self.authz))

    def retrieve(self, request, pk=None):
        return Response(pass_row(self._get(pk), self.authz))

    @action(detail=True, methods=['post'], url_path='dispatch')
    @idempotent
    def confirm_dispatch(self, request, pk=None):
        class DispatchIn(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            vehicle = serializers.CharField(max_length=40)
            driverName = serializers.CharField(source='driver_name', max_length=100)
            direction = serializers.ChoiceField(choices=['outward'])
            note = serializers.CharField(max_length=1000)
        s = DispatchIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        obj = svc.dispatch(request.user, self._get(pk), d.pop('expectedVersion'), authz=self.authz, **d)
        return Response(pass_row(obj, self.authz))

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        class CancelIn(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            note = serializers.CharField(max_length=1000)
        s = CancelIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return Response(pass_row(svc.cancel_pass(request.user, self._get(pk), d['expectedVersion'], d['note'], self.authz), self.authz))


class ReturnCreditViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource = 'purchase_return_credit'

    def _get(self, pk):
        return self.get_object_or_404(PurchaseReturnCredit.objects.select_related('purchase_return', 'vendor'), pk)

    def list(self, request):
        queryset = self.scope_filter(PurchaseReturnCredit.objects.select_related('purchase_return', 'vendor'))
        return page(queryset, request, lambda obj: credit_row(obj, self.authz))

    def retrieve(self, request, pk=None):
        return Response(credit_row(self._get(pk), self.authz))

    def partial_update(self, request, pk=None):
        s = CreditIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        obj = svc.update_credit(request.user, self._get(pk), d.pop('expectedVersion'), authz=self.authz, **d)
        return Response(credit_row(obj, self.authz))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = DecisionIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        obj = svc.credit_transition(request.user, self._get(pk), d['action'], d['expectedVersion'], d.get('note', ''), self.authz)
        return Response(credit_row(obj, self.authz))
