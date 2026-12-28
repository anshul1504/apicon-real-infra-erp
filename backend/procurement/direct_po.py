"""Direct PO: the purchase manager orders straight from a vendor, skipping request → indent → RFQ → comparison → award.

The PO keeps its normal chain underneath (an approved indent, an awarded RFQ with one offline quote and an approved
award are made in one go, all marked "Direct PO" with the reason), so GRN, stock, commitments, billing and reports
work exactly as for any PO. Who may do it: holders of award approval for the project (purchase manager / approver,
management, super admin). Release of the PO still follows the PO's own signatory step."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.services import DomainError, audit, business_date, next_document_no

from . import purchase_orders as po_svc
from .models import Award, AwardLine, Indent, IndentLine, Quotation, QuotationLine, Rfq, RfqInvite, RfqLine

Q4 = Decimal("0.0001")
CENT = Decimal("0.01")


@transaction.atomic
def create(user, *, project, vendor, lines, reason, delivery_date=None, **terms):
    """lines: [{item, uom, qty, rate, tax_pct, spec}] → draft PO for the vendor."""
    if not (reason or "").strip():
        raise DomainError("Give the reason for ordering directly", field_errors={"reason": ["required"]})
    if not lines:
        raise DomainError("Add at least one item", field_errors={"lines": ["required"]})
    from vendors.eligibility import require_award_eligible
    require_award_eligible(vendor)
    due = delivery_date or business_date() + timedelta(days=7)
    if due < business_date():
        raise DomainError("Delivery date cannot be in the past", field_errors={"deliveryDate": ["past"]})
    note = f"Direct PO — {reason.strip()}"[:500]
    common = dict(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user)
    now = timezone.now()

    ind = Indent.objects.create(**common, required_by=due, notes=note, status=Indent.Status.APPROVED,
                                document_no=next_document_no(project.entity, Indent.DOC_TYPE))
    rfq = Rfq.objects.create(**common, title=f"Direct PO · {vendor.legal_name}"[:200], bid_deadline=now, opened_at=now, opened_by=user,
                             status=Rfq.Status.AWARDED, notes=note, payment_terms=terms.get("payment_terms", ""),
                             delivery_terms=terms.get("delivery_terms", ""), document_no=next_document_no(project.entity, Rfq.DOC_TYPE))
    RfqInvite.objects.create(rfq=rfq, vendor=vendor, status=RfqInvite.Status.QUOTED)
    quote = Quotation.objects.create(rfq=rfq, vendor=vendor, via="buyer", submitted_by=user, notes=note,
                                     payment_terms=terms.get("payment_terms", ""), delivery_terms=terms.get("delivery_terms", ""))
    award = Award.objects.create(**common, rfq=rfq, justification=note, status=Award.Status.APPROVED,
                                 document_no=next_document_no(project.entity, Award.DOC_TYPE))
    po_lines, total = [], Decimal("0")
    for i, l in enumerate(lines, 1):
        qty, rate, tax = l["qty"], l["rate"], l.get("tax_pct", Decimal("18"))
        if qty <= 0 or rate <= 0:
            raise DomainError(f"Line {i}: quantity and rate must be more than zero", field_errors={"lines": ["invalid"]})
        uom = l.get("uom") or l["item"].base_uom
        il = IndentLine.objects.create(indent=ind, line_no=i, item=l["item"], uom=uom, qty=qty, sourced_qty=qty, spec=l.get("spec", ""))
        rl = RfqLine.objects.create(rfq=rfq, line_no=i, indent_line=il, item=l["item"], uom=uom, qty=qty, spec=l.get("spec", ""))
        ql = QuotationLine.objects.create(quotation=quote, rfq_line=rl, rate=rate, tax_pct=tax, lead_time_days=max((due - business_date()).days, 0))
        base = (qty * rate).quantize(CENT)
        landed = base + (base * tax / 100).quantize(CENT)
        total += landed
        al = AwardLine.objects.create(award=award, rfq_line=rl, quote_line=ql, vendor=vendor, qty=qty, rate=rate.quantize(Q4),
                                      tax_pct=tax, freight=Decimal("0"), landed=landed, rank=1, reason=note)
        po_lines.append({"award_line": al, "qty": qty, "schedule": [{"due_date": due, "qty": qty}]})
    award.total = total
    award.save(update_fields=["total"])
    po = po_svc.create(user, award=award, vendor=vendor, lines=po_lines, **terms)
    po.notes = (f"{note}\n{po.notes}" if po.notes else note)
    po.save(update_fields=["notes"])
    for obj in (ind, rfq, award):
        audit(f"{obj.RESOURCE}.direct_po", obj, actor=user, reason=note, data={"po": str(po.pk)})
    audit("purchase_order.direct", po, actor=user, reason=note, data={"vendor": str(vendor.pk), "total": str(po.total)})
    return po
