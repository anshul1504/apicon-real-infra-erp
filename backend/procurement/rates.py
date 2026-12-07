"""PR-19 rate history writers. Each call freezes the commercial basis at that moment; replays are no-ops."""
from decimal import Decimal

from django.utils import timezone

from core.services import DomainError, business_date
from .models import MaterialRate
from .stock import base_factor


def _factor(item, uom):
    try:
        return base_factor(item, uom)
    except DomainError:
        return None  # no active conversion: keep the source rate, leave the base rate empty


def _per_base(rate_inr, factor):
    return (rate_inr / factor).quantize(Decimal('0.000001')) if factor else None


def _write(**kw):
    if MaterialRate.objects.filter(source_key=kw['source_key']).exists():return
    MaterialRate.objects.create(**kw)


def _day(dt):
    return timezone.localtime(dt).date() if dt else business_date()


def record_quote(q):
    """At bid opening (or late-bid acceptance) — never while bids are sealed."""
    rfq = q.rfq
    for ln in q.lines.select_related('rfq_line__item__base_uom', 'rfq_line__uom', 'quote_uom'):
        item, rfq_uom = ln.rfq_line.item, ln.rfq_line.uom
        factor = _factor(item, rfq_uom)
        source_uom = ln.quote_uom or rfq_uom
        quoted_factor = (factor / ln.uom_factor) if factor else None  # base per quoted unit
        _write(org_id=rfq.org_id, entity_id=rfq.entity_id, project_id=rfq.project_id, item=item, vendor_id=q.vendor_id, kind='quoted',
               resource='rfq', source_id=rfq.pk, source_line_id=ln.pk, document_no=rfq.document_no, revision=q.revision,
               effective_date=_day(q.submitted_at), currency=q.currency, fx_rate=q.fx_rate, fx_at=q.submitted_at, source_rate=ln.rate,
               source_uom=source_uom, base_uom=item.base_uom, base_factor=quoted_factor,
               rate_base_inr=_per_base(ln.rate * q.fx_rate, quoted_factor),
               qty_base=(ln.rfq_line.qty * factor).quantize(Decimal('0.001')) if factor else None, tax_pct=ln.tax_pct,
               freight_inr=(ln.freight * q.fx_rate).quantize(Decimal('0.01')),
               basis='; '.join(filter(None, [q.delivery_terms and f'Delivery: {q.delivery_terms}', q.payment_terms and f'Payment: {q.payment_terms}',
                                             f'Valid {q.validity_days} days'])), source_key=f'quote:{ln.pk}')


def record_po(p):
    """At each release / amendment release: one row per line per PO revision. Earlier revisions stay as they were."""
    for ln in p.lines.select_related('item__base_uom', 'uom', 'award_line__quote_line__quotation'):
        quote = ln.award_line.quote_line.quotation
        factor = _factor(ln.item, ln.uom)
        _write(org_id=p.org_id, entity_id=p.entity_id, project_id=p.project_id, item=ln.item, vendor_id=p.vendor_id, kind='ordered',
               resource='purchase_order', source_id=p.pk, source_line_id=ln.pk, document_no=p.document_no, revision=p.revision,
               effective_date=_day(p.released_at), currency=quote.currency, fx_rate=quote.fx_rate, fx_at=quote.submitted_at,
               source_rate=ln.rate, source_uom=ln.uom, base_uom=ln.item.base_uom, base_factor=factor, rate_base_inr=_per_base(ln.rate, factor),
               qty_base=(ln.qty * factor).quantize(Decimal('0.001')) if factor else None, tax_pct=ln.tax_pct, freight_inr=ln.freight,
               basis='; '.join(filter(None, [p.delivery_terms and f'Delivery: {p.delivery_terms}', p.payment_terms and f'Payment: {p.payment_terms}',
                                             f'Place of supply {p.place_of_supply}'])),
               source_key=f'po:{ln.pk}:rev:{p.revision}')


def record_bill(bill):
    """At AP posting: the matched invoice rate, normalised with the GRN conversion snapshot."""
    for ln in bill.lines.select_related('receipt_line__item__base_uom', 'receipt_line__uom', 'receipt_line__receipt__gate__po'):
        rl = ln.receipt_line
        factor = rl.base_factor or _factor(rl.item, rl.uom)
        po = rl.receipt.gate.po
        _write(org_id=bill.org_id, entity_id=bill.entity_id, project_id=bill.project_id, item=rl.item, vendor_id=bill.vendor_id, kind='invoiced',
               resource='material_bill', source_id=bill.pk, source_line_id=ln.pk, document_no=bill.document_no, revision=0,
               effective_date=bill.invoice_date, currency='INR', fx_rate=Decimal('1'), fx_at=bill.posted_at or timezone.now(),
               source_rate=ln.rate, source_uom=rl.uom, base_uom=rl.item.base_uom, base_factor=factor, rate_base_inr=_per_base(ln.rate, factor),
               qty_base=(ln.qty * factor).quantize(Decimal('0.001')) if factor else None,
               tax_pct=((ln.cgst + ln.sgst + ln.igst) * 100 / ln.amount).quantize(Decimal('0.01')) if ln.amount else Decimal('0'),
               freight_inr=ln.freight, basis=f'Invoice {bill.invoice_no} against {po.document_no} · GRN {rl.receipt.document_no}',
               source_key=f'bill:{ln.pk}')
