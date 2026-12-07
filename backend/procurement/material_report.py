"""PR-18 material-wise reports.

Per material and site, in the item's base UOM, over an IST business-day period:
  opening + purchases − supplier returns + transfers in − transfers out − issues + issue returns ± adjustments = closing.

Rules from the SRS:
  - only posted movements count: the source is the append-only ``StockEvent`` ledger, which drafts never reach;
  - internal transfers stay in their own columns, never mixed into purchases or consumption;
  - QC re-classification (quarantine → accepted / rejected / hold) is not a movement; it only changes the condition split;
  - purchases bought in another UOM use the conversion snapshot frozen on the GRN line at posting (``base_factor``),
    so editing the UOM master later never re-rates history — the change is surfaced as an exception instead.
Every lot is filtered by the caller's ``stock_lot`` view scope.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings

from core.services import DomainError
from . import models as m
from .stock import base_factor
from .stock_statements import _trace

ZERO = Decimal('0')
# Movement columns in display order: (key, label, sign shown, flow)
COLUMNS = [
    ('purchase', 'Purchases (GRN)', 'in'), ('supplier_return', 'Returned to supplier', 'out'),
    ('transfer_in', 'Transfers in', 'in'), ('transfer_out', 'Transfers out', 'out'),
    ('issue', 'Issued to work', 'out'), ('issue_return', 'Returned from site', 'in'),
    ('adjustment', 'Adjustments', 'net'),
]
LABEL = {k: lbl for k, lbl, _ in COLUMNS} | {'qc': 'QC re-classification'}
CONDITIONS = ['accepted', 'quarantine', 'hold', 'rejected']


def category(source_key):
    head = source_key.split(':', 1)[0]
    return {'grn': 'purchase', 'purchase_return': 'supplier_return', 'transfer_in': 'transfer_in', 'transfer_back': 'transfer_in',
            'transfer_out': 'transfer_out', 'issue': 'issue', 'return': 'issue_return', 'adjustment': 'adjustment', 'qc': 'qc'}.get(head, 'adjustment')


def _start(d):
    return datetime.combine(d, time.min, tzinfo=ZoneInfo(settings.DISPLAY_TIME_ZONE)) if d else None


def _q(v):
    return f'{Decimal(v).quantize(Decimal("0.001")).normalize():f}' if v is not None else None


def _money(v):
    return f'{Decimal(v).quantize(Decimal("0.01")):f}'


def _site_label(lot):
    if lot.site_id:return lot.site.code, lot.site.name
    return '—', 'Project store'


class Report:
    def __init__(self, authz, entity, *, project=None, sites=(), category_id=None, item=None, start=None, end=None):
        self.authz, self.entity, self.project, self.sites = authz, entity, project, [str(s) for s in sites]
        self.category_id, self.item, self.start, self.end = category_id, item, start, end
        self.t0, self.t1 = _start(start), _start(end + timedelta(days=1)) if end else None

    def lots(self):
        qs = m.StockLot.objects.filter(entity=self.entity).filter(self.authz.scope_q('stock_lot', 'view'))
        if self.project:qs = qs.filter(project=self.project)
        if self.sites:qs = qs.filter(site_id__in=self.sites)
        if self.category_id:qs = qs.filter(item__category_id=self.category_id)
        if self.item:qs = qs.filter(item=self.item)
        return qs.select_related('item__category', 'item__base_uom', 'uom', 'site', 'project')

    def build(self, with_movements=False):
        lots = {l.pk: l for l in self.lots()}
        rows, trace_cache, movements, exceptions = {}, {}, [], []

        def row(lot):
            key = (lot.item_id, lot.project_id, lot.site_id)
            if key not in rows:
                code, name = _site_label(lot)
                rows[key] = {'key': f'{lot.item_id}:{lot.project_id}:{lot.site_id or "-"}', 'itemId': str(lot.item_id), 'itemCode': lot.item.code,
                             'item': lot.item.name, 'group': lot.item.category.name if lot.item.category_id else 'Ungrouped',
                             'groupId': str(lot.item.category_id) if lot.item.category_id else None, 'uom': lot.item.base_uom.code,
                             'projectId': str(lot.project_id) if lot.project_id else None, 'project': lot.project.code if lot.project_id else '—',
                             'siteId': str(lot.site_id) if lot.site_id else None, 'site': code, 'siteName': name,
                             'opening': ZERO, **{k: ZERO for k, _, _ in COLUMNS}, 'closing': ZERO, 'closingValue': ZERO, 'purchaseValue': ZERO,
                             'issueValue': ZERO, 'conditions': {c: ZERO for c in CONDITIONS}, 'inTransitOut': ZERO, 'lots': set()}
            return rows[key]

        events = m.StockEvent.objects.filter(lot_id__in=list(lots))
        if self.t1:events = events.filter(at__lt=self.t1)
        for ev in events.order_by('at', 'source_key').iterator():
            lot = lots[ev.lot_id];r = row(lot);r['lots'].add(lot.pk)
            cat = category(ev.source_key)
            before = self.t0 is not None and ev.at < self.t0
            r['closing'] += ev.qty;r['closingValue'] += ev.qty * ev.unit_cost
            r['conditions'][ev.condition] = r['conditions'].get(ev.condition, ZERO) + ev.qty
            if before:
                r['opening'] += ev.qty;continue
            if cat != 'qc':
                r[cat] += ev.qty
                if cat == 'purchase':r['purchaseValue'] += ev.qty * ev.unit_cost
                if cat == 'issue':r['issueValue'] -= ev.qty * ev.unit_cost
            elif ev.condition in ('rejected', 'hold') and ev.qty > 0:
                src = _trace(ev.source_key, trace_cache)
                exceptions.append({'type': 'qc_' + ev.condition, 'label': 'QC rejected' if ev.condition == 'rejected' else 'QC hold',
                                   'item': lot.item.name, 'site': r['site'], 'qty': _q(ev.qty), 'uom': r['uom'], 'date': ev.at,
                                   'documentNo': src['sourceNo'], 'link': src['sourcePath'], 'note': f'Lot {lot.document_no} batch {lot.batch}'})
            if cat == 'adjustment' and ev.source_key.startswith('adjustment:'):
                src = _trace(ev.source_key, trace_cache)
                exceptions.append({'type': 'adjustment', 'label': 'Stock adjustment', 'item': lot.item.name, 'site': r['site'], 'qty': _q(ev.qty),
                                   'uom': r['uom'], 'date': ev.at, 'documentNo': src['sourceNo'], 'link': src['sourcePath'], 'note': 'Opening / count variance'})
            if with_movements and cat != 'qc':
                src = _trace(ev.source_key, trace_cache)
                movements.append({'at': ev.at, 'category': cat, 'label': LABEL[cat], 'qty': _q(ev.qty), 'uom': r['uom'], 'condition': ev.condition,
                                  'unitCost': _money(ev.unit_cost), 'value': _money(ev.qty * ev.unit_cost), 'site': r['site'], 'lotNo': lot.document_no,
                                  'batch': lot.batch, 'documentNo': src['sourceNo'], 'link': src['sourcePath'], 'sourceKey': ev.source_key})

        # Dispatched but not yet received: stays with the source site, outside both sites' on-hand stock.
        transit = m.TransferTransitEvent.objects.filter(line__lot_id__in=list(lots))
        if self.t1:transit = transit.filter(at__lt=self.t1)
        for ev in transit.select_related('line__transfer'):
            lot = lots[ev.line.lot_id];r = row(lot);r['inTransitOut'] += ev.qty
            if ev.kind == 'loss' and (self.t0 is None or ev.at >= self.t0):
                exceptions.append({'type': 'transit_loss', 'label': 'Transit loss', 'item': lot.item.name, 'site': r['site'], 'qty': _q(-ev.qty),
                                   'uom': r['uom'], 'date': ev.at, 'documentNo': ev.line.transfer.document_no,
                                   'link': f'/procurement/transfers/{ev.line.transfer_id}', 'note': 'Written off in transit'})

        exceptions += self.conversion_exceptions(lots)
        out = []
        for r in rows.values():
            reserved = sum((_reserved(lots[pk]) for pk in r['lots']), ZERO) if not self.end or self.end >= _today() else None
            accepted = r['conditions'].get('accepted', ZERO)
            moved = sum((r[k] for k, _, _ in COLUMNS), ZERO)
            r.update({'reserved': reserved, 'available': max(accepted - reserved, ZERO) if reserved is not None else None,
                      'balanced': r['opening'] + moved == r['closing'], 'lotCount': len(r['lots'])})
            del r['lots']
            out.append(r)
        out.sort(key=lambda x: (x['group'], x['item'], x['project'], x['site']))
        result = {'rows': [_fmt(r) for r in out], 'totals': units_total(out), 'exceptions': sorted(exceptions, key=lambda e: str(e['date']), reverse=True),
                  'columns': [{'key': k, 'label': lbl, 'flow': f} for k, lbl, f in COLUMNS]}
        if with_movements:result['movements'] = sorted(movements, key=lambda x: x['at'], reverse=True)[:500]
        return result

    def conversion_exceptions(self, lots):
        """GRN lines bought in a non-base UOM whose frozen factor no longer matches the active master conversion."""
        out = []
        lines = m.GoodsReceiptLine.objects.filter(lot__pk__in=list(lots), base_factor__isnull=False).select_related('item__base_uom', 'uom', 'receipt')
        for ln in lines:
            if ln.uom_id == ln.item.base_uom_id:continue
            if self.t0 and ln.receipt.updated_at < self.t0:continue
            try:
                now = base_factor(ln.item, ln.uom)
            except DomainError:
                now = None
            if now != ln.base_factor:
                out.append({'type': 'conversion_changed', 'label': 'UOM conversion changed after receipt', 'item': ln.item.name, 'site': '',
                            'qty': _q(ln.base_qty), 'uom': ln.item.base_uom.code, 'date': ln.receipt.updated_at, 'documentNo': ln.receipt.document_no,
                            'link': f'/procurement/grn/{ln.receipt_id}',
                            'note': f'Received {_q(ln.qty)} {ln.uom.code} at 1 {ln.uom.code} = {_q(ln.base_factor)} {ln.item.base_uom.code}; '
                                    f'master now {"has no active conversion" if now is None else f"= {_q(now)}"}. Report keeps the snapshot.'})
        return out


def _today():
    from core.services import business_date
    return business_date()


def _reserved(lot):
    from .stock import reserved
    return reserved(lot)


def _fmt(r):
    out = {}
    for k, v in r.items():
        if k in ('closingValue', 'purchaseValue', 'issueValue'):out[k] = _money(v)
        elif k == 'conditions':out[k] = {c: _q(q) for c, q in v.items()}
        elif isinstance(v, Decimal):out[k] = _q(v)
        else:out[k] = v
    return out


def units_total(rows):
    """Totals per base UOM — never summed across units. Values (INR) are summed across everything."""
    by = defaultdict(lambda: defaultdict(lambda: ZERO))
    value = defaultdict(lambda: ZERO)
    for r in rows:
        t = by[r['uom']]
        for k in ['opening', *[c for c, _, _ in COLUMNS], 'closing', 'inTransitOut']:t[k] += r[k]
        t['available'] += r['available'] or ZERO
        for k in ('closingValue', 'purchaseValue', 'issueValue'):value[k] += r[k]
    return {'units': [{'uom': u, **{k: _q(v) for k, v in t.items()}} for u, t in sorted(by.items())],
            'value': {k: _money(v) for k, v in value.items()} | {k: '0.00' for k in ('closingValue', 'purchaseValue', 'issueValue') if k not in value}}


def build(authz, entity, with_movements=False, **kw):
    return Report(authz, entity, **kw).build(with_movements=with_movements)
