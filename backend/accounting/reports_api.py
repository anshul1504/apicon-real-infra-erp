"""Accounts API — statements (AC-07 / 09 / 10, ⭐ project P&L), expense tracking (AC-12), GST / TDS working papers (AC-06, ⭐),
forecasting (AC-11) and the Tally export (TL-01)."""
from datetime import date, timedelta
from decimal import Decimal

from django.http import Http404, HttpResponse
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.services import DomainError, business_date, audit
from sales.api import csv_response
from . import services as svc, statements as st, tax, forecast as fc, tally as tl, compliance as cmp
from .api import Base, Act, history, dparam, acct_ref
from .models import GlAccount, Z
from .report_models import FinancialStatement, TaxWorkingPaper, ForecastScenario, TallyBatch, TallyLedgerMap


def _month(request, key='month'):
    v = request.query_params.get(key) or (request.data.get(key) if request.method != 'GET' else None)
    if not v: return business_date().replace(day=1)
    try: return date.fromisoformat(str(v)[:7] + '-01')
    except ValueError: raise DomainError('Use month YYYY-MM', field_errors={key: ['Invalid']})


class RcmIn(serializers.Serializer):
    supplyDate = serializers.DateField()
    category = serializers.CharField(max_length=20)
    supplier = serializers.CharField(max_length=200)
    supplierGstin = serializers.CharField(max_length=15, required=False, allow_blank=True)
    supplierState = serializers.CharField(max_length=2, required=False, allow_blank=True)
    invoiceRef = serializers.CharField(max_length=60, required=False, allow_blank=True)
    taxable = serializers.DecimalField(max_digits=16, decimal_places=2)
    rate = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, allow_null=True)
    itcEligible = serializers.BooleanField(required=False)
    paidChallan = serializers.CharField(max_length=40, required=False, allow_blank=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


class FilingIn(serializers.Serializer):
    form = serializers.CharField(max_length=20)
    period = serializers.DateField()
    filedOn = serializers.DateField()
    ackNo = serializers.CharField(max_length=60, required=False, allow_blank=True, default='')
    amount = serializers.DecimalField(max_digits=16, decimal_places=2, required=False, allow_null=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class TransIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.CharField(max_length=20)
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


# ---- live statements -----------------------------------------------------------------------------------------------------
class ReportViewSet(Base):
    """Live, read-only statements on posted vouchers (same basis as the trial balance)."""
    resource = 'financial_statement'

    def _range(self, request, e):
        today = business_date()
        start = dparam(request, 'from', svc.fy_start(e, today))
        end = dparam(request, 'to', today)
        if start > end: raise DomainError('From must be on or before To', field_errors={'from': ['After To']})
        return start, end

    @action(detail=False, methods=['get'])
    def pnl(self, request):
        e = self.default_entity()
        start, end = self._range(request, e)
        pid = request.query_params.get('project') or None
        d = st.pnl(e, start, end, pid)
        if request.query_params.get('compareFrom') and request.query_params.get('compareTo'):
            d['compare'] = st.pnl(e, dparam(request, 'compareFrom', start), dparam(request, 'compareTo', end), pid)
        if request.query_params.get('export') == 'csv':
            rows = [[l['label'], a['code'], a['name'], a['amount']] for l in d['lines'] for a in l['accounts']] + [['Profit / (loss)', '', '', d['profit']]]
            return csv_response(f'pnl-{e.code}-{start}-{end}', ['Line', 'Code', 'Account', 'Amount'], rows)
        return Response({**d, 'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities()})

    @action(detail=False, methods=['get'], url_path='balance-sheet')
    def balance_sheet(self, request):
        e = self.default_entity()
        on = dparam(request, 'asOf', business_date())
        d = st.balance_sheet(e, on)
        if request.query_params.get('compareAsOf'): d['compare'] = st.balance_sheet(e, dparam(request, 'compareAsOf', on))
        if request.query_params.get('export') == 'csv':
            rows = [[s['label'], l['label'], a['code'], a['name'], a['amount']] for s in d['sections'] for l in s['lines'] for a in l['accounts']]
            return csv_response(f'balance-sheet-{e.code}-{on}', ['Section', 'Line', 'Code', 'Account', 'Amount'], rows)
        return Response({**d, 'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities()})

    @action(detail=False, methods=['get'], url_path='cash-flow')
    def cash_flow(self, request):
        e = self.default_entity()
        start, end = self._range(request, e)
        d = st.cash_flow(e, start, end)
        if request.query_params.get('export') == 'csv':
            rows = [[a['label'], i['label'], i['amount']] for a in d['activities'] for i in a['items']] + [['Opening cash', '', d['opening']], ['Net flow', '', d['netFlow']], ['Closing cash', '', d['closing']]]
            return csv_response(f'cash-flow-{e.code}-{start}-{end}', ['Activity', 'Item', 'Amount'], rows)
        return Response({**d, 'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities()})

    @action(detail=False, methods=['get'], url_path='project-pnl')
    def project_pnl(self, request):
        e = self.default_entity()
        start, end = self._range(request, e)
        d = st.project_pnl(e, start, end)
        if request.query_params.get('export') == 'csv':
            return csv_response(f'project-pnl-{e.code}-{start}-{end}', ['Project', 'Name'] + [c.title() for c in d['columns']] + ['Cost', 'Profit', 'Margin %'],
                                [[r['project'], r['name']] + [r[c] for c in d['columns']] + [r['cost'], r['profit'], r['marginPct'] or ''] for r in d['rows']])
        return Response({**d, 'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities()})

    @action(detail=False, methods=['get'])
    def expenses(self, request):
        e = self.default_entity()
        start, end = self._range(request, e)
        q = request.query_params
        d = st.expenses(e, start, end, q.get('project') or None, q.get('account') or None, q.get('source') or None)
        if q.get('export') == 'csv':
            return csv_response(f'expenses-{e.code}-{start}-{end}', ['Date', 'Voucher', 'Source', 'Source ref', 'Account', 'Project', 'Amount', 'Narration'],
                                [[r['date'], r['voucherNo'], r['source'], r['sourceRef'], r['account'], r['project'] or 'HO', r['amount'], r['narrative']] for r in d['rows']])
        accts = [{'id': str(a.pk), 'code': a.code, 'name': a.name} for a in GlAccount.objects.filter(entity=e, group__nature='expense').exclude(status='cancelled').order_by('code')]
        return Response({**d, 'rows': d['rows'][:1500], 'truncated': len(d['rows']) > 1500, 'accounts': accts,
                         'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities()})


# ---- signed statements ---------------------------------------------------------------------------------------------------
class StatementIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    kind = serializers.ChoiceField(choices=list(st.KINDS))
    periodStart = serializers.DateField(required=False)
    periodEnd = serializers.DateField()
    projectId = serializers.UUIDField(required=False, allow_null=True)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class StatementViewSet(Base):
    model = FinancialStatement
    resource = 'financial_statement'

    def out(self, o, full=False):
        d = {**self.common(o), 'kind': o.kind, 'kindLabel': st.KINDS.get(o.kind), 'periodStart': o.period_start, 'periodEnd': o.period_end,
             'projectId': str(o.project_id) if o.project_id else None, 'generatedAt': o.generated_at, 'approvedAt': o.approved_at, 'note': o.note}
        if full: d.update({'data': o.data, 'permittedTransitions': st.statement_transitions(o, self.authz, self.request.user), 'stage': self.stage(o), 'history': history(o)})
        return d

    def list(self, request):
        qs = self.scope_filter(self.qs())
        if request.query_params.get('kind'): qs = qs.filter(kind=request.query_params['kind'])
        if request.query_params.get('entity'): qs = qs.filter(entity_id=request.query_params['entity'])
        return Response({'items': [self.out(o) for o in qs.order_by('-period_end', '-created_at')[:300]]})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        ser = StatementIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        e = self.entity(d.get('entityId'), 'create_draft')
        o = st.statement_create(request.user, self.authz, e, d['kind'], d.get('periodStart') or svc.fy_start(e, d['periodEnd']), d['periodEnd'],
                                str(d['projectId']) if d.get('projectId') else None, d['note'])
        return Response(self.out(self._get(o.pk), True), status=201)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = TransIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        o = st.statement_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(o.pk), True))


# ---- tax working papers --------------------------------------------------------------------------------------------------
class TaxViewSet(Base):
    model = TaxWorkingPaper
    resource = 'tax_working'

    def out(self, o, full=False):
        d = {**self.common(o), 'kind': o.kind, 'periodStart': o.period_start, 'periodEnd': o.period_end, 'label': f'{o.period_start:%b %Y}',
             'generatedAt': o.generated_at, 'approvedAt': o.approved_at, 'reconciled': (o.data or {}).get('reconciled'),
             'unresolved': len((o.data or {}).get('unresolved', [])) + len((o.data or {}).get('ledgerOnly', []))}
        if full:
            d.update({'data': o.data, 'reviewNote': o.review_note, 'stage': self.stage(o), 'history': history(o),
                      'permittedTransitions': self._tr(o)})
        return d

    def _tr(self, o):
        from assets.services import transitions as bt
        out = bt(o, self.authz, self.request.user)
        if o.status in ('draft', 'returned') and self.authz.can(o.RESOURCE, 'edit_draft', o).allowed: out.append('refresh')
        return out

    def list(self, request):
        qs = self.scope_filter(self.qs())
        if request.query_params.get('kind'): qs = qs.filter(kind=request.query_params['kind'])
        return Response({'items': [self.out(o) for o in qs.order_by('-period_start', '-created_at')[:200]]})

    def retrieve(self, request, pk=None):
        o = self._get(pk)
        if request.query_params.get('export'):
            return self._csv(o, request.query_params['export'])
        return Response(self.out(o, True))

    def _csv(self, o, which):
        d = o.data
        if o.kind == 'gst' and which == 'gstr1':
            return csv_response(f'GSTR1-working-{o.period_start:%Y-%m}', ['Section', 'Client GSTIN', 'Client', 'Document', 'Cert no', 'Date', 'Place of supply', 'SAC', 'Rate', 'Taxable', 'IGST', 'CGST', 'SGST', 'Issue'],
                                [[r['section'], r['gstin'], r['client'], r['documentNo'], r['certNo'], r['date'], r['placeOfSupply'], r['sac'], r['rate'], r['taxable'], r['igst'], r['cgst'], r['sgst'], r.get('issue', '')] for r in d['gstr1']])
        if o.kind == 'gst' and which == 'gstr2':
            return csv_response(f'GSTR2-reference-{o.period_start:%Y-%m}', ['Source', 'Supplier GSTIN', 'Supplier', 'Document', 'Invoice', 'Date', 'Taxable', 'IGST', 'CGST', 'SGST', 'Issue'],
                                [[r['source'], r['gstin'], r['supplier'], r['documentNo'], r['invoiceNo'], r['date'], r['taxable'], r['igst'], r['cgst'], r['sgst'], r.get('issue', '')] for r in d['gstr2']])
        if o.kind == 'gst' and which == 'gstr3b':
            g = d['gstr3b']
            return csv_response(f'GSTR3B-summary-{o.period_start:%Y-%m}', ['Table', 'IGST', 'CGST', 'SGST', 'Total'],
                                [['3.1(a) Outward taxable supplies', g['outward']['igst'], g['outward']['cgst'], g['outward']['sgst'], g['outward']['tax']],
                                 ['4(A)(5) All other ITC', g['itc']['igst'], g['itc']['cgst'], g['itc']['sgst'], g['itc']['tax']],
                                 ['Net payable', '', '', '', g['netPayable']], ['GST-TDS credit (sec 51)', '', '', '', g['gstTdsCredit']], ['Cash after TDS credit', '', '', '', g['cashAfterTdsCredit']]])
        if o.kind == 'tds':
            return csv_response(f'TDS-working-{o.period_start:%Y-%m}', ['Section', 'Deductee', 'PAN', 'Document', 'Date', 'Amount paid / credited', 'TDS', 'Rate %', 'Issue'],
                                [[r['section'], r['deductee'], r['pan'], r['documentNo'], r['date'], r['base'], r['tds'], r['rate'] or '', r.get('issue', '')] for r in d['rows']])
        raise Http404

    @action(detail=False, methods=['get'])
    def preview(self, request):
        e = self.default_entity()
        m = _month(request)
        kind = request.query_params.get('kind') or 'gst'
        d = tax.gst(e, m) if kind == 'gst' else tax.tds(e, m)
        return Response({**d, 'kind': kind, 'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name, 'gstin': e.gstin}, 'entities': self.entities(),
                         'canPrepare': self.authz.check('tax_working', 'create_draft', entity_id=e.pk).allowed,
                         'papers': [self.out(o) for o in TaxWorkingPaper.objects.filter(entity=e, kind=kind, period_start=m).select_related('entity', 'created_by').order_by('-created_at')]})

    @action(detail=False, methods=['post'], url_path='gstr2b', parser_classes=[MultiPartParser, FormParser])
    def gstr2b(self, request):
        """⭐ Upload the portal GSTR-2B (JSON / Excel / CSV) for a month and reconcile it with posted bills."""
        from . import gstr2b as g2
        e = self.entity(request.data.get('entityId') or request.query_params.get('entity'))
        up = request.FILES.get('file')
        if not up or up.size > 20 * 1024 * 1024: raise DomainError('Choose the GSTR-2B file (JSON, Excel or CSV, up to 20 MB)', field_errors={'file': ['Missing']})
        try: return Response({'month': _month(request), **g2.reconcile(e, _month(request), up)})
        except (ValueError, KeyError) as x: raise DomainError(f'Could not read this GSTR-2B file ({x.__class__.__name__}). Download the JSON from the GST portal and try again.', code='BAD_FILE')

    @action(detail=False, methods=['get', 'post', 'patch', 'delete'], url_path='rcm')
    def rcm(self, request):
        """⭐ GST reverse-charge register. GET ?month=YYYY-MM; POST adds a self-invoice; PATCH ?id= records the paid challan; DELETE ?id=."""
        from . import rcm as rc
        from .report_models import RcmEntry
        from .services import month_bounds
        if request.method == 'GET':
            e = self.default_entity(); a, b = month_bounds(_month(request))
            return Response({**rc.month(e, a, b), 'categories': [{'value': k, 'label': v[0], 'rate': str(v[1]), 'itc': v[2]} for k, v in rc.CATEGORIES.items()],
                             'canEdit': self.authz.check('tax_working', 'create_draft', entity_id=e.pk).allowed})
        e = self.entity(request.data.get('entityId') or request.query_params.get('entity'), 'create_draft')
        if request.method in ('PATCH', 'DELETE'):
            x = RcmEntry.objects.filter(entity=e, pk=request.query_params.get('id')).first()
            if not x: raise Http404
            if request.method == 'DELETE':
                if x.paid_challan: raise DomainError('Tax already paid on this self-invoice — it cannot be deleted', code='RCM_PAID', status=409)
                audit('rcm.deleted', x, actor=request.user, org_id=e.org_id, data={'no': x.self_invoice_no}); x.delete(); return Response(status=204)
            x.paid_challan = str(request.data.get('paidChallan') or '')[:40]; x.save(update_fields=['paid_challan'])
            return Response(rc.out(x))
        ser = RcmIn(data=request.data); ser.is_valid(raise_exception=True)
        return Response(rc.out(rc.create(request.user, e, ser.validated_data)), status=201)

    @action(detail=False, methods=['get', 'post', 'delete'], url_path='compliance')
    def compliance(self, request):
        """⭐ Statutory compliance calendar: GET ?from=YYYY-MM&months=3; POST marks filed; DELETE ?form=&period= un-marks."""
        if request.method == 'GET':
            e = self.default_entity()
            today = business_date()
            start = _month(request, 'from') if request.query_params.get('from') else today.replace(day=1)
            months = min(max(int(request.query_params.get('months') or 3), 1), 12)
            end = start
            for _ in range(months): end = cmp._next_month(end)
            rows = cmp.calendar_for(e, start, end - timedelta(days=1), today)
            # anything still overdue from the last 6 months stays on top
            back = [r for r in cmp.calendar_for(e, start - timedelta(days=183), start - timedelta(days=1), today) if r['state'] == 'overdue']
            pays = cmp.payments_due(e, start, end - timedelta(days=1), today)
            items = sorted(back + rows + pays, key=lambda r: (r['state'] != 'overdue', r['due']))
            return Response({'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities(), 'items': items,
                             'forms': {k: v[0] for k, v in cmp.FORMS.items()},
                             'canMark': self.authz.check('tax_working', 'create_draft', entity_id=e.pk).allowed})
        e = self.entity(request.data.get('entityId') or request.query_params.get('entity'), 'create_draft')
        if request.method == 'DELETE':
            cmp.unmark(request.user, e, request.query_params.get('form'), date.fromisoformat(request.query_params.get('period', '')[:10]))
            return Response(status=204)
        ser = FilingIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        f = cmp.mark(request.user, e, d['form'], d['period'], d['filedOn'], d.get('ackNo', ''), d.get('amount'), d.get('note', ''))
        return Response({'id': str(f.pk)}, status=201)

    @idempotent
    def create(self, request):
        from .tax_papers import paper_create
        e = self.entity(request.data.get('entityId'), 'create_draft')
        o = paper_create(request.user, self.authz, e, request.data.get('kind') or 'gst', _month(request))
        return Response(self.out(self._get(o.pk), True), status=201)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        from .tax_papers import paper_transition
        ser = TransIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        o = paper_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(o.pk), True))


# ---- forecasting ---------------------------------------------------------------------------------------------------------
class FcLineIn(serializers.Serializer):
    month = serializers.DateField()
    category = serializers.ChoiceField(choices=list(fc.CATEGORIES))
    projectId = serializers.UUIDField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    driver = serializers.CharField(max_length=30, required=False, default='manual')
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class ForecastIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    name = serializers.CharField(max_length=120, required=False)
    kind = serializers.ChoiceField(choices=fc.SCENARIOS, required=False)
    actualCutoff = serializers.DateField(required=False, source='actual_cutoff')
    horizonStart = serializers.DateField(required=False, source='horizon_start')
    horizonMonths = serializers.IntegerField(min_value=1, max_value=24, required=False, source='horizon_months')
    assumptions = serializers.CharField(required=False, allow_blank=True)
    lines = FcLineIn(many=True, required=False)


class ForecastViewSet(Base):
    model = ForecastScenario
    resource = 'cash_forecast'

    def out(self, s, full=False):
        d = {**self.common(s), 'name': s.name, 'kind': s.kind, 'actualCutoff': s.actual_cutoff, 'horizonStart': s.horizon_start, 'horizonMonths': s.horizon_months,
             'revisionNo': s.revision_no, 'isBaseline': s.is_baseline, 'revises': {'id': str(s.revises_id), 'documentNo': s.revises.document_no} if s.revises_id else None,
             'approvedAt': s.approved_at, 'lineCount': len(s.lines)}
        if full:
            d.update({'assumptions': s.assumptions, 'lines': s.lines, 'driversImportedAt': s.drivers_imported_at, 'view': fc.view(s),
                      'permittedTransitions': fc.scenario_transitions(s, self.authz, self.request.user), 'stage': self.stage(s), 'history': history(s),
                      'canEdit': s.status in svc.EDITABLE and self.authz.can('cash_forecast', 'edit_draft', s).allowed,
                      'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name} for p in __import__('core.models', fromlist=['Project']).Project.objects.filter(entity_id=s.entity_id).order_by('code')]})
        return d

    def qs(self): return super().qs().select_related('revises')

    def list(self, request):
        qs = self.scope_filter(self.qs())
        if request.query_params.get('entity'): qs = qs.filter(entity_id=request.query_params['entity'])
        return Response({'items': [self.out(s) for s in qs.order_by('-created_at')[:200]], 'categories': [{'key': k, 'direction': d, 'label': l} for k, (d, l) in fc.CATEGORIES.items()]})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    def _lines(self, d):
        if 'lines' not in d: return
        d['lines'] = [{**l, 'month': l['month'].isoformat(), 'amount': str(l['amount']), 'projectId': str(l['projectId']) if l.get('projectId') else None} for l in d['lines']]

    @idempotent
    def create(self, request):
        ser = ForecastIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        self._lines(d)
        s = fc.scenario_create(request.user, self.authz, e, d)
        return Response(self.out(self._get(s.pk), True), status=201)

    def partial_update(self, request, pk=None):
        ser = ForecastIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        d.pop('entityId', None); self._lines(d)
        s = fc.scenario_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d)
        return Response(self.out(self._get(s.pk), True))

    @action(detail=True, methods=['post'], url_path='import-drivers')
    def import_drivers(self, request, pk=None):
        s = fc.import_drivers(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'))
        return Response(self.out(self._get(s.pk), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = TransIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        s = fc.scenario_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(s.pk), True))

    @action(detail=True, methods=['post'])
    def revise(self, request, pk=None):
        s = fc.scenario_revise(request.user, self.authz, self._get(pk), dparam(request, 'cutoff', None) if request.query_params.get('cutoff') else None)
        return Response(self.out(self._get(s.pk), True), status=201)


# ---- Tally export --------------------------------------------------------------------------------------------------------
class MapIn(serializers.Serializer):
    accountId = serializers.UUIDField()
    tallyName = serializers.CharField(max_length=200)
    tallyGroup = serializers.CharField(max_length=120, required=False, allow_blank=True, default='')


class AckIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    tallyRef = serializers.CharField(max_length=200)
    rejected = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    tallyNos = serializers.DictField(child=serializers.CharField(max_length=60, allow_blank=True), required=False, default=dict)


class TallyViewSet(Base):
    model = TallyBatch
    resource = 'tally_export'

    def out(self, b, full=False):
        d = {**self.common(b), 'periodStart': b.period_start, 'periodEnd': b.period_end, 'kind': b.kind, 'base': {'id': str(b.base_id), 'documentNo': b.base.document_no} if b.base_id else None,
             'control': b.control, 'dryRunOk': (b.dry_run or {}).get('ok'), 'vouchers': (b.dry_run or {}).get('vouchers'), 'frozenAt': b.frozen_at, 'exportedAt': b.exported_at,
             'exportCount': b.export_count, 'ackRef': b.ack_ref, 'ackAt': b.ack_at, 'reconciliation': b.reconciliation}
        if full:
            d.update({'dryRun': b.dry_run, 'note': b.note, 'permittedTransitions': tl.batch_transitions(b, self.authz, self.request.user), 'stage': self.stage(b), 'history': history(b),
                      'items': [{'voucherUid': i.voucher_uid, 'voucherId': str(i.voucher_id), 'voucherNo': i.voucher.document_no, 'date': i.voucher.voucher_date, 'type': i.vtype,
                                 'amount': svc.s2(i.voucher.debit_total), 'narrative': i.voucher.narrative, 'status': i.status, 'live': i.live, 'tallyNo': i.tally_no, 'error': i.error,
                                 'checksum': i.checksum} for i in b.items.select_related('voucher').order_by('voucher__voucher_date', 'voucher__document_no')]})
        return d

    def qs(self): return super().qs().select_related('base')

    def list(self, request):
        qs = self.scope_filter(self.qs())
        if request.query_params.get('entity'): qs = qs.filter(entity_id=request.query_params['entity'])
        return Response({'items': [self.out(b) for b in qs.order_by('-created_at')[:200]]})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        e = self.entity(request.data.get('entityId'), 'create_draft')
        try: start, end = date.fromisoformat(request.data.get('periodStart')), date.fromisoformat(request.data.get('periodEnd'))
        except (TypeError, ValueError): raise DomainError('Choose the period', field_errors={'periodStart': ['Required']})
        b = tl.batch_create(request.user, self.authz, e, start, end, request.data.get('note') or '')
        return Response(self.out(self._get(b.pk), True), status=201)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = TransIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        b = tl.batch_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(b.pk), True))

    @action(detail=True, methods=['get'])
    def download(self, request, pk=None):
        data, name = tl.export_file(request.user, self.authz, self._get(pk))
        r = HttpResponse(data, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        r['Content-Disposition'] = f'attachment; filename="{name}"'
        return r

    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        ser = AckIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        b = tl.acknowledge(request.user, self.authz, self._get(pk), d['expectedVersion'], d['tallyRef'], d['rejected'], d['tallyNos'])
        return Response(self.out(self._get(b.pk), True))

    @action(detail=False, methods=['get', 'post'])
    def mappings(self, request):
        e = self.default_entity() if request.method == 'GET' else self.entity(request.data.get('entityId'), 'create_draft')
        if request.method == 'POST':
            if request.data.get('suggest'):
                n = tl.suggest_mappings(request.user, self.authz, e, overwrite=bool(request.data.get('overwrite')))
                return Response({'mapped': n})
            rows = request.data.get('rows') or []
            ser = MapIn(data=rows, many=True); ser.is_valid(raise_exception=True)
            for r in ser.validated_data:
                a = GlAccount.objects.filter(pk=r['accountId'], entity=e).first()
                if not a: raise DomainError('Account of another company', field_errors={'rows': ['Invalid account']})
                TallyLedgerMap.objects.update_or_create(account=a, defaults={'entity': e, 'tally_name': r['tallyName'].strip(), 'tally_group': r['tallyGroup'].strip(), 'updated_by': request.user})
            audit('tally.mapping_update', e, actor=request.user, object_type='core.legalentity', object_id=e.pk, org_id=e.org_id, data={'rows': len(ser.validated_data)})
        maps = {m.account_id: m for m in TallyLedgerMap.objects.filter(entity=e)}
        rows = [{'accountId': str(a.pk), 'code': a.code, 'name': a.name, 'kind': a.kind, 'tallyName': maps[a.pk].tally_name if a.pk in maps else '',
                 'tallyGroup': maps[a.pk].tally_group if a.pk in maps else ''} for a in GlAccount.objects.filter(entity=e).exclude(status='cancelled').order_by('code')]
        return Response({'entity': {'id': str(e.pk), 'code': e.code, 'name': e.name}, 'entities': self.entities(), 'rows': rows, 'unmapped': sum(1 for r in rows if not r['tallyName']),
                         'canEdit': self.authz.check('tally_export', 'create_draft', entity_id=e.pk).allowed, 'groups': sorted(set(tl.TALLY_GROUP.values()) | set(tl.KIND_GROUP.values()) | {'Suspense A/c'})})
