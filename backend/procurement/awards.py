"""PR-04 Quotation Comparison and award.

SRS rules: normalise UOM and currency; calculate landed cost before ranking; allow split award with reason and
approval. Keep freight and taxes visible separately; require justification for non-lowest award or substitute item.
A split award cannot exceed the indent balance; original quotations remain retrievable.
"""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.services import DomainError, audit, bump, check_version, emit, next_document_no
from workflow import engine

from . import rfqs as rfq_svc
from .models import Award, AwardLine, IndentLine, Quotation, QuotationLine, Rfq

S = Award.Status
LIVE = (S.DRAFT, S.IN_REVIEW, S.RETURNED, S.APPROVED)
EDITABLE = (S.DRAFT, S.RETURNED)
CENT = Decimal("0.01")


def money(v):
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def quote_expired(q, at=None):
    return (at or timezone.now()) > q.submitted_at + timedelta(days=q.validity_days)


def landed(ql, qty):
    """Normalised landed cost (INR) of `qty` RFQ units from one quotation line: base + GST + pro-rata freight."""
    base = ql.unit_rate_inr * qty
    tax = base * ql.tax_pct / 100
    freight = ql.freight_inr * qty / ql.rfq_line.qty
    return money(base), money(tax), money(freight), money(base + tax + freight)


def comparison(rfq):
    """Per RFQ line: eligible offers ranked on normalised landed unit cost (L1 first). Flags missing/substitute."""
    quotes = [q for q in rfq.quotations.all() if rfq_svc.counts_for_opening(q)]
    asked = {}  # vendor -> line ids it was asked to quote (per-vendor item sets; empty set = whole RFQ)
    for inv in rfq.invites.all():
        asked[inv.vendor_id] = {x.pk for x in inv.lines.all()}
    out = {}
    for ln in rfq.lines.all():
        offers = []
        for q in quotes:
            ql = next((x for x in q.lines.all() if x.rfq_line_id == ln.pk), None)
            if not ql:
                continue
            base, tax, freight, total = landed(ql, ln.qty)
            offers.append({"quote": q, "line": ql, "base": base, "tax": tax, "freight": freight, "landed": total,
                           "unit": total / ln.qty, "eligible": q.vendor.award_eligible and not quote_expired(q),
                           "expired": quote_expired(q), "substitute": bool(ql.offered_item.strip() or ql.offered_spec.strip() or ql.offered_grade.strip())})
        ranked = sorted([o for o in offers if o["eligible"]], key=lambda o: (o["unit"], o["line"].lead_time_days))
        for i, o in enumerate(ranked, start=1):
            o["rank"] = i
        for o in list(offers):  # vendor alternatives: awardable offers of their own, never ranked as L1
            for k, a in enumerate(o["line"].alternatives or []):
                if k == 0 and o["line"].instead:  # already the main offer of this line
                    continue
                try:
                    unit_rate = Decimal(str(a.get("rate"))) * o["quote"].fx_rate
                    tax_pct = Decimal(str(a.get("taxPct", o["line"].tax_pct)))
                except Exception:
                    continue
                base = money(unit_rate * ln.qty)
                tax = money(base * tax_pct / 100)
                offers.append({"quote": o["quote"], "line": o["line"], "alt": k, "altData": a, "altRate": unit_rate, "altTax": tax_pct,
                               "base": base, "tax": tax, "freight": Decimal("0.00"), "landed": money(base + tax),
                               "unit": (base + tax) / ln.qty, "eligible": o["eligible"], "expired": o["expired"], "substitute": True,
                               "rank": None, "altRank": 1 + sum(1 for r in ranked if r["unit"] < (base + tax) / ln.qty)})
        for o in offers:
            o.setdefault("rank", None)
        out[ln.pk] = {"line": ln, "offers": sorted(offers, key=lambda o: (o["rank"] is None, o["rank"] or 0, o.get("alt") is not None, o["unit"])),
                      "missing": [q.vendor for q in quotes if not any(x.rfq_line_id == ln.pk for x in q.lines.all())
                                  and (not asked.get(q.vendor_id) or ln.pk in asked[q.vendor_id])],
                      "asked": sum(1 for v in asked.values() if not v or ln.pk in v)}
    return out


def live_award(rfq):
    return rfq.awards.filter(status__in=LIVE, vendor_pick=False).order_by("-created_at").first()


def taken(rfq, exclude=None):
    """Qty per RFQ line already held by other live awards (vendor-pick POs and the main award)."""
    out = {}
    qs = AwardLine.objects.filter(award__rfq=rfq, award__status__in=LIVE)
    if exclude is not None:
        qs = qs.exclude(award_id=exclude.pk)
    for rl, q in qs.values_list("rfq_line_id", "qty"):
        out[rl] = out.get(rl, Decimal("0")) + q
    return out


def _build(award, rfq, lines, justification):
    """Validate the award selection against the comparison and (re)create its lines."""
    if not lines:
        raise DomainError("Select at least one offer to award", field_errors={"lines": ["required"]})
    cmp = comparison(rfq)
    held = taken(rfq, exclude=award if award.pk else None)
    errors, rows, per_line = {}, [], {}
    for i, l in enumerate(lines):
        ql: QuotationLine = l["quote_line"]
        qty, reason, alt = l["qty"], (l.get("reason") or "").strip(), l.get("alt_index")
        e = []
        entry = cmp.get(ql.rfq_line_id)
        offer = next((o for o in entry["offers"] if o["line"].pk == ql.pk and o.get("alt") == alt), None) if entry else None
        if not offer:
            e.append("This offer is not part of the opened bid set (superseded revision or late bid not accepted)")
        elif not offer["eligible"]:
            e.append("Offer expired" if offer["expired"] else f"{offer['quote'].vendor.legal_name} is no longer award eligible")
        if qty <= 0:
            e.append("Quantity must be positive")
        if offer and offer["eligible"]:
            if offer.get("alt") is not None:
                if not reason:
                    e.append("Justify accepting the vendor's alternative offer")
            elif offer["rank"] != 1 and not reason:
                e.append(f"Justify awarding L{offer['rank']} instead of the lowest landed offer")
            if offer["substitute"] and not reason:
                e.append("Justify accepting the substitute item")
        if e:
            errors[f"lines[{i}]"] = e
            continue
        per_line.setdefault(ql.rfq_line_id, []).append((ql.quotation.vendor_id, qty))
        rows.append((ql, offer, qty, reason))
    for rl_id, picks in per_line.items():
        ln = cmp[rl_id]["line"]
        vendors = [v for v, _ in picks]
        if len(vendors) != len(set(vendors)):
            errors["lines"] = [f"Line {ln.line_no}: a vendor can appear once per line"]
        total = sum((q for _, q in picks), Decimal("0"))
        cap = ln.qty - held.get(ln.pk, Decimal("0"))
        if total > cap:  # RFQ line qty is the indent balance held for this RFQ, less other awards / vendor POs
            errors[f"line{ln.line_no}"] = [f"Line {ln.line_no}: awarded {total.normalize():f} exceeds the RFQ/indent "
                                           f"balance of {cap.normalize():f} {ln.uom.code}"]
    if any(len(p) > 1 for p in per_line.values()) and not (justification or "").strip():
        errors["justification"] = ["A split award needs a justification"]
    if errors:
        raise DomainError("The award cannot be saved", field_errors=errors)
    award.lines.all().delete()
    grand = Decimal("0")
    for ql, offer, qty, reason in rows:
        if offer.get("alt") is not None:
            a = offer["altData"]
            base = money(offer["altRate"] * qty)
            tax = money(base * offer["altTax"] / 100)
            freight, total = Decimal("0.00"), money(base + tax)
            what = " · ".join(str(x) for x in (a.get("description"), a.get("make") and f"Make {a.get('make')}",
                                               a.get("model") and f"Model {a.get('model')}", a.get("spec")) if x)
            AwardLine.objects.create(award=award, rfq_line_id=ql.rfq_line_id, quote_line=ql, vendor_id=ql.quotation.vendor_id,
                                     qty=qty, rate=offer["altRate"].quantize(Decimal("0.0001")), tax_pct=offer["altTax"],
                                     freight=freight, landed=total, rank=offer["altRank"], reason=reason[:500],
                                     alt_index=offer["alt"], offered=what[:500])
            grand += total
            continue
        base, tax, freight, total = landed(ql, qty)
        AwardLine.objects.create(award=award, rfq_line_id=ql.rfq_line_id, quote_line=ql, vendor_id=ql.quotation.vendor_id,
                                 qty=qty, rate=ql.unit_rate_inr.quantize(Decimal("0.0001")), tax_pct=ql.tax_pct,
                                 freight=freight, landed=total, rank=offer["rank"], reason=reason[:500])
        grand += total
    award.justification = (justification or "").strip()
    award.total = grand


@transaction.atomic
def save(user, rfq, *, lines, justification="", expected_version=None):
    """Create the award draft for an opened RFQ, or replace its selection while draft/returned."""
    r = Rfq.objects.select_for_update().get(pk=rfq.pk)
    if r.status != Rfq.Status.OPENED:
        raise DomainError("Bids must be opened before an award", code="INVALID_TRANSITION", status=409)
    a = live_award(r)
    if a:
        a = Award.objects.select_for_update().get(pk=a.pk)
        if expected_version is None:
            raise DomainError("An award already exists for this RFQ", code="AWARD_EXISTS", status=409)
        check_version(a, expected_version)
        if a.status not in EDITABLE:
            raise DomainError("Only a draft or returned award can be changed", code="NOT_EDITABLE", status=409)
    else:
        a = Award.objects.create(org_id=r.org_id, entity_id=r.entity_id, project_id=r.project_id, rfq=r,
                                 created_by=user, updated_by=user)
    _build(a, r, lines, justification)
    a.save()
    bump(a, user)
    audit("award.save", a, actor=user, data={"rfq": str(r.pk), "total": str(a.total)})
    return a


@transaction.atomic
def vendor_pick(user, rfq, vendor_id, lines, reason=""):
    """'Create PO' from one vendor's bid: award just the chosen items to that vendor (own award, own approval, own PO)."""
    r = Rfq.objects.select_for_update().get(pk=rfq.pk)
    if r.status != Rfq.Status.OPENED:
        raise DomainError("Close bidding / open bids first", code="INVALID_TRANSITION", status=409)
    if not lines:
        raise DomainError("Select at least one item", field_errors={"lines": ["required"]})
    if any(str(l["quote_line"].quotation.vendor_id) != str(vendor_id) for l in lines):
        raise DomainError("All items must be from this vendor's bid", field_errors={"lines": ["other vendor"]})
    reason = (reason or "").strip() or "Rates acceptable — ordered from this vendor's bid"
    rows = [{**l, "reason": (l.get("reason") or "").strip() or reason} for l in lines]
    a = Award(org_id=r.org_id, entity_id=r.entity_id, project_id=r.project_id, rfq=r, created_by=user, updated_by=user,
              vendor_pick=True)
    a.save()
    _build(a, r, rows, reason)
    a.save()
    bump(a, user)
    audit("award.vendor_pick", a, actor=user, reason=reason, data={"rfq": str(r.pk), "vendor": str(vendor_id), "total": str(a.total)})
    return a


def _release_unawarded(a):
    """On approval, RFQ quantity not awarded goes back to the indent balance for re-sourcing."""
    held = taken(a.rfq, exclude=a)
    for ln in a.rfq.lines.all():
        awarded = sum((x.qty for x in a.lines.filter(rfq_line=ln)), Decimal("0")) + held.get(ln.pk, Decimal("0"))
        left = ln.qty - awarded
        if left > 0:
            IndentLine.objects.filter(pk=ln.indent_line_id).update(sourced_qty=F("sourced_qty") - left)


def _check_vendor_eligibility(award):
    from vendors.models import Vendor
    from vendors.eligibility import blockers
    reasons = []
    ids = award.lines.values_list("vendor_id", flat=True)
    for vendor in Vendor.objects.select_for_update().filter(pk__in=ids).order_by("pk"):
        reasons.extend(f"{vendor.legal_name}: {b['message']}" for b in blockers(vendor))
    if reasons:
        raise DomainError("Vendor no longer award eligible: " + "; ".join(reasons),
                          code="VENDOR_NOT_ELIGIBLE", field_errors={"vendorId": reasons}, status=409)


@transaction.atomic
def transition(user, award, action, expected_version, note="", authz=None):
    a = Award.objects.select_for_update().get(pk=award.pk)
    r = Rfq.objects.select_for_update().get(pk=a.rfq_id)
    check_version(a, expected_version)
    note = (note or "").strip()
    if action == "submit":
        if a.status not in EDITABLE:
            raise DomainError("Cannot submit from this status", code="INVALID_TRANSITION", status=409)
        if not a.lines.exists():
            raise DomainError("Select at least one offer to award", field_errors={"lines": ["required"]})
        _check_vendor_eligibility(a)
        a.document_no = a.document_no or next_document_no(a.entity, a.DOC_TYPE)
        engine.submit(a, user, amount=a.total)
        a.status = S.IN_REVIEW
    elif action in ("approve", "return", "reject"):
        if a.status != S.IN_REVIEW:
            raise DomainError("Award is not in review", code="INVALID_TRANSITION", status=409)
        if action == "approve":
            _check_vendor_eligibility(a)
        outcome = engine.decide(a, user, action, note, authz=authz)
        if outcome == "approved":
            a.status = S.APPROVED
            if a.vendor_pick:  # RFQ stays open for other vendors until everything is awarded
                a.save(update_fields=["status"])
                held = taken(r)
                if all(held.get(ln.pk, Decimal("0")) >= ln.qty for ln in r.lines.all()):
                    r.status = Rfq.Status.AWARDED
                    r.save(update_fields=["status"])
                    bump(r, user)
            else:
                r.status = Rfq.Status.AWARDED
                r.save(update_fields=["status"])
                bump(r, user)
                _release_unawarded(a)
            emit("award.approved", f"award:{a.pk}:approved", {"id": str(a.pk), "rfq": str(r.pk)})
            from .handoff import award_approved
            award_approved(a, user)
        elif outcome == "returned":
            a.status = S.RETURNED
        elif outcome == "rejected":
            a.status = S.REJECTED  # RFQ stays opened; buyer may prepare a fresh award
    elif action == "cancel":
        if a.status not in (S.DRAFT, S.RETURNED, S.IN_REVIEW):
            raise DomainError("This award cannot be cancelled", code="INVALID_TRANSITION", status=409)
        if a.status != S.DRAFT and not note:
            raise DomainError("A note is required", field_errors={"note": ["required"]})
        if a.status == S.IN_REVIEW:
            engine.cancel(a)
        a.status = S.CANCELLED
    else:
        raise DomainError(f"Unknown action {action}", code="INVALID_TRANSITION")
    a.save()
    bump(a, user)
    if action not in ("approve", "return", "reject"):
        audit(f"award.{action}", a, actor=user, reason=note)
    return a


def permitted_transitions(user, a, authz):
    out = []
    can_submit = authz.can(a.RESOURCE, "submit", a).allowed
    if a.status in EDITABLE and can_submit:
        out += ["edit", "submit"]
    if a.status == S.IN_REVIEW and engine.eligible_task(a, user, authz)[0]:
        out += ["approve", "return", "reject"]
    if a.status in (S.DRAFT, S.RETURNED, S.IN_REVIEW) and can_submit:
        out.append("cancel")
    return out
