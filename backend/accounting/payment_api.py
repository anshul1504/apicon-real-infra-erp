"""Accounts API — AC-03 customer payments (SL-07 receipts, one record), AC-04 vendor payments, AC-05 bank reconciliation."""
from django.db.models import Q, Sum
from django.http import Http404
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import LegalEntity
from core.services import DomainError, business_date
from sales.api import csv_response
from . import services as svc, payments as pay, bankreco as br
from .api import Base, Act, history, dparam, acct_ref
from .models import (GlAccount, SourceEvent, VendorPayment, BankStatement, BankStatementLine, BankMatch, BankReconciliation, Z)

M = dict(max_digits=18, decimal_places=2)


def _voucher_of(source_key):
    ev = SourceEvent.objects.filter(source_key=source_key).select_related('voucher').first()
    if not ev: return None
    return {'status': ev.status, 'error': ev.error, 'errorCode': ev.error_code,
            'voucher': {'id': str(ev.voucher_id), 'documentNo': ev.voucher.document_no} if ev.voucher_id else None}


def _blabel(b):
    if not b: return ''
    return b.name if b.kind == 'cash' else ' · '.join(x for x in [b.bank_name or b.name, f'A/c ••{b.bank_account_last4}' if b.bank_account_last4 else ''] if x)


def banks_of(entity):
    def lbl(a):  # what the accounts team recognises: bank name + last 4 digits, never the ledger code
        if a.kind == 'cash': return a.name
        return ' · '.join(x for x in [a.bank_name or a.name, f'A/c ••{a.bank_account_last4}' if a.bank_account_last4 else ''] if x)
    return [{'id': str(a.pk), 'code': a.code, 'name': a.name, 'label': lbl(a), 'kind': a.kind, 'ifsc': a.ifsc, 'bankName': a.bank_name,
             'last4': a.bank_account_last4} for a in GlAccount.objects.filter(entity=entity, kind__in=['bank', 'cash'], status='approved').order_by('code')
            if svc.account_open_on(a, business_date())]


# ---- AC-03 customer payments ---------------------------------------------------------------------------------------------
class CustomerPaymentViewSet(Base):
    """Read model over SL-07 client receipts — the same record is created from Sales or Accounts (one ledger transaction)."""
    resource = 'client_receipt'

    def list(self, request):
        from sales.models import ClientReceipt
        e = self.default_entity()
        qs = ClientReceipt.objects.filter(entity=e).select_related('agreement', 'project')
        qs = qs.filter(self.authz.scope_q('client_receipt', 'view', entity_field='entity_id', project_field='project_id', site_field=None, owner_field=None))
        q = request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('reconciled') == '0': qs = qs.filter(status='posted', reconciled_on__isnull=True)
        t = q.get('search', '').strip()
        if t: qs = qs.filter(Q(document_no__icontains=t) | Q(bank_ref__icontains=t) | Q(payer__icontains=t) | Q(agreement__agreement_no__icontains=t))
        def row(r):
            return {'id': str(r.pk), 'documentNo': r.document_no, 'status': r.status, 'project': r.project.code if r.project_id else '', 'projectId': str(r.project_id) if r.project_id else None,
                    'agreementNo': r.agreement.agreement_no, 'client': getattr(r.agreement, 'client_name', '') or '', 'bankRef': r.bank_ref, 'receivedOn': r.received_on,
                    'amount': svc.s2(r.amount), 'allocated': svc.s2(r.allocated), 'onAccount': svc.s2(r.on_account), 'mode': r.mode, 'bankAccount': r.bank_account,
                    'reconciledOn': r.reconciled_on, 'statementRef': r.statement_ref, 'ledger': _voucher_of(f'receipt:{r.pk}:post') if r.status in ('posted', 'reversed') else None}
        qs = qs.order_by('-received_on', '-created_at')
        if q.get('export') == 'csv':  # the whole filtered register, never a page
            rows = [row(r) for r in qs]
            return csv_response(f'customer-payments-{e.code}', ['Receipt', 'Project', 'Agreement', 'Bank ref', 'Received', 'Amount', 'Allocated', 'On account', 'Status', 'Voucher', 'Reconciled'],
                                [[x['documentNo'], x['project'], x['agreementNo'], x['bankRef'], x['receivedOn'], x['amount'], x['allocated'], x['onAccount'], x['status'],
                                  ((x['ledger'] or {}).get('voucher') or {}).get('documentNo', ''), x['reconciledOn'] or ''] for x in rows])
        from django.db.models import Sum
        from core.api.paging import window
        page, nxt = window(request, qs)
        rows = [row(r) for r in page]
        posted = qs.filter(status='posted')
        agg = posted.aggregate(a=Sum('amount'), o=Sum('on_account'))
        return Response({'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities(), 'items': rows, 'nextCursor': nxt, 'total': qs.count(),
                         'summary': {'posted': svc.s2(svc.r2(agg['a'] or Z)), 'onAccount': svc.s2(svc.r2(agg['o'] or Z)),
                                     'inReview': qs.filter(status='in_review').count(), 'unreconciled': posted.filter(reconciled_on__isnull=True).count(),
                                     'notInBooks': sum(1 for pk in posted.values_list('pk', flat=True) if not (_voucher_of(f'receipt:{pk}:post') or {}).get('voucher'))},
                         'canCreate': self.authz.check('client_receipt', 'create_draft', entity_id=e.pk).allowed})

    @action(detail=False, methods=['get'])
    def banks(self, request):
        """Approved bank / cash ledger accounts for the receipt form (also used by Sales)."""
        e = self.default_entity()
        return Response({'items': banks_of(e)})


# ---- AC-04 vendor payments -----------------------------------------------------------------------------------------------
class PayLineIn(serializers.Serializer):
    billId = serializers.UUIDField()
    amount = serializers.DecimalField(**M)


class AdjIn(serializers.Serializer):
    accountId = serializers.UUIDField()
    amount = serializers.DecimalField(**M)
    note = serializers.CharField(max_length=200, allow_blank=True, required=False, default='')


class VendorPaymentIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    party = serializers.ChoiceField(choices=['supplier', 'contractor'], required=False)
    vendorId = serializers.UUIDField(required=False)
    bankAccountId = serializers.UUIDField(required=False)
    payDate = serializers.DateField(required=False)
    mode = serializers.ChoiceField(choices=pay.MODES, required=False)
    onAccount = serializers.DecimalField(**M, required=False, min_value=Z)
    onAccountReason = serializers.CharField(max_length=500, required=False, allow_blank=True)
    remarks = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    poId = serializers.UUIDField(required=False, allow_null=True)
    advanceId = serializers.UUIDField(required=False, allow_null=True)
    lines = PayLineIn(many=True, required=False)
    adjustments = AdjIn(many=True, required=False)
    amountPaid = serializers.DecimalField(**M, required=False, allow_null=True, min_value=Z)  # one figure: open bills first (oldest), the rest on account
    advanceOnly = serializers.BooleanField(required=False, default=False)  # PO advance: the whole amount stays on account


class RecordPaidIn(VendorPaymentIn):
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    hasProof = serializers.BooleanField(required=False, default=False)


class ReleaseIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    reference = serializers.CharField(max_length=100)
    on = serializers.DateField(required=False)


class OutcomeIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    outcome = serializers.ChoiceField(choices=['paid', 'failed'])
    on = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class VoidIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=500)


class VendorPaymentViewSet(Base):
    model = VendorPayment
    resource = 'vendor_payment'

    def qs(self): return super().qs().select_related('vendor', 'bank_account', 'voucher', 'released_by', 'source_po')

    def out(self, p, full=False):
        d = {**self.common(p), 'party': p.party, 'vendorId': str(p.vendor_id), 'vendor': p.vendor.legal_name, 'bankAccount': acct_ref(p.bank_account),
             'bankAccountId': str(p.bank_account_id), 'payDate': p.pay_date, 'mode': p.mode, 'amount': svc.s2(p.amount), 'allocated': svc.s2(p.allocated),
             'adjustmentsTotal': svc.s2(p.adjustments_total), 'onAccount': svc.s2(p.on_account), 'clearingRef': p.clearing_ref, 'clearedOn': p.cleared_on,
             'failureReason': p.failure_reason, 'reconciledOn': p.reconciled_on,
             'voucher': {'id': str(p.voucher_id), 'documentNo': p.voucher.document_no} if p.voucher_id else None,
             'bankLabel': _blabel(p.bank_account), 'po': {'id': str(p.source_po_id), 'documentNo': p.source_po.document_no} if p.source_po_id else None,
             'utr': p.clearing_ref if p.clearing_ref != p.document_no else ''}
        if full:
            lines = []
            for L in p.lines.select_related('material_bill', 'contractor_bill', 'project'):
                b = L.material_bill or L.contractor_bill
                lines.append({'id': str(L.pk), 'billId': str(b.pk), 'documentNo': b.document_no, 'invoiceNo': b.invoice_no, 'project': L.project.code if L.project_id else '',
                              'amount': svc.s2(L.amount), 'netPayable': svc.s2(b.net_payable), 'retentionHeld': svc.s2(b.retention_amount), 'active': L.active, 'effective': L.effective,
                              'link': f'/procurement/bills/{b.pk}' if L.material_bill_id else f'/contracts/bills/{b.pk}'})
            from core.models import AuditEvent
            from files.models import FileObject
            b = p.bank_account
            quick = AuditEvent.objects.filter(object_type=p._meta.label_lower, object_id=str(p.pk), action='vendor_payment.recorded_paid').select_related('actor').first()
            po = p.source_po
            d.update({
                      'recordedPaid': {'by': svc.who(quick.actor), 'at': quick.at, 'reference': quick.reason} if quick else None,
                      'sourcePo': {'id': str(po.pk), 'documentNo': po.document_no} if po else None,
                      'proofs': [{'id': str(f.pk), 'filename': f.filename, 'contentType': f.content_type, 'docType': f.doc_type} for f in FileObject.objects.filter(
                          owner_type=p._meta.label_lower, owner_id=p.pk, status='complete', is_removed=False).order_by('-created_at')[:10]]})
            d.update({'lines': lines, 'adjustments': p.adjustments, 'onAccountReason': p.on_account_reason, 'remarks': p.remarks,
                      'attempts': [{'reference': a.reference, 'releasedOn': a.released_on, 'outcome': a.outcome, 'reason': a.reason, 'releasedBy': svc.who(a.released_by),
                                    'decidedBy': svc.who(a.decided_by), 'at': a.at, 'decidedAt': a.decided_at} for a in p.attempts.select_related('released_by', 'decided_by')],
                      'ledger': _voucher_of(f'vendor-payment:{p.pk}:paid'), 'permittedTransitions': pay.vp_transitions(p, self.authz, self.request.user),
                      'stage': self.stage(p), 'history': history(p),
                      'canEdit': p.status in svc.EDITABLE and p.created_by_id == self.request.user.pk and self.authz.can('vendor_payment', 'edit_draft', p).allowed})
        return d

    def list(self, request):
        qs = self.scope_filter(self.qs())
        q = request.query_params
        if q.get('entity'): qs = qs.filter(entity_id=q['entity'])
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('party'): qs = qs.filter(party=q['party'])
        t = q.get('search', '').strip()
        if t: qs = qs.filter(Q(document_no__icontains=t) | Q(vendor__legal_name__icontains=t) | Q(clearing_ref__icontains=t))
        rows = [self.out(p) for p in qs.order_by('-pay_date', '-created_at')[:1000]]
        if q.get('export') == 'csv':
            return csv_response('vendor-payments', ['Payment', 'Party', 'Vendor', 'Date', 'Bank', 'Mode', 'Allocated', 'Adjustments', 'On account', 'Cash paid', 'UTR', 'Status', 'Voucher'],
                                [[r['documentNo'], r['party'], r['vendor'], r['payDate'], (r['bankAccount'] or {}).get('code', ''), r['mode'], r['allocated'], r['adjustmentsTotal'],
                                  r['onAccount'], r['amount'], r['clearingRef'], r['status'], (r['voucher'] or {}).get('documentNo', '')] for r in rows])
        return Response({'items': rows, 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    def _split(self, d):
        rows = d.pop('lines', None)
        adj = d.pop('adjustments', None)
        rows = [{'billId': str(r['billId']), 'amount': r['amount']} for r in rows] if rows is not None else None
        adj = [{'accountId': str(a['accountId']), 'amount': a['amount'], 'note': a.get('note', '')} for a in adj] if adj is not None else None
        for k in ('vendorId', 'bankAccountId'):
            if d.get(k): d[k] = str(d[k])
        return rows, adj

    @idempotent
    def create(self, request):
        ser = VendorPaymentIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        d.pop('expectedVersion', None)
        po_id = d.pop('poId', None)
        adv_id = d.pop('advanceId', None)
        amt, adv_only = d.pop('amountPaid', None), d.pop('advanceOnly', False)
        rows, adj = self._split(d)
        if amt is not None and not rows: rows, d = pay.split_amount(e, d, amt, adv_only or bool(adv_id))
        p = pay.vp_create(request.user, self.authz, e, d, rows or [], adj or [])
        if po_id:  # payment raised from a PO sent for vendor payment
            from procurement.models import PurchaseOrder
            po = PurchaseOrder.objects.filter(pk=po_id, org=request.user.org, entity_id=p.entity_id, vendor_id=p.vendor_id).first()
            if po:
                type(p).objects.filter(pk=p.pk).update(source_po=po)
                if adv_id:  # advance requested on the PO: link this payment to it
                    po.advances.filter(pk=adv_id, payment__isnull=True).update(payment=p)
        return Response(self.out(self._get(p.pk), True), status=201)

    @idempotent
    @action(detail=False, methods=['post'], url_path='record-paid')
    def record_paid(self, request):
        """Accounts records a payment already made from the bank: mode, date, UTR or screenshot → paid + ledger in one step (client 2026-12-30)."""
        ser = RecordPaidIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        d.pop('expectedVersion', None)
        po_id, adv_id = d.pop('poId', None), d.pop('advanceId', None)
        ref, proof = d.pop('reference', ''), d.pop('hasProof', False)
        amt, adv_only = d.pop('amountPaid', None), d.pop('advanceOnly', False)
        rows, adj = self._split(d)
        if amt is not None and not rows: rows, d = pay.split_amount(e, d, amt, adv_only or bool(adv_id))
        from procurement.models import PurchaseOrder
        po = PurchaseOrder.objects.filter(pk=po_id, org=request.user.org, entity_id=e.pk).first() if po_id else None
        p = pay.vp_record_paid(request.user, self.authz, e, d, rows or [], adj or [], ref, proof, po=po, advance_id=adv_id)
        return Response(self.out(self._get(p.pk), True), status=201)

    @action(detail=True, methods=['post'], url_path='notify-vendor')
    def notify_vendor(self, request, pk=None):
        """Sends the payment-done mail now (the form calls it after the screenshot upload); sent once per payment."""
        from .paid_notice import send
        p = self._get(pk)
        if not self.authz.can('vendor_payment', 'view', p).allowed: raise Http404
        return Response(send(str(p.pk)))

    def partial_update(self, request, pk=None):
        ser = VendorPaymentIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        d.pop('entityId', None); d.pop('amountPaid', None); d.pop('advanceOnly', None)
        rows, adj = self._split(d)
        p = pay.vp_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d, rows, adj)
        return Response(self.out(self._get(p.pk), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        p = pay.vp_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(p.pk), True))

    @action(detail=True, methods=['post'])
    def release(self, request, pk=None):
        ser = ReleaseIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        p = pay.vp_release(request.user, self.authz, self._get(pk), d['expectedVersion'], d['reference'], d.get('on'))
        return Response(self.out(self._get(p.pk), True))

    @action(detail=True, methods=['post'])
    def outcome(self, request, pk=None):
        ser = OutcomeIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        p = pay.vp_outcome(request.user, self.authz, self._get(pk), d['expectedVersion'], d['outcome'], d.get('on'), d['reason'])
        return Response(self.out(self._get(p.pk), True))

    @action(detail=True, methods=['post'])
    def void(self, request, pk=None):
        ser = VoidIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        p = pay.vp_void(request.user, self.authz, self._get(pk), d['expectedVersion'], d['reason'])
        return Response(self.out(self._get(p.pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from vendors.models import Vendor
        e = self.default_entity()
        party = request.query_params.get('party') or 'supplier'
        if party == 'supplier':
            from procurement.models import MaterialBill
            ids = MaterialBill.objects.filter(entity=e, status='posted').values_list('vendor_id', flat=True)
        else:
            from contracts.models import ContractorBill
            ids = ContractorBill.objects.filter(entity=e, status__in=['posted', 'paid']).values_list('vendor_id', flat=True)
        keep = {x for x in [request.query_params.get('vendor')] if x}  # the vendor a PO payment request names, whatever its status
        try: vendors = list(Vendor.objects.filter(org_id=e.org_id).filter(Q(pk__in=set(ids) | keep) | Q(status__in=['approved', 'active'])).order_by('legal_name')[:1000])
        except Exception: vendors = list(Vendor.objects.filter(org_id=e.org_id).filter(Q(pk__in=set(ids)) | Q(status__in=['approved', 'active'])).order_by('legal_name')[:1000])
        adj = [{'id': str(a.pk), 'code': a.code, 'name': a.name} for a in GlAccount.objects.filter(entity=e, status='approved', posting_allowed=True)
               .exclude(kind__in=['bank', 'cash', 'control']).order_by('code')]
        return Response({'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities(), 'banks': banks_of(e), 'modes': pay.MODES,
                         'vendors': [{'id': str(v.pk), 'name': v.legal_name, 'hasOpenBills': v.pk in set(ids)} for v in vendors], 'adjustmentAccounts': adj,
                         'canCreate': self.authz.check('vendor_payment', 'create_draft', entity_id=e.pk).allowed, 'booksReady': svc.books_ready(e),
                         'canRecordPaid': all(self.authz.check('vendor_payment', a, entity_id=e.pk).allowed for a in ('create_draft', 'release', 'outcome'))})

    @action(detail=False, methods=['get'], url_path='open-items')
    def open_items(self, request):
        from vendors.models import Vendor
        q = request.query_params
        e = self.entity(q.get('entity'))
        v = Vendor.objects.filter(pk=q.get('vendor'), org_id=e.org_id).first() if q.get('vendor') else None
        if not v: raise Http404
        items = pay.open_items(e, q.get('party') or 'supplier', v, exclude_payment=q.get('payment') or None)
        return Response({'items': items, 'available': svc.s2(sum((svc.r2(i['available']) for i in items), Z)),
                         'retentionHeld': svc.s2(sum((svc.r2(i['retentionHeld']) for i in items), Z))})


# ---- AC-05 bank reconciliation ---------------------------------------------------------------------------------------------
class MatchIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    accountId = serializers.UUIDField()
    statementIds = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=50)
    ledgerIds = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=50)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class ReasonIn(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


class ChargeIn(serializers.Serializer):
    statementId = serializers.UUIDField()
    accountId = serializers.UUIDField()
    narrative = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class BankRecoViewSet(Base):
    resource = 'bank_reconciliation'
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def _acct(self, e, request):
        a = GlAccount.objects.filter(pk=request.query_params.get('account') or request.data.get('accountId'), entity=e, kind__in=['bank', 'cash']).first() \
            if (request.query_params.get('account') or (hasattr(request, 'data') and request.data.get('accountId'))) else None
        if not a: raise DomainError('Choose a bank account', field_errors={'accountId': ['Required']})
        return a

    def list(self, request):
        e = self.default_entity()
        rows = []
        for a in GlAccount.objects.filter(entity=e, kind='bank').exclude(status='cancelled').order_by('code'):
            from .models import VoucherLine
            agg = VoucherLine.objects.filter(account=a, posted=True).aggregate(d=Sum('debit'), c=Sum('credit'))
            last = BankReconciliation.objects.filter(account=a, status='approved').order_by('-period_end').first()
            rows.append({'id': str(a.pk), 'code': a.code, 'name': a.name, 'bankName': a.bank_name, 'last4': a.bank_account_last4,
                         'bookBalance': svc.s2((agg['d'] or Z) - (agg['c'] or Z)), 'unmatchedStatement': br.open_statement(a).count(),
                         'unmatchedLedger': br.open_ledger(a).count(), 'proposed': BankMatch.objects.filter(account=a, status='proposed').count(),
                         'lastReconciled': last.period_end if last else None, 'lastStatement': BankStatement.objects.filter(account=a).values_list('date_to', flat=True).first()})
        can = lambda act: self.authz.check('bank_reconciliation', act, entity_id=e.pk).allowed
        return Response({'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities(), 'accounts': rows,
                         'can': {'import': can('create_draft'), 'match': can('match'), 'accept': can('approve'), 'journal': self.authz.check('journal', 'create_draft', entity_id=e.pk).allowed},
                         'chargeAccounts': [{'id': str(a.pk), 'code': a.code, 'name': a.name} for a in GlAccount.objects.filter(entity=e, status='approved', posting_allowed=True)
                                            .filter(group__nature__in=['income', 'expense']).order_by('code')]})

    @action(detail=False, methods=['get'])
    def workspace(self, request):
        e = self.default_entity()
        a = self._acct(e, request)
        stm = BankStatementLine.objects.filter(account=a).select_related('match').order_by('-txn_date', '-id')
        if request.query_params.get('show') != 'all': stm = stm.filter(match__isnull=True)
        matches = BankMatch.objects.filter(account=a).select_related('proposed_by', 'accepted_by', 'reversed_by').prefetch_related('statement_lines', 'items__voucher_line__voucher')
        if request.query_params.get('matches') != 'all': matches = matches.exclude(status='reversed')
        return Response({'account': acct_ref(a), 'statement': [br._srow(s) for s in stm[:500]], 'ledger': [br._lrow(L) for L in br.open_ledger(a)[:500]],
                         'suggestions': br.suggest(a), 'exceptions': br.exceptions(a),
                         'matches': [{'id': str(m.pk), 'kind': m.kind, 'status': m.status, 'amount': svc.s2(m.amount), 'clearedOn': m.cleared_on, 'note': m.note,
                                      'proposedBy': svc.who(m.proposed_by), 'acceptedBy': svc.who(m.accepted_by), 'reversedBy': svc.who(m.reversed_by), 'reverseReason': m.reverse_reason,
                                      'canAccept': m.status == 'proposed' and m.proposed_by_id != request.user.pk and self.authz.check('bank_reconciliation', 'approve', entity_id=e.pk).allowed,
                                      'statement': [br._srow(s) for s in m.statement_lines.all()],
                                      'ledger': [br._lrow(it.voucher_line) for it in m.items.all() if it.active or m.status == 'reversed']} for m in matches[:200]],
                         'statements': [{'id': str(s.pk), 'fileName': s.file_name, 'rows': s.rows_total, 'new': s.rows_new, 'duplicates': s.rows_duplicate,
                                         'from': s.date_from, 'to': s.date_to, 'by': svc.who(s.imported_by), 'at': s.at} for s in BankStatement.objects.filter(account=a).select_related('imported_by')[:30]]})

    @action(detail=False, methods=['post'], url_path='import')
    def import_file(self, request):
        e = self.entity(request.data.get('entityId'), 'create_draft')
        f = request.FILES.get('file')
        if not f: raise DomainError('Attach the statement CSV', field_errors={'file': ['Required']})
        if f.size > 5 * 1024 * 1024: raise DomainError('File too large (max 5 MB)', field_errors={'file': ['Too large']})
        st = br.import_statement(request.user, self.authz, e, request.data.get('accountId'), f.name, f.read())
        return Response({'id': str(st.pk), 'rows': st.rows_total, 'new': st.rows_new, 'duplicates': st.rows_duplicate}, status=201)

    @action(detail=False, methods=['post'])
    def match(self, request):
        ser = MatchIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.entity(d.get('entityId'), 'match')
        m = br.match_create(request.user, self.authz, e, d['accountId'], [str(x) for x in d['statementIds']], [str(x) for x in d['ledgerIds']], d['note'])
        return Response({'id': str(m.pk), 'status': m.status}, status=201)

    def _match(self, pk):
        m = BankMatch.objects.filter(pk=pk, org=self.request.user.org).first()
        if not m or not self.authz.check('bank_reconciliation', 'view', entity_id=m.entity_id).allowed: raise Http404
        return m

    @action(detail=False, methods=['post'], url_path=r'matches/(?P<mid>[^/.]+)/accept')
    def accept(self, request, mid=None):
        m = br.match_accept(request.user, self.authz, self._match(mid))
        return Response({'id': str(m.pk), 'status': m.status})

    @action(detail=False, methods=['post'], url_path=r'matches/(?P<mid>[^/.]+)/reverse')
    def reverse(self, request, mid=None):
        ser = ReasonIn(data=request.data); ser.is_valid(raise_exception=True)
        m = br.match_reverse(request.user, self.authz, self._match(mid), ser.validated_data['reason'])
        return Response({'id': str(m.pk), 'status': m.status})

    @action(detail=False, methods=['post'], url_path='charge-journal')
    def charge_journal(self, request):
        ser = ChargeIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        s = BankStatementLine.objects.filter(pk=d['statementId'], entity__org=request.user.org).first()
        if not s: raise Http404
        e = self.entity(s.entity_id, 'view')
        v = br.charge_journal(request.user, self.authz, e, str(d['statementId']), str(d['accountId']), d['narrative'])
        return Response({'id': str(v.pk), 'documentNo': v.document_no}, status=201)


class BrsIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    accountId = serializers.UUIDField()
    month = serializers.DateField()
    statementBalance = serializers.DecimalField(**M, required=False, allow_null=True)


class BrsAct(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel', 'refresh', 'reopen'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


class BrsViewSet(Base):
    model = BankReconciliation
    resource = 'bank_reconciliation'

    def qs(self): return super().qs().select_related('account')

    def out(self, o, full=False):
        d = {**self.common(o), 'account': acct_ref(o.account), 'periodStart': o.period_start, 'periodEnd': o.period_end, 'label': f'{o.period_start:%b %Y}',
             'statementBalance': svc.s2(o.statement_balance), 'bookBalance': svc.s2(o.book_balance), 'clearedTotal': svc.s2(o.cleared_total),
             'difference': svc.s2(o.difference), 'approvedAt': o.approved_at}
        if full:
            d.update({'snapshot': o.snapshot, 'reopenReason': o.reopen_reason, 'permittedTransitions': br.brs_transitions(o, self.authz, self.request.user),
                      'stage': self.stage(o), 'history': history(o)})
        return d

    def list(self, request):
        qs = self.scope_filter(self.qs())
        if request.query_params.get('account'): qs = qs.filter(account_id=request.query_params['account'])
        return Response({'items': [self.out(o) for o in qs.order_by('-period_start')[:200]]})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        ser = BrsIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.entity(d.get('entityId'), 'create_draft')
        o = br.brs_create(request.user, self.authz, e, str(d['accountId']), d['month'], d.get('statementBalance'))
        return Response(self.out(self._get(o.pk), True), status=201)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = BrsAct(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        o = br.brs_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(o.pk), True))
