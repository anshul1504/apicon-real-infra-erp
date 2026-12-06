"""PR-17 vendor-wise reporting.

One scoped pass over the vendor's procurement trail in a legal entity:
  award lines (approved) → purchase orders (released / amending / closed) → posted GRNs → posted raw-material QC
  → posted supplier invoices → dispatched supplier returns and their credit cases.

Every total is the sum of the rows returned with it: each row lists the metric keys it contributes to, so the UI can
drill from a total to exactly the records behind it. Each source is filtered by the caller's own RBAC scope, so a
reader never sees (or is totalled over) a record they could not open.

Currency: PO and award values are stored in INR (base). The commercial basis of each award line is the vendor's
quotation currency and the FX rate stored on that quotation at bid time; we show the source-currency value next to
the INR value with that stored rate, and never re-rate history with today's rate.
"""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from django.utils import timezone

from workflow.engine import record_link
from . import models as m

BASE_CURRENCY = 'INR'
ZERO = Decimal('0')
PO_STATUSES = ['released', 'amending', 'closed']
OPEN_PO = ['released', 'amending']
BILL_PENDING = ['draft', 'on_hold', 'returned', 'in_review']
CREDIT_OPEN = ['awaiting_credit', 'returned', 'rejected', 'in_review']

# Metric key → (label, unit, section). Totals are recomputed from the rows that carry the key.
METRICS = {
    'awarded': ('Awarded value', 'money', 'awards'),
    'ordered': ('PO value', 'money', 'orders'),
    'openPo': ('Open PO value', 'money', 'orders'),
    'invoiced': ('Invoiced (posted)', 'money', 'invoices'),
    'invoicePending': ('Invoices in process', 'money', 'invoices'),
    'netPayable': ('Net payable (posted)', 'money', 'invoices'),
    'returnValue': ('Returned to vendor', 'money', 'returns'),
    'creditPending': ('Credit awaited', 'money', 'returns'),
    'credited': ('Credit reconciled', 'money', 'returns'),
    'rejectedLots': ('QC rejections', 'count', 'quality'),
}
SECTIONS = [('awards', 'Awards', 'award'), ('orders', 'Purchase orders', 'purchase_order'), ('receipts', 'Receipts', 'goods_receipt'),
            ('quality', 'Quality', 'raw_material_qc'), ('invoices', 'Invoices', 'material_bill'), ('returns', 'Returns & credits', 'purchase_return')]


def _q(v):
    return None if v is None else f'{Decimal(v).quantize(Decimal("0.01")):f}'


def _qty(v):
    return f'{Decimal(v).normalize():f}' if v is not None else None


def _day(v):
    if v is None:return None
    if isinstance(v, datetime):return timezone.localtime(v).date()
    return v


def in_period(d, start, end):
    d = _day(d)
    return d is not None and (start is None or d >= start) and (end is None or d <= end)


def can_see(authz, resource, entity_id):
    """Section visibility: the user holds a view grant for this resource in the entity (any scope)."""
    return any(str(g.entity_id) == str(entity_id) and (g.role, resource, 'view') in authz.grants for g in authz.grantables)


class Report:
    def __init__(self, authz, entity, *, vendor=None, project=None, start=None, end=None, po_status='all'):
        self.authz, self.entity, self.vendor, self.project = authz, entity, vendor, project
        self.start, self.end, self.po_status = start, end, po_status
        self.rows = {k: [] for k, _, _ in SECTIONS}
        self.vendors = {}

    def scoped(self, model, resource=None, **filters):
        qs = model.objects.filter(entity=self.entity, **filters).filter(self.authz.scope_q(resource or model.RESOURCE, 'view'))
        if self.project:qs = qs.filter(project=self.project)
        return qs

    def _vendor_filter(self, field):
        return {field: self.vendor.pk} if self.vendor else {}

    def add(self, section, doc, vendor, *, date_, metrics, values, **extra):
        self.vendors[str(vendor.pk)] = vendor
        self.rows[section].append({
            'section': section, 'id': str(doc.pk), 'documentNo': doc.document_no or '—', 'status': doc.status,
            'vendorId': str(vendor.pk), 'vendor': vendor.legal_name, 'projectId': str(doc.project_id) if doc.project_id else None,
            'project': doc.project.code if doc.project_id else None, 'date': _day(date_).isoformat() if date_ else None,
            'link': record_link(doc.RESOURCE, doc.pk), 'metrics': sorted(metrics),
            'values': {k: _q(v) for k, v in values.items()}, **extra})

    # ---- sources -----------------------------------------------------------------------------------------------
    def awards(self):
        lines = m.AwardLine.objects.filter(award__in=self.scoped(m.Award, status='approved'), **self._vendor_filter('vendor_id')) \
            .select_related('award__project', 'vendor', 'rfq_line__item', 'rfq_line__uom', 'quote_line__quotation')
        for ln in lines:
            aw = ln.award
            when = aw.effective_date or aw.updated_at
            if not in_period(when, self.start, self.end):continue
            quote = ln.quote_line.quotation
            fx = quote.fx_rate or Decimal('1')
            self.add('awards', aw, ln.vendor, date_=when, metrics=['awarded'], values={'awarded': ln.landed},
                     description=f'{ln.rfq_line.item.name} · {_qty(ln.qty)} {ln.rfq_line.uom.code}', item=ln.rfq_line.item.name,
                     currency={'code': quote.currency, 'fxRate': f'{fx:f}', 'sourceValue': _q(ln.landed / fx), 'rateBasis': 'Quotation FX at bid'},
                     detail={'qty': _qty(ln.qty), 'uom': ln.rfq_line.uom.code, 'rateInr': _q(ln.rate), 'rank': ln.rank,
                             'orderedQty': _qty(ln.ordered_qty)})

    def orders(self):
        statuses = OPEN_PO if self.po_status == 'open' else ['closed'] if self.po_status == 'closed' else PO_STATUSES
        pos = self.scoped(m.PurchaseOrder, status__in=statuses, **self._vendor_filter('vendor_id')) \
            .select_related('vendor', 'project').prefetch_related('lines__item', 'lines__uom', 'lines__award_line__quote_line__quotation')
        for po in pos:
            when = po.released_at or po.updated_at
            if not in_period(when, self.start, self.end):continue
            open_value, quotes = ZERO, {}
            for ln in po.lines.all():
                q = ln.award_line.quote_line.quotation
                quotes[(q.currency, q.fx_rate)] = q
                if po.status in OPEN_PO and ln.outstanding > 0:
                    base = ln.outstanding * ln.rate
                    open_value += base + base * ln.tax_pct / 100
            open_value = open_value.quantize(Decimal('0.01'))
            if len(quotes) == 1:
                code, fx = next(iter(quotes))
                currency = {'code': code, 'fxRate': f'{fx:f}', 'sourceValue': _q(po.total / (fx or 1)), 'rateBasis': 'Quotation FX at bid'}
            else:
                currency = {'code': 'MIXED', 'fxRate': None, 'sourceValue': None, 'rateBasis': 'Lines quoted in more than one currency'}
            metrics = ['ordered'] + (['openPo'] if open_value > 0 else [])
            self.add('orders', po, po.vendor, date_=when, metrics=metrics, values={'ordered': po.total, 'openPo': open_value},
                     description=', '.join(sorted({ln.item.name for ln in po.lines.all()}))[:200], currency=currency,
                     detail={'revision': po.revision, 'lines': [{'item': ln.item.name, 'uom': ln.uom.code, 'qty': _qty(ln.released_qty or ln.qty),
                                                                 'received': _qty(ln.received_qty), 'outstanding': _qty(ln.outstanding)} for ln in po.lines.all()]})

    def receipts_and_quality(self):
        grns = self.scoped(m.GoodsReceipt, status='posted', **self._vendor_filter('gate__po__vendor_id')) \
            .select_related('gate__po__vendor', 'project').prefetch_related('lines__item', 'lines__uom')
        for g in grns:
            if not in_period(g.updated_at, self.start, self.end):continue
            items = [{'item': ln.item.name, 'uom': ln.uom.code, 'qty': _qty(ln.qty), 'batch': ln.batch} for ln in g.lines.all()]
            self.add('receipts', g, g.gate.po.vendor, date_=g.updated_at, metrics=[], values={},
                     description=f'Against {g.gate.po.document_no} · challan {g.gate.challan_no}', items=items)
        qcs = self.scoped(m.QualityInspection, status='posted', source_kind='grn',
                          **self._vendor_filter('lot__receipt_line__receipt__gate__po__vendor_id')) \
            .select_related('project', 'lot__item', 'lot__uom', 'lot__receipt_line__receipt__gate__po__vendor')
        for qc in qcs:
            if not qc.lot.receipt_line_id or not in_period(qc.updated_at, self.start, self.end):continue
            vendor = qc.lot.receipt_line.receipt.gate.po.vendor
            self.add('quality', qc, vendor, date_=qc.updated_at, metrics=['rejectedLots'] if qc.rejected_qty > 0 else [], values={},
                     description=f'{qc.lot.item.name} · batch {qc.lot.batch}', item=qc.lot.item.name, uom=qc.lot.uom.code,
                     qty={'sampled': _qty(qc.sampled_qty), 'accepted': _qty(qc.accepted_qty), 'rejected': _qty(qc.rejected_qty), 'held': _qty(qc.held_qty)})

    def invoices(self):
        bills = self.scoped(m.MaterialBill, status__in=['posted', *BILL_PENDING], **self._vendor_filter('vendor_id')).select_related('vendor', 'project')
        for b in bills:
            if not in_period(b.invoice_date, self.start, self.end):continue
            posted = b.status == 'posted'
            metrics = ['invoiced', 'netPayable'] if posted else ['invoicePending']
            self.add('invoices', b, b.vendor, date_=b.invoice_date, metrics=metrics,
                     values={'invoiced': b.gross if posted else ZERO, 'netPayable': b.net_payable if posted else ZERO,
                             'invoicePending': ZERO if posted else b.gross},
                     description=f'Invoice {b.invoice_no}', detail={'gross': _q(b.gross), 'retention': _q(b.retention_amount), 'tds': _q(b.tds_amount),
                                                                    'netPayable': _q(b.net_payable), 'dueDate': b.due_date.isoformat() if b.due_date else None})

    def returns(self):
        rets = self.scoped(m.PurchaseReturn, status__in=['dispatched'], **self._vendor_filter('vendor_id')) \
            .select_related('vendor', 'project').prefetch_related('lines__lot__item', 'lines__lot__uom')
        credits = {c.purchase_return_id: c for c in self.scoped(m.PurchaseReturnCredit, **self._vendor_filter('vendor_id'))}
        for r in rets:
            if not in_period(r.updated_at, self.start, self.end):continue
            value = sum((ln.qty * (ln.dispatch_unit_cost if ln.dispatch_unit_cost is not None else ln.credit_unit_value) for ln in r.lines.all()), ZERO)
            case = credits.get(r.pk)
            metrics, values = ['returnValue'], {'returnValue': value, 'creditPending': ZERO, 'credited': ZERO}
            credit = None
            if case:
                credit = {'id': str(case.pk), 'documentNo': case.document_no, 'status': case.status, 'link': record_link('purchase_return_credit', case.pk),
                          'expected': _q(case.expected_amount), 'credited': _q(case.credited_amount), 'creditNoteNo': case.credit_note_no}
                if case.status == 'reconciled':
                    metrics.append('credited');values['credited'] = case.credited_amount or ZERO
                elif case.status in CREDIT_OPEN:
                    metrics.append('creditPending');values['creditPending'] = case.expected_amount
            self.add('returns', r, r.vendor, date_=r.updated_at, metrics=metrics, values=values, description=r.reason[:200], credit=credit,
                     items=[{'item': ln.lot.item.name, 'uom': ln.lot.uom.code, 'qty': _qty(ln.qty), 'condition': ln.condition} for ln in r.lines.all()])

    # ---- assembly ----------------------------------------------------------------------------------------------
    def build(self):
        visible = {key: can_see(self.authz, res, self.entity.pk) for key, _, res in SECTIONS}
        if visible['awards']:self.awards()
        if visible['orders']:self.orders()
        if visible['receipts'] or visible['quality']:self.receipts_and_quality()
        if visible['invoices']:self.invoices()
        if visible['returns']:self.returns()
        if not visible['receipts']:self.rows['receipts'] = []
        if not visible['quality']:self.rows['quality'] = []
        for rows in self.rows.values():
            rows.sort(key=lambda r: (r['date'] or '', r['documentNo']), reverse=True)
        return {'sections': [{'key': k, 'label': lbl, 'visible': visible[k], 'count': len(self.rows[k])} for k, lbl, _ in SECTIONS],
                'rows': self.rows, 'totals': totals(self.all_rows()), 'qualityByItem': quality_by_item(self.rows['quality'], self.rows['receipts']),
                'vendors': vendor_summary(self.all_rows(), self.vendors)}

    def all_rows(self):
        return [r for rows in self.rows.values() for r in rows]


def totals(rows):
    out = {k: ZERO for k in METRICS}
    for r in rows:
        for k in r['metrics']:
            out[k] += Decimal(r['values'].get(k) or 0) if METRICS[k][1] == 'money' else 1
    res = {k: (_q(v) if METRICS[k][1] == 'money' else int(v)) for k, v in out.items()}
    # Balance before payments (AP payments arrive with Phase E): posted net payable less reconciled vendor credit.
    res['balance'] = _q(out['netPayable'] - out['credited'])
    return res


def quality_by_item(qc_rows, grn_rows):
    """Accepted / rejected quantities per item and UOM; never summed across units."""
    agg = defaultdict(lambda: {'received': ZERO, 'sampled': ZERO, 'accepted': ZERO, 'rejected': ZERO, 'held': ZERO})
    for g in grn_rows:
        for it in g['items']:
            agg[(g['vendorId'], it['item'], it['uom'])]['received'] += Decimal(it['qty'])
    for r in qc_rows:
        a = agg[(r['vendorId'], r['item'], r['uom'])]
        for k in ('sampled', 'accepted', 'rejected', 'held'):a[k] += Decimal(r['qty'][k])
    out = []
    for (vid, item, uom), a in sorted(agg.items(), key=lambda x: (x[0][1], x[0][2])):
        inspected = a['accepted'] + a['rejected']
        out.append({'vendorId': vid, 'item': item, 'uom': uom, **{k: _qty(v) for k, v in a.items()},
                    'acceptancePct': _q(a['accepted'] * 100 / inspected) if inspected else None})
    return out


def vendor_summary(rows, vendors):
    by = defaultdict(list)
    for r in rows:by[r['vendorId']].append(r)
    out = []
    for vid, vrows in by.items():
        v = vendors[vid]
        out.append({'vendorId': vid, 'vendor': v.legal_name, 'code': getattr(v, 'document_no', '') or '', 'gstin': v.gstin, 'totals': totals(vrows),
                    'records': len(vrows)})
    out.sort(key=lambda x: -Decimal(x['totals']['ordered'] or 0))
    return out


def build(authz, entity, **kw):
    return Report(authz, entity, **kw).build()

