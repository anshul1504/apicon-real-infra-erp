"""PR-05 Purchase Order.

SRS rules: pull approved award into PO; reserve commitment on release; version changes; provide PDF and dispatch
record. Release updates commitments atomically; amendments exceeding award or budget follow separate approval.
Acceptance: concurrent PO releases cannot overcommit the same awarded quantity.

Amendments exceeding the awarded quantity are refused here (they need a fresh award); budget checks arrive with the
Phase C budget module — until then the commitment ledger records what each release reserves.
"""
from core.services import business_date
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from core.services import DomainError, audit, bump, check_version, emit, next_document_no
from workflow import engine

from .models import (Award, AwardLine, Commitment, PurchaseOrder, PurchaseOrderDispatch, PurchaseOrderLine,
                     PurchaseOrderRevision, PurchaseOrderSchedule)

S = PurchaseOrder.Status
EDITABLE = (S.DRAFT, S.RETURNED, S.AMENDING)
CENT = Decimal("0.01")
TERMS = ("delivery_terms", "payment_terms", "retention_pct", "ld_clause", "inspection", "test_certificate", "qc_required", "lab_test_required", "warranty",
         "notes", "ship_to", "place_of_supply", "site", "issuing_entity")
FK_TERMS = ("site", "issuing_entity")


def money(v):
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def po_sources(award):
    """Open awarded quantity of an approved award, per vendor."""
    out = {}
    for al in award.lines.select_related("vendor", "rfq_line__item", "rfq_line__uom"):
        if al.open_qty > 0:
            out.setdefault(al.vendor, []).append(al)
    return out


def _totals(po):
    sub = tax = fr = Decimal("0")
    for ln in po.lines.all():
        ln.amount = money(ln.qty * ln.rate)
        ln.tax = money(ln.amount * ln.tax_pct / 100)
        ln.freight = money(ln.award_line.freight * ln.qty / ln.award_line.qty)  # pro-rata of the awarded freight
        ln.save(update_fields=["amount", "tax", "freight"])
        sub, tax, fr = sub + ln.amount, tax + ln.tax, fr + ln.freight
    if po.intra_state:
        po.cgst = money(tax / 2)
        po.sgst, po.igst = tax - po.cgst, Decimal("0")
    else:
        po.cgst = po.sgst = Decimal("0")
        po.igst = tax
    po.subtotal, po.freight = sub, fr
    po.total = sub + tax + fr


def _schedule_errors(qty, schedule, check_dates=True):
    e = []
    if not schedule:
        return ["Add at least one delivery date"]
    if sum((s["qty"] for s in schedule), Decimal("0")) != qty:
        e.append("Delivery schedule must add up to the line quantity")
    if any(s["qty"] <= 0 for s in schedule):
        e.append("Scheduled quantities must be positive")
    if check_dates and any(s["due_date"] < business_date() for s in schedule):
        e.append("Delivery dates cannot be in the past")
    return e


def _po_spec(al):
    """What the vendor actually supplies: the awarded alternative, else the RFQ spec plus the vendor's make / model."""
    if al.offered:
        return f"Alternative: {al.offered}"[:500]
    d = al.quote_line.offered_details or {}
    extra = " · ".join(f"{k.title()} {d[k]}" for k in ("make", "model", "phase", "capacity", "warranty") if d.get(k))
    return " · ".join(x for x in (al.rfq_line.spec, extra) if x)[:500]


def _set_lines(po, lines):
    """Draft lines: award lines of this PO's award and vendor, qty within open awarded balance."""
    if not lines:
        raise DomainError("Add at least one line", field_errors={"lines": ["required"]})
    ids = [l["award_line"].pk for l in lines]
    if len(ids) != len(set(ids)):
        raise DomainError("Each awarded line can be added once", field_errors={"lines": ["duplicate"]})
    errors = {}
    for i, l in enumerate(lines):
        al, qty = l["award_line"], l["qty"]
        e = []
        if al.award_id != po.award_id or al.vendor_id != po.vendor_id:
            e.append("Line is not awarded to this vendor in this award")
        elif qty <= 0:
            e.append("Quantity must be positive")
        elif qty > al.open_qty:
            e.append(f"Only {al.open_qty.normalize():f} {al.rfq_line.uom.code} of the award is still open")
        e += _schedule_errors(qty, l.get("schedule") or [])
        if e:
            errors[f"lines[{i}]"] = e
    if errors:
        raise DomainError("Some lines cannot be ordered", field_errors=errors)
    po.lines.all().delete()
    for n, l in enumerate(lines, start=1):
        al = l["award_line"]
        ln = PurchaseOrderLine.objects.create(po=po, line_no=n, award_line=al, item_id=al.rfq_line.item_id,
                                              uom_id=al.rfq_line.uom_id, spec=_po_spec(al), qty=l["qty"],
                                              rate=al.rate, tax_pct=al.tax_pct)
        for s in l["schedule"]:
            PurchaseOrderSchedule.objects.create(line=ln, due_date=s["due_date"], qty=s["qty"])


def _amend_lines(po, lines):
    """Amendment: change quantity/schedule of existing lines; increases must fit the open award balance."""
    by_id = {str(ln.pk): ln for ln in po.lines.select_related("award_line", "uom")}
    errors = {}
    for i, l in enumerate(lines):
        ln = by_id.get(str(l.get("line_id")))
        e = []
        if not ln:
            errors[f"lines[{i}]"] = ["Amendments change existing lines only — raise a new PO for new items"]
            continue
        qty = l["qty"]
        if qty < ln.received_qty:
            e.append(f"Already received {ln.received_qty.normalize():f} {ln.uom.code}")
        if qty - ln.released_qty > ln.award_line.open_qty:
            e.append(f"Exceeds the award — only {ln.award_line.open_qty.normalize():f} {ln.uom.code} more is open; "
                     "extra quantity needs a fresh award")
        e += _schedule_errors(qty, l.get("schedule") or [])
        if e:
            errors[f"lines[{i}]"] = e
    if errors:
        raise DomainError("Amendment cannot be saved", field_errors=errors)
    for l in lines:
        ln = by_id[str(l["line_id"])]
        ln.qty = l["qty"]
        ln.save(update_fields=["qty"])
        ln.schedule.all().delete()
        for s in l["schedule"]:
            PurchaseOrderSchedule.objects.create(line=ln, due_date=s["due_date"], qty=s["qty"])


def _demand_site(award):
    """Site the demand came from (indent, else MR), when it is one site; keeps the arrival in that site's store."""
    from .models import IndentLine
    il = IndentLine.objects.filter(rfq_lines__award_lines__award=award)
    sites = {x for x in il.values_list("indent__site_id", flat=True) if x}
    if not sites:
        sites = {x for x in il.values_list("allocations__mr_line__request__site_id", flat=True) if x}
    return sites.pop() if len(sites) == 1 else None


@transaction.atomic
def create(user, *, award, vendor, lines, **terms):
    a = Award.objects.select_for_update().get(pk=award.pk)
    if a.status != Award.Status.APPROVED:
        raise DomainError("Only an approved award can be ordered", code="AWARD_NOT_APPROVED", status=409)
    from vendors.eligibility import require_award_eligible
    require_award_eligible(vendor)
    if not terms.get("site"):
        terms["site_id"] = _demand_site(a)
        terms.pop("site", None)
    po = PurchaseOrder.objects.create(org_id=a.org_id, entity_id=a.entity_id, project_id=a.project_id, award=a,
                                      vendor=vendor, created_by=user, updated_by=user, **terms)
    _set_lines(po, lines)
    _totals(po)
    po.save()
    audit("purchase_order.create", po, actor=user, data={"award": str(a.pk), "total": str(po.total)})
    return po


@transaction.atomic
def update(user, po, expected_version, *, lines=None, **terms):
    p = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    check_version(p, expected_version)
    if p.status not in EDITABLE:
        raise DomainError("This PO cannot be edited — amend the released PO instead", code="NOT_EDITABLE", status=409)
    for k, v in terms.items():
        if k in TERMS or k == "amendment_reason":
            setattr(p, k, v)
    if lines is not None:
        _amend_lines(p, lines) if p.revisions.exists() else _set_lines(p, lines)
    _totals(p)
    p.save()
    bump(p, user)
    audit("purchase_order.update", p, actor=user)
    return p


def _n(v):
    return f"{v.normalize():f}"


def _snapshot(p):
    return {"revision": p.revision, "total": _n(p.total), "subtotal": _n(p.subtotal), "cgst": _n(p.cgst),
            "sgst": _n(p.sgst), "igst": _n(p.igst), "freight": _n(p.freight), "terms": {k: (str(getattr(p, k + "_id")) if k in FK_TERMS else str(getattr(p, k)))
                                                                    for k in TERMS},
            "lines": [{"id": str(ln.pk), "item": ln.item.name, "uom": ln.uom.code, "qty": _n(ln.qty), "rate": _n(ln.rate),
                       "taxPct": _n(ln.tax_pct), "amount": _n(ln.amount),
                       "schedule": [{"date": s.due_date.isoformat(), "qty": _n(s.qty)} for s in ln.schedule.all()]}
                      for ln in p.lines.select_related("item", "uom")]}


def _restore(p):
    """Rejected amendment → back to the last released revision."""
    snap = p.revisions.first().snapshot
    for k, v in snap["terms"].items():
        if k in FK_TERMS:
            setattr(p, k + "_id", None if v in ("None", "") else v)
        elif k == "retention_pct":
            p.retention_pct = Decimal(v)
        elif k == "test_certificate":
            p.test_certificate = v == "True"
        else:
            setattr(p, k, v)
    for l in snap["lines"]:
        ln = p.lines.get(pk=l["id"])
        ln.qty = Decimal(l["qty"])
        ln.save(update_fields=["qty"])
        ln.schedule.all().delete()
        for s in l["schedule"]:
            PurchaseOrderSchedule.objects.create(line=ln, due_date=s["date"], qty=Decimal(s["qty"]))


def _budget(p):
    first = p.lines.select_related("award_line__rfq_line__indent_line__indent").first()
    return first.award_line.rfq_line.indent_line.indent.budget_code if first else ""


def _release(user, p):
    """Atomic: draw awarded qty (locked), reserve commitment delta, snapshot the revision."""
    # Net commitment still held by this PO (0 after a cancel, so a reactivated PO reserves its full value again).
    prev_total = Commitment.objects.filter(source_type=p._meta.label_lower, source_id=p.pk).aggregate(t=Sum("amount"))["t"] or Decimal("0")
    lines = list(p.lines.all())
    locked = {x.pk: x for x in AwardLine.objects.select_for_update().filter(pk__in=[l.award_line_id for l in lines])}
    errors = []
    for ln in lines:
        delta = ln.qty - ln.released_qty
        al = locked[ln.award_line_id]
        if delta > al.open_qty:
            errors.append(f"Line {ln.line_no}: only {al.open_qty.normalize():f} of the award is still open")
    if errors:  # another PO was released against the same award first
        raise DomainError("Awarded quantity already ordered on another PO — " + "; ".join(errors), code="OVERCOMMIT", status=409)
    for ln in lines:
        delta = ln.qty - ln.released_qty
        if delta:
            AwardLine.objects.filter(pk=ln.award_line_id).update(ordered_qty=F("ordered_qty") + delta)
            ln.released_qty = ln.qty
            ln.save(update_fields=["released_qty"])
    if p.revisions.exists():
        p.revision += 1
    Commitment.objects.create(org_id=p.org_id, project_id=p.project_id, budget_code=_budget(p), source_type=p._meta.label_lower,
                              source_id=p.pk, document_no=p.document_no, revision=p.revision, amount=p.total - prev_total,
                              reason="amendment" if p.revision else "release")
    from iam.profile_api import signature_data_uri
    PurchaseOrderRevision.objects.create(po=p, revision=p.revision, snapshot=_snapshot(p), reason=p.amendment_reason,
                                         total=p.total, released_by=user, signature=signature_data_uri(user))
    p.status, p.released_at, p.released_by, p.in_amendment, p.amendment_reason = S.RELEASED, timezone.now(), user, False, ""
    p.acknowledged_at = p.acknowledged_by = None; p.acknowledged_name = ""  # vendor must acknowledge each revision
    p.vendor_remark = ""
    emit("purchase_order.released", f"po:{p.pk}:rev:{p.revision}", {"id": str(p.pk), "revision": p.revision})
    from .rates import record_po
    record_po(p)  # PR-19: one immutable rate row per line per released revision
    from .handoff import po_released
    po_released(p, user)
    from .po_links import code_for, queue
    code_for(p)
    queue(p.pk, user.pk if user else None)  # vendor gets the PO link by email after commit


@transaction.atomic
def transition(user, po, action, expected_version, note="", authz=None):
    p = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    check_version(p, expected_version)
    note = (note or "").strip()
    if action == "submit":
        if p.status not in EDITABLE:
            raise DomainError("Cannot submit from this status", code="INVALID_TRANSITION", status=409)
        from vendors.eligibility import require_award_eligible
        require_award_eligible(p.vendor)
        if p.status == S.AMENDING and not p.amendment_reason.strip():
            raise DomainError("Explain the amendment", field_errors={"amendmentReason": ["required"]})
        p.in_amendment = p.status == S.AMENDING or p.in_amendment
        p.document_no = p.document_no or next_document_no(p.issuing_entity or p.entity, p.DOC_TYPE)
        engine.submit(p, user, amount=p.total)
        p.status = S.IN_REVIEW
    elif action in ("approve", "return", "reject"):
        if p.status != S.IN_REVIEW:
            raise DomainError("PO is not in review", code="INVALID_TRANSITION", status=409)
        outcome = engine.decide(p, user, action, note, authz=authz)
        if outcome == "approved":
            _release(user, p)
        elif outcome == "returned":
            p.status = S.AMENDING if p.in_amendment else S.RETURNED
        elif outcome == "rejected":
            if p.in_amendment:
                _restore(p)
                _totals(p)
                p.status, p.in_amendment, p.amendment_reason = S.RELEASED, False, ""
            else:
                p.status = S.REJECTED
    elif action == "amend":
        if p.status != S.RELEASED:
            raise DomainError("Only a released PO can be amended", code="INVALID_TRANSITION", status=409)
        from .models import GateEntry
        if GateEntry.objects.filter(po=p).exists():
            raise DomainError('Resolve deliveries and use a new PO for changed schedules after arrival', code='RECEIPTS_EXIST', status=409)
        p.status, p.amendment_reason = S.AMENDING, note
    elif action == "discard_amendment":
        if p.status != S.AMENDING:
            raise DomainError("No amendment in progress", code="INVALID_TRANSITION", status=409)
        _restore(p)
        _totals(p)
        p.status, p.in_amendment, p.amendment_reason = S.RELEASED, False, ""
    elif action == "cancel":
        if p.status in (S.DRAFT, S.RETURNED, S.IN_REVIEW) and not p.lines.filter(released_qty__gt=0).exists():
            if p.status == S.IN_REVIEW:
                engine.cancel(p)
        elif p.status == S.RELEASED:
            if not note:
                raise DomainError("A note is required", field_errors={"note": ["required"]})
            if p.lines.filter(received_qty__gt=0).exists():
                raise DomainError("Goods already received — short-close the PO instead", code="ALREADY_RECEIVED", status=409)
            for ln in p.lines.all():  # give the awarded quantity back for another PO
                AwardLine.objects.filter(pk=ln.award_line_id).update(ordered_qty=F("ordered_qty") - ln.released_qty)
                ln.released_qty = 0
                ln.save(update_fields=["released_qty"])
            Commitment.objects.create(org_id=p.org_id, project_id=p.project_id, budget_code=_budget(p), source_type=p._meta.label_lower,
                                      source_id=p.pk, document_no=p.document_no, revision=p.revision,
                                      amount=-p.total, reason="cancel")
        else:
            raise DomainError("This PO cannot be cancelled", code="INVALID_TRANSITION", status=409)
        p.status = S.CANCELLED
    elif action == "reactivate":
        if p.status != S.CANCELLED:
            raise DomainError("Only a cancelled PO can be reactivated", code="INVALID_TRANSITION", status=409)
        if not note:
            raise DomainError("Give the reason", field_errors={"note": ["required"]})
        from vendors.eligibility import require_award_eligible
        require_award_eligible(p.vendor)
        p.lines.update(released_qty=0)  # cancel gave the award quantity back; it is drawn again on release
        p.status, p.in_amendment = S.DRAFT, False
        p.amendment_reason = f"Reactivated: {note}"[:500] if p.revisions.exists() else ""
        p.acknowledged_at = p.acknowledged_by = None; p.acknowledged_name = ""
    else:
        raise DomainError(f"Unknown action {action}", code="INVALID_TRANSITION")
    p.save()
    bump(p, user)
    if action not in ("approve", "return", "reject"):
        audit(f"purchase_order.{action}", p, actor=user, reason=note)
    return p


@transaction.atomic
def dispatch(user, po, via, to="", note=""):
    if po.status not in (S.RELEASED, S.AMENDING):
        raise DomainError("Only a released PO can be dispatched", code="INVALID_TRANSITION", status=409)
    d = PurchaseOrderDispatch.objects.create(po=po, revision=po.revision, via=via, to=to[:200], note=note[:300], by=user)
    audit("purchase_order.dispatch", po, actor=user, reason=note, data={"via": via, "to": to, "revision": po.revision})
    return d


@transaction.atomic
def acknowledge(user, po):
    p = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if p.status not in (S.RELEASED, S.AMENDING) or p.acknowledged_at:
        raise DomainError("Nothing to acknowledge", code="INVALID_TRANSITION", status=409)
    p.acknowledged_at, p.acknowledged_by = timezone.now(), user
    p.save(update_fields=["acknowledged_at", "acknowledged_by"])
    audit("purchase_order.acknowledged", p, actor=user, data={"revision": p.revision})
    return p


def committed(project, budget_code=None):
    qs = Commitment.objects.filter(project=project)
    if budget_code is not None:
        qs = qs.filter(budget_code=budget_code)
    return qs.aggregate(v=Sum("amount"))["v"] or Decimal("0")


def permitted_transitions(user, p, authz):
    out = []
    can = authz.can(p.RESOURCE, "submit", p).allowed
    if p.status in EDITABLE and can:
        out += ["edit", "submit"]
    if p.status == S.IN_REVIEW and engine.eligible_task(p, user, authz)[0]:
        out += ["approve", "return", "reject"]
    if p.status == S.RELEASED and can:
        out += ["amend", "dispatch"]
    if p.status in (S.DRAFT, S.RETURNED, S.IN_REVIEW, S.AMENDING) and can:
        out.append("share")  # link / WhatsApp / email before signing (vendor sees "awaiting signature", cannot accept)
    if p.status == S.AMENDING and can:
        out.append("discard_amendment")
    if p.status == S.CANCELLED and can:
        out.append("reactivate")
    if can and (p.status in (S.DRAFT, S.RETURNED, S.IN_REVIEW) and not p.lines.filter(released_qty__gt=0).exists()
                or p.status == S.RELEASED and not p.lines.filter(received_qty__gt=0).exists()):
        out.append("cancel")
    if p.status == S.RELEASED and authz.can(p.RESOURCE, 'close', p).allowed:
        out += ['close', 'short_close']
    return out
