"""PR-21 procurement MIS for one project.

Every KPI is computed by calling the report it summarises with the same filters, so a dashboard value always equals the
equivalent filtered report (and its drill link opens exactly that report):
  - spend, PO released, QC rejections, invoices in process → PR-17 vendor report (project + period)
  - open commitment                                       → PR-17 vendor report (project, open POs, no period: "as at")
  - delivery / receipt ageing, shortages, invoice ageing  → PR-16 pending transactions (cutoff = period end)
  - consumption over estimate                             → PR-20 consumption report (project + period)
Each source is evaluated with the caller's own RBAC scope; a KPI whose source the caller cannot open is returned as
not visible instead of a partial number.
"""
import hashlib
import json
from datetime import date
from decimal import Decimal

from iam.authz import Authz  # noqa: F401  (type reference)
from . import pending, vendor_report
from .vendor_report import can_see

ZERO = Decimal('0')


def fy_start(d: date, month: int = 4) -> date:
    """Start of the organisation's financial year (India: 1 April) containing ``d``."""
    return date(d.year if d.month >= month else d.year - 1, month, 1)


def _qs(**kw):
    return '&'.join(f'{k}={v}' for k, v in kw.items() if v not in (None, '', False))


def _ageing(rows):
    bands = {b: 0 for b, _ in pending.BANDS}
    for r in rows:bands[r['band']] += 1
    return [{'band': b, 'label': lbl, 'count': bands[b]} for b, lbl in pending.BANDS]


def build(authz, project, *, start, end):
    entity = project.entity
    period = {'from': start.isoformat() if start else None, 'to': end.isoformat()}
    kpis = []

    def kpi(key, label, definition, basis, unit, value, *, link, source, visible=True, detail=None, tone='blue', count=None):
        kpis.append({'key': key, 'label': label, 'definition': definition, 'basis': basis, 'unit': unit, 'visible': visible,
                     'value': value if visible else None, 'count': count if visible else None, 'detail': detail if visible else None,
                     'link': link, 'source': source, 'tone': tone})

    # ---- PR-17 vendor report (period) ---------------------------------------------------------------------------
    pid, f, t = str(project.pk), period['from'], period['to']
    vr_ok = authz.check('vendor_report', 'view', entity_id=entity.pk, project_id=project.pk).allowed
    vr = vendor_report.build(authz, entity, project=project, start=start, end=end) if vr_ok else None
    tot = vr['totals'] if vr else {}
    sec = {s['key']: s['visible'] for s in vr['sections']} if vr else {}
    base = dict(entity=entity.pk, project=pid, dateFrom=f, dateTo=t)
    kpi('spend', 'Spend (posted invoices)', 'Gross value of supplier invoices posted by AP, by invoice date', 'Period', 'money', tot.get('invoiced'),
        link=f"/procurement/vendor-report?{_qs(**base, metric='invoiced')}", source='Vendor-wise report · invoices', visible=bool(vr and sec.get('invoices')), tone='blue')
    kpi('poReleased', 'PO value released', 'Value of purchase orders released (incl. tax) in the period', 'Period', 'money', tot.get('ordered'),
        link=f"/procurement/vendor-report?{_qs(**base, metric='ordered')}", source='Vendor-wise report · purchase orders', visible=bool(vr and sec.get('orders')), tone='slate')
    kpi('qcRejects', 'QC rejections', 'Posted raw-material inspections with rejected quantity, by posting date', 'Period', 'count', tot.get('rejectedLots'),
        link=f"/procurement/vendor-report?{_qs(**base, metric='rejectedLots')}", source='Vendor-wise report · quality', visible=bool(vr and sec.get('quality')),
        detail=[q for q in (vr['qualityByItem'] if vr else []) if Decimal(q['rejected']) > 0][:10], tone='amber')
    kpi('invoicesInProcess', 'Invoices in process', 'Gross value of supplier invoices booked but not yet posted (draft, on hold, returned, in review)',
        'Period', 'money', tot.get('invoicePending'), link=f"/procurement/vendor-report?{_qs(**base, metric='invoicePending')}",
        source='Vendor-wise report · invoices', visible=bool(vr and sec.get('invoices')), tone='amber')
    # Open commitment is a position, not a flow: all open POs of the project as at now.
    open_vr = vendor_report.build(authz, entity, project=project, po_status='open') if vr and sec.get('orders') else None
    kpi('openCommitment', 'Open commitment', 'Undelivered quantity × PO rate (incl. tax) on released / amending POs', 'As at now', 'money',
        open_vr['totals']['openPo'] if open_vr else None, link=f"/procurement/vendor-report?{_qs(entity=entity.pk, project=pid, status='open', metric='openPo')}",
        source='Vendor-wise report · open POs', visible=bool(open_vr), tone='blue')

    # ---- PR-16 pending transactions (cutoff = period end) ------------------------------------------------------
    pr_ok = authz.check('pending_report', 'view', entity_id=entity.pk, project_id=project.pk).allowed
    rows = pending.build(authz, project, end) if pr_ok else []
    pend = lambda stage: [r for r in rows if r['stage'] == stage]
    late = lambda rs: [r for r in rs if r['basis'] == 'due' and r['ageDays'] > 0]
    plink = lambda **kw: f"/procurement/pending?{_qs(asOf=t, **kw)}"
    po_rows = [r for r in pend('po') if r['basis'] == 'due']
    kpi('deliveryAgeing', 'Deliveries overdue', 'Released PO schedule lines not yet received after their due date', f'Cutoff {t}', 'count', len(late(po_rows)),
        link=plink(stage='po', overdue='true'), source='Pending transactions · purchase orders', visible=pr_ok, detail=_ageing(po_rows), tone='amber')
    rec = pend('receipt')
    kpi('receiptAgeing', 'Receipts awaiting GRN', 'Gate entries arrived but not yet counted and posted as GRN, aged from arrival', f'Cutoff {t}', 'count', len(rec),
        link=plink(stage='receipt'), source='Pending transactions · receipt pending', visible=pr_ok, detail=_ageing(rec), tone='slate')
    dem = late(pend('demand'))
    kpi('shortages', 'Shortages', 'Approved demand (material requests / indents) not yet indented or sourced after its need-by date', f'Cutoff {t}', 'count', len(dem),
        link=plink(stage='demand', overdue='true'), source='Pending transactions · unmet demand', visible=pr_ok, detail=_ageing(pend('demand')),
        tone='amber' if dem else 'green')
    inv = pend('invoice')
    kpi('invoiceAgeing', 'Invoice ageing', 'Accepted receipts not yet invoiced and invoices not yet posted, aged from GRN posting / last action',
        f'Cutoff {t}', 'money', next(x['value'] for x in pending.summarize(rows)['stages'] if x['stage'] == 'invoice'), count=len(inv), link=plink(stage='invoice'), source='Pending transactions · invoice pending',
        visible=pr_ok, detail=_ageing(inv), tone='slate')

    # ---- PR-20 consumption -----------------------------------------------------------------------------------------
    cr_ok = authz.check('consumption_report', 'view', entity_id=entity.pk, project_id=project.pk).allowed
    if cr_ok:
        from . import consumption
        c = consumption.report(authz, project, start=start, end=end)
        ct = c['totals']
        kpi('overEstimate', 'Consumption variance', 'Started WBS × material lines: (net consumed − estimate qty) × estimate rate; count = lines over the approved estimate',
            'Period', 'money', ct['consumptionVariance'] if c['estimate'] else None, count=ct['over'],
            link=f"/procurement/consumption?{_qs(dateFrom=f, dateTo=t)}", source='Consumption & costing', tone='amber' if ct['over'] else 'green',
            detail={'estimate': c['estimate']['documentNo'] if c['estimate'] else None, 'unplanned': ct['unplanned'],
                    'consumptionVariance': ct['consumptionVariance'], 'priceVariance': ct['priceVariance']})
    else:
        kpi('overEstimate', 'Consumption variance', 'Started WBS × material lines: (net consumed − estimate qty) × estimate rate', 'Period', 'money', None,
            link='/procurement/consumption', source='Consumption & costing', visible=False)
    return {'period': period, 'kpis': kpis}


def fingerprint(kpis):
    return hashlib.sha256(json.dumps(kpis, sort_keys=True, default=str).encode()).hexdigest()
