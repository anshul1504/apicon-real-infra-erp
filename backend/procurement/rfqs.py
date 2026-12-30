"""PR-03 RFQ services (VN-04 reuses them for vendor invitations).

SRS rules: issue a revision and let authorised vendors submit sealed responses; extend deadline via auditable
amendment; prevent vendor access to competing bids and buyers opening sealed contents before authorised opening;
a vendor sees only its invitation and revisions; a late bid enters an exception queue.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, bump, check_version, emit, next_document_no
from vendors.models import Vendor

from .models import Indent, IndentLine, Quotation, QuotationLine, Rfq, RfqInvite, RfqLine

S = Rfq.Status


def sourceable_lines(project):
    """Approved indent lines of a project with balance still to source."""
    qs = (IndentLine.objects.filter(indent__project=project, indent__status=Indent.Status.APPROVED)
          .select_related("indent", "item", "uom").order_by("item__name", "indent__required_by"))
    return [ln for ln in qs if ln.to_source > 0]


def _vendors(org_id, vendors):
    errs = [v.legal_name for v in vendors if v.org_id != org_id or not v.award_eligible]
    if errs:
        raise DomainError("Only active, award-eligible vendors can be invited: " + ", ".join(errs),
                          code="VENDOR_NOT_ELIGIBLE", field_errors={"vendorIds": ["not award eligible"]})


def _release(rfq):
    for ln in rfq.lines.all():
        IndentLine.objects.filter(pk=ln.indent_line_id).update(sourced_qty=F("sourced_qty") - ln.qty)


def _hold(rfq, lines):
    if not lines:
        raise DomainError("Add at least one indent line", field_errors={"lines": ["required"]})
    ids = [l["indent_line"].pk for l in lines]
    if len(ids) != len(set(ids)):
        raise DomainError("Each indent line can be added once", field_errors={"lines": ["duplicate"]})
    locked = {x.pk: x for x in IndentLine.objects.select_for_update().filter(pk__in=ids).select_related("indent", "uom")}
    errors = {}
    for i, l in enumerate(lines):
        il, qty = locked[l["indent_line"].pk], l["qty"]
        e = []
        if il.indent.project_id != rfq.project_id:
            e.append("Indent line belongs to another project")
        if il.indent.status != Indent.Status.APPROVED:
            e.append("Only approved indents can be sourced")
        if qty <= 0:
            e.append("Quantity must be positive")
        elif qty > il.to_source:
            e.append(f"Only {il.to_source.normalize():f} {il.uom.code} left to source on {il.indent.document_no}")
        if e:
            errors[f"lines[{i}]"] = e
    if errors:
        raise DomainError("Some lines cannot be sourced", field_errors=errors)
    for n, l in enumerate(lines, start=1):
        il = locked[l["indent_line"].pk]
        RfqLine.objects.create(rfq=rfq, line_no=n, indent_line=il, item_id=il.item_id, uom_id=il.uom_id, qty=l["qty"],
                               spec=l.get("spec") or il.spec)
        IndentLine.objects.filter(pk=il.pk).update(sourced_qty=F("sourced_qty") + l["qty"])


def _future(deadline):
    if deadline <= timezone.now():
        raise DomainError("Bid deadline must be in the future", field_errors={"bidDeadline": ["must be in the future"]})


def invite_lines(invite):
    """Lines a vendor quotes: its own item set, or the whole RFQ."""
    own = list(invite.lines.all())
    return own or list(invite.rfq.lines.all())


@transaction.atomic
def create(user, *, project, title, bid_deadline, lines, vendors, delivery_terms="", payment_terms="", notes="", vendor_lines=None):
    _future(bid_deadline)
    _vendors(project.org_id, vendors)
    rfq = Rfq.objects.create(org_id=project.org_id, entity_id=project.entity_id, project=project, title=title,
                             bid_deadline=bid_deadline, delivery_terms=delivery_terms, payment_terms=payment_terms,
                             notes=notes, created_by=user, updated_by=user)
    _hold(rfq, lines)
    by_indent = {str(l.indent_line_id): l for l in rfq.lines.all()}
    vendor_lines = {str(k): [str(x) for x in v] for k, v in (vendor_lines or {}).items()}
    for v in vendors:
        inv = RfqInvite.objects.create(rfq=rfq, vendor=v)
        own = [by_indent[x] for x in vendor_lines.get(str(v.pk), []) if x in by_indent]
        if vendor_lines and not own:
            raise DomainError("Assign items to every vendor", field_errors={"vendorLines": ["empty"]})
        if own and len(own) < len(by_indent):
            inv.lines.set(own)
    audit("rfq.create", rfq, actor=user)
    return rfq


@transaction.atomic
def update(user, rfq, expected_version, **data):
    r = Rfq.objects.select_for_update().get(pk=rfq.pk)
    check_version(r, expected_version)
    if r.status != S.DRAFT:
        raise DomainError("Only draft RFQs can be edited — use an amendment after publishing", code="NOT_EDITABLE", status=409)
    lines, vendors = data.pop("lines", None), data.pop("vendors", None)
    data.pop("vendor_lines", None)
    if "bid_deadline" in data:
        _future(data["bid_deadline"])
    for k, v in data.items():
        setattr(r, k, v)
    r.save()
    if lines is not None:
        _release(r)
        r.lines.all().delete()
        _hold(r, lines)
    if vendors is not None:
        _vendors(r.org_id, vendors)
        r.invites.all().delete()
        for v in vendors:
            RfqInvite.objects.create(rfq=r, vendor=v)
    bump(r, user)
    audit("rfq.update", r, actor=user)
    return r


def all_responded(r):
    """Every invited vendor has quoted or declined — nobody else can bid, so sealed bids may open before the deadline."""
    inv = list(r.invites.values_list("status", flat=True))
    return bool(inv) and all(s in (RfqInvite.Status.QUOTED, RfqInvite.Status.DECLINED) for s in inv) and \
        any(s == RfqInvite.Status.QUOTED for s in inv)


def tell_all_responded(r):
    """Buyer + purchase team: everyone has answered, open the bids now (no waiting for the deadline)."""
    try:
        if r.status != S.PUBLISHED or not all_responded(r) or timezone.now() >= r.bid_deadline:
            return
        from .handoff import BUYER_ROLES, _send, _users
        users = set(_users(BUYER_ROLES, "rfq", r))
        if r.created_by_id:
            users.add(r.created_by)
        _send(users, f"rfqall:{r.pk}", f"{r.document_no} · all vendors have answered", "Open the bids now — no need to wait for the deadline",
              f"/procurement/rfqs/{r.pk}")
    except Exception:
        pass


@transaction.atomic
def act(user, rfq, action, expected_version, *, note="", bid_deadline=None, vendors=None, authz=None, line_ids=None):
    r = Rfq.objects.select_for_update().get(pk=rfq.pk)
    check_version(r, expected_version)
    note = (note or "").strip()
    now = timezone.now()
    if action == "publish":
        if r.status != S.DRAFT:
            raise DomainError("Only a draft RFQ can be published", code="INVALID_TRANSITION", status=409)
        _future(r.bid_deadline)
        if not r.invites.exists():
            raise DomainError("Invite at least one vendor", field_errors={"vendorIds": ["required"]})
        _vendors(r.org_id, [i.vendor for i in r.invites.select_related("vendor")])
        r.document_no = r.document_no or next_document_no(r.entity, r.DOC_TYPE)
        r.status = S.PUBLISHED
        emit("rfq.published", f"rfq:{r.pk}:published", {"id": str(r.pk)})
        from . import quote_links
        quote_links.queue(r.pk, reason="invite")  # email each vendor its quote link after commit
    elif action == "amend":  # extend deadline / re-issue with auditable amendment
        if r.status != S.PUBLISHED:
            raise DomainError("Only a published RFQ can be amended", code="INVALID_TRANSITION", status=409)
        if not note:
            raise DomainError("Explain the amendment", field_errors={"note": ["required"]})
        if bid_deadline:
            _future(bid_deadline)
            if bid_deadline <= r.bid_deadline:
                raise DomainError("A deadline can only be extended", field_errors={"bidDeadline": ["must be later than the current deadline"]})
            r.bid_deadline = bid_deadline
        r.revision += 1
        emit("rfq.amended", f"rfq:{r.pk}:rev:{r.revision}", {"id": str(r.pk), "revision": r.revision})
        from . import quote_links
        quote_links.queue(r.pk, reason="amend")
    elif action == "invite":
        if r.status not in (S.DRAFT, S.PUBLISHED) or now >= r.bid_deadline:
            raise DomainError("Vendors can be added only before the deadline", code="INVALID_TRANSITION", status=409)
        _vendors(r.org_id, vendors or [])
        all_lines = list(r.lines.all())
        own = [l for l in all_lines if str(l.pk) in {str(x) for x in (line_ids or [])}]
        if line_ids and not own:
            raise DomainError("Pick items of this RFQ", field_errors={"lineIds": ["invalid"]})
        new = []
        for v in vendors or []:
            inv, made = RfqInvite.objects.get_or_create(rfq=r, vendor=v)
            if made:
                new.append(inv.pk)
                if own and len(own) < len(all_lines):
                    inv.lines.set(own)
        if new and r.status == S.PUBLISHED:
            from . import quote_links
            quote_links.queue(r.pk, new, reason="invite")
    elif action == "set_items":  # change which items an invited vendor quotes, while bidding is open
        if r.status not in (S.DRAFT, S.PUBLISHED) or now >= r.bid_deadline:
            raise DomainError("Items can be changed only before the deadline", code="INVALID_TRANSITION", status=409)
        inv = r.invites.filter(vendor__in=vendors or []).first()
        if not inv:
            raise DomainError("Pick an invited vendor", field_errors={"vendorIds": ["invalid"]})
        all_lines = list(r.lines.all())
        ids = {str(x) for x in (line_ids or [])}
        own = [l for l in all_lines if str(l.pk) in ids]
        if not own:
            raise DomainError("Pick at least one item", field_errors={"lineIds": ["required"]})
        inv.lines.set(own if len(own) < len(all_lines) else [])
        audit("rfq.invite_items", r, actor=user, data={"vendor": str(inv.vendor_id), "items": len(own)})
        if r.status == S.PUBLISHED:
            from . import quote_links
            quote_links.queue(r.pk, [inv.pk], reason="invite")
    elif action == "open":
        if r.status != S.PUBLISHED:
            raise DomainError("Only a published RFQ can be opened", code="INVALID_TRANSITION", status=409)
        if now < r.bid_deadline and not all_responded(r):
            raise Forbidden("Sealed bids can be opened only after the deadline, or once every invited vendor has quoted or declined",
                            code="SEALED_UNTIL_DEADLINE")
        if now < r.bid_deadline:
            audit("rfq.open_early", r, actor=user, reason="Every invited vendor has quoted or declined")
        r.status, r.opened_at, r.opened_by = S.OPENED, now, user  # opening set locked here
        from .rates import record_quote
        for q in r.quotations.filter(is_current=True):
            if counts_for_opening(q):record_quote(q)  # PR-19: rates enter history only once bids are opened
    elif action == "close":  # buyer stops bidding now with the quotes in hand; non-responders' links expire
        if r.status != S.PUBLISHED:
            raise DomainError("Only a published RFQ can be closed", code="INVALID_TRANSITION", status=409)
        if not note:
            raise DomainError("Give a reason for closing bidding", field_errors={"note": ["required"]})
        if not any(counts_for_opening(q) for q in r.quotations.filter(is_current=True)):
            raise DomainError("No quotation received yet — record an offline quote or wait", code="NO_QUOTES", status=409)
        if now < r.bid_deadline:
            r.bid_deadline = now
        r.closed_early = True
        r.status, r.opened_at, r.opened_by = S.OPENED, now, user
        from .rates import record_quote
        for q in r.quotations.filter(is_current=True):
            if counts_for_opening(q):
                record_quote(q)
    elif action == "cancel":
        if r.status not in (S.DRAFT, S.PUBLISHED, S.OPENED):
            raise DomainError("This RFQ cannot be cancelled", code="INVALID_TRANSITION", status=409)
        if r.status != S.DRAFT and not note:
            raise DomainError("A note is required", field_errors={"note": ["required"]})
        if r.awards.filter(status__in=("in_review", "approved")).exists():
            raise DomainError("An award is in review or approved — cancel or reject it first", code="AWARD_EXISTS", status=409)
        r.awards.filter(status__in=("draft", "returned")).update(status="cancelled")
        _release(r)
        r.status = S.CANCELLED
    else:
        raise DomainError(f"Unknown action {action}", code="INVALID_TRANSITION")
    r.save()
    bump(r, user)
    audit(f"rfq.{action}", r, actor=user, reason=note,
          data={"deadline": r.bid_deadline.isoformat(), "revision": r.revision} if action in ("amend", "publish") else None)
    return r


@transaction.atomic
def submit_quote(user, rfq, vendor, data, *, via="portal", name=""):
    """Vendor (portal) or buyer (offline quote) submits a new sealed revision. Late bids go to the exception queue."""
    r = Rfq.objects.select_for_update().get(pk=rfq.pk)
    invite = RfqInvite.objects.filter(rfq=r, vendor=vendor).first()
    if not invite or r.status not in (S.PUBLISHED, S.OPENED):
        raise DomainError("This RFQ is not open for your quotation", code="NOT_INVITED", status=409)
    if not vendor.award_eligible:
        raise DomainError("Vendor is not award eligible", code="VENDOR_NOT_ELIGIBLE", status=409)
    if r.closed_early:
        raise DomainError("Bidding is closed for this RFQ", code="BIDDING_CLOSED", status=409)
    late = timezone.now() >= r.bid_deadline
    if r.status == S.OPENED and not late:
        raise DomainError("Bids are already opened", code="INVALID_TRANSITION", status=409)
    lines = data.get("lines") or []
    rfq_lines = {str(l.pk): l for l in invite_lines(invite)}
    given = {str(l["rfq_line"].pk) for l in lines}
    if not lines or given - set(rfq_lines):
        raise DomainError("Quote every line of this RFQ", field_errors={"lines": ["invalid"]})
    missing = set(rfq_lines) - given
    if missing:
        raise DomainError("Quote every line of this RFQ (enter a rate for each line)", field_errors={"lines": ["incomplete"]})
    prev = Quotation.objects.filter(rfq=r, vendor=vendor, is_current=True).first()
    if prev:
        prev.is_current = False
        prev.save(update_fields=["is_current"])
    q = Quotation.objects.create(
        rfq=r, vendor=vendor, revision=(prev.revision + 1) if prev else 1, rfq_revision=r.revision, via=via,
        submitted_by=user, submitted_name=(name or "")[:120], validity_days=data.get("validity_days", 30), delivery_terms=data.get("delivery_terms", ""),
        payment_terms=data.get("payment_terms", ""), notes=data.get("notes", ""), is_late=late,
        late_status=Quotation.Late.PENDING if late else Quotation.Late.NONE,
        currency=(data.get("currency") or "INR").upper(), fx_rate=data.get("fx_rate") or Decimal("1"))
    if q.currency == "INR" and q.fx_rate != 1:
        raise DomainError("Exchange rate must be 1 for INR quotes", field_errors={"fxRate": ["must be 1 for INR"]})
    for n, l in enumerate(lines, start=1):
        alts = [{k: (str(v) if not isinstance(v, (int, str)) else v) for k, v in a.items()} for a in (l.get("alternatives") or [])][:3]
        details = {k: str(v)[:80] for k, v in (l.get("offered_details") or {}).items()
                   if k in ("make", "model", "phase", "capacity", "warranty") and str(v).strip()}
        rate, instead = l.get("rate"), False
        fields = dict(tax_pct=l.get("tax_pct", Decimal("18")), freight=l.get("freight", Decimal("0")), lead_time_days=l.get("lead_time_days", 7),
                      offered_item=l.get("offered_item", ""), offered_spec=l.get("offered_spec", ""), offered_grade=l.get("offered_grade", ""),
                      quote_uom=l.get("quote_uom"), uom_factor=l.get("uom_factor") or Decimal("1"))
        if not rate:  # vendor quotes only its alternative for this item: that offer stands in place of the requested item
            if not alts:
                raise DomainError(f"Line {n}: enter a rate, or offer an alternative", field_errors={"lines": [f"line {n} has no rate"]})
            a, instead = alts[0], True
            rate = Decimal(str(a["rate"]))
            details = {k: str(a[k])[:80] for k in ("make", "model") if str(a.get(k) or "").strip()}
            fields.update(tax_pct=Decimal(str(a.get("taxPct", 18))), freight=Decimal("0"), lead_time_days=int(a.get("leadTimeDays", 7)),
                          offered_item=str(a.get("description", ""))[:200], offered_spec=str(a.get("spec") or "")[:500], offered_grade="",
                          quote_uom=None, uom_factor=Decimal("1"))
        QuotationLine.objects.create(quotation=q, rfq_line=l["rfq_line"], rate=rate, offered_details=details, alternatives=alts,
                                     instead=instead, remarks=l.get("remarks", "") or (str(alts[0].get("remarks") or "")[:300] if instead else ""), **fields)
    invite.status = RfqInvite.Status.QUOTED
    invite.save(update_fields=["status"])
    tell_all_responded(r)
    audit("rfq.quote_late" if late else "rfq.quote", r, actor=user,
          data={"vendor": str(vendor.pk), "revision": q.revision, "via": via})  # never log prices before opening
    if via == "link":  # tell the buyer in-app (and by email per their settings) — no rates in the message
        from notify.services import _add
        _add(r.created_by, f"rfqquote:{q.pk}", "alert", f"{r.document_no} · quotation received from {vendor.legal_name}",
             f"Revision {q.revision}{' · LATE' if late else ''} · sealed until opening", f"/procurement/rfqs/{r.pk}")
        tell_quote_followers(r, vendor, q, late)
    return q


QUOTE_FOLLOW_ROLES = ["PROCUREMENT_BUYER", "PROCUREMENT_APPROVER", "MANAGEMENT_VIEWER", "SUPER_ADMIN"]


def tell_quote_followers(r, vendor, q, late):
    """Vendor quoted through the link: purchase, management and super admin who can see the RFQ get a notice (no rates)."""
    try:
        from iam.authz import Authz
        from iam.models import RoleAssignment, User
        from notify.services import _add
        ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=QUOTE_FOLLOW_ROLES).values_list("user_id", flat=True)) - {r.created_by_id}
        for u in User.objects.filter(pk__in=ids, is_active=True, party_id__isnull=True):
            try:
                if not Authz(u).can("rfq", "view", r).allowed: continue
            except Exception:
                continue
            _add(u, f"rfqquote:{q.pk}:{u.pk}", "alert", f"{r.document_no} · quotation received from {vendor.legal_name}"[:200],
                 f"Revision {q.revision}{' · LATE' if late else ''} · compare after bid opening", f"/procurement/rfqs/{r.pk}")
    except Exception:  # notice is best effort
        pass


@transaction.atomic
def decline(user, rfq, vendor, reason):  # user is None when declined from a quote link
    invite = RfqInvite.objects.filter(rfq=rfq, vendor=vendor).first()
    if not invite or rfq.status != S.PUBLISHED:
        raise DomainError("This RFQ is not open", code="NOT_INVITED", status=409)
    invite.status, invite.decline_reason = RfqInvite.Status.DECLINED, (reason or "")[:300]
    invite.save(update_fields=["status", "decline_reason"])
    tell_all_responded(rfq)
    audit("rfq.declined", rfq, actor=user, reason=reason, data={"vendor": str(vendor.pk)})


@transaction.atomic
def decide_late(user, quote, accept, note):
    q = Quotation.objects.select_for_update().get(pk=quote.pk)
    if q.late_status != Quotation.Late.PENDING:
        raise DomainError("This late bid is already decided", code="INVALID_TRANSITION", status=409)
    if not (note or "").strip():
        raise DomainError("A note is required", field_errors={"note": ["required"]})
    q.late_status = Quotation.Late.ACCEPTED if accept else Quotation.Late.REJECTED
    q.late_note = note.strip()[:300]
    q.save(update_fields=["late_status", "late_note"])
    if accept and not sealed(q.rfq) and q.is_current:
        from .rates import record_quote
        record_quote(q)  # PR-19: an accepted late bid joins the opened rate history
    audit("rfq.late_" + ("accepted" if accept else "rejected"), q.rfq, actor=user, reason=note,
          data={"vendor": str(q.vendor_id), "revision": q.revision})
    return q


def sealed(rfq):
    return rfq.status in (S.DRAFT, S.PUBLISHED)


def counts_for_opening(q):
    """A current quote counts in the opening set unless it is a late bid not (yet) accepted."""
    return q.is_current and (not q.is_late or q.late_status == Quotation.Late.ACCEPTED)


def vendor_of(user):
    """External vendor principal → its approved legal vendor (VN-01 binding)."""
    if user.party_type != "vendor" or not user.party_id:
        return None
    return Vendor.objects.filter(pk=user.party_id, org_id=user.org_id).first()


def permitted_actions(user, r, authz):
    out = []
    can = lambda a: authz.can(r.RESOURCE, a, r).allowed
    now = timezone.now()
    if r.status == S.DRAFT and can("submit"):
        out.append("publish")
    if r.status == S.DRAFT and can("edit_draft"):
        out.append("edit")  # terms, deadline, remove a vendor (PATCH)
    if r.status == S.DRAFT and can("submit") and now < r.bid_deadline:
        out.append("invite")  # add vendors to the draft (mailed on publish)
    if r.status == S.PUBLISHED and can("submit"):
        out += ["amend"] + (["invite"] if now < r.bid_deadline else []) + ["record_quote"]
    if r.status == S.PUBLISHED and (now >= r.bid_deadline or all_responded(r)) and can("open"):
        out.append("open")
    if r.status == S.PUBLISHED and (can("submit") or can("open")) and r.quotations.filter(is_current=True).exists():
        out.append("close")
    if r.status in (S.DRAFT, S.PUBLISHED, S.OPENED) and can("submit"):
        out.append("cancel")
    if can("approve") and r.quotations.filter(late_status=Quotation.Late.PENDING).exists():
        out.append("decide_late")
    return out
