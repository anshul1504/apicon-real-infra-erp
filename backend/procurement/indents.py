"""PR-02 Indent services.

Rules (SRS): group outstanding approved request lines, retain line allocations, approve / return / partially source,
lock allocations on approve, exclude already-sourced quantities, release reservations when cancelled/rejected.
"""
from collections import OrderedDict
from decimal import Decimal

from django.db import transaction
from django.db.models import F

from core.services import DomainError, audit, bump, check_version, emit, next_document_no
from workflow import engine

from .models import Indent, IndentAllocation, IndentLine, MaterialRequest, MaterialRequestLine

S = Indent.Status
EDITABLE = {S.DRAFT, S.RETURNED}
HOLDING = {S.DRAFT, S.IN_REVIEW, S.RETURNED, S.APPROVED}  # statuses whose allocations hold demand


def open_demand(project, site=None):
    """Buyer queue: approved request lines of a project with quantity still open to indent."""
    qs = (MaterialRequestLine.objects.filter(request__project=project, request__status=MaterialRequest.Status.APPROVED)
          .select_related("request", "request__site", "item", "uom", "wbs").order_by("item__name", "request__need_by"))
    if site:
        qs = qs.filter(request__site=site)
    return [ln for ln in qs if ln.open_to_indent > 0]


def _release(indent):
    for a in IndentAllocation.objects.filter(line__indent=indent).select_related("mr_line"):
        MaterialRequestLine.objects.filter(pk=a.mr_line_id).update(indented_qty=F("indented_qty") - a.qty)


def mr_spec(ln):
    """Size / grade of a request line as the buyer must see it; lines of one item with different specs stay separate."""
    spec = getattr(ln, "approved_spec", "") or ln.spec
    parts = [f"Grade {ln.grade}" if ln.grade else "", spec or ""]
    if not spec and any(x is not None for x in (ln.length, ln.width, ln.thickness)):
        parts.append(" × ".join(f"{x.normalize():f}" if x is not None else "–" for x in (ln.length, ln.width, ln.thickness)) + " mm")
    return " · ".join(p for p in parts if p)[:500]


def _allocate(indent, allocations):
    """allocations: [{"mr_line": MaterialRequestLine, "qty": Decimal, "remarks": str}] → consolidated indent lines."""
    if not allocations:
        raise DomainError("Select at least one request line", field_errors={"allocations": ["required"]})
    errors, groups = {}, OrderedDict()
    ids = [a["mr_line"].pk for a in allocations]
    if len(ids) != len(set(ids)):
        raise DomainError("A request line can be allocated only once per indent", field_errors={"allocations": ["duplicate"]})
    locked = {ln.pk: ln for ln in MaterialRequestLine.objects.select_for_update().filter(pk__in=ids)
              .select_related("request", "item", "uom")}
    for i, a in enumerate(allocations):
        ln, qty = locked[a["mr_line"].pk], a["qty"]
        e = []
        if ln.request.project_id != indent.project_id:
            e.append("Request line belongs to another project")
        if ln.request.status != MaterialRequest.Status.APPROVED:
            e.append("Only approved requests can be indented")
        if qty <= 0:
            e.append("Quantity must be positive")
        elif qty > ln.open_to_indent:
            e.append(f"Only {ln.open_to_indent.normalize():f} {ln.uom.code} is open on {ln.request.document_no} line {ln.line_no}")
        if e:
            errors[f"allocations[{i}]"] = e
            continue
        groups.setdefault((ln.item_id, ln.uom_id, mr_spec(ln)), []).append((ln, qty, a.get("remarks", "")))
    if errors:
        raise DomainError("Some lines cannot be indented", field_errors=errors)
    for n, ((item_id, uom_id, spec), rows) in enumerate(groups.items(), start=1):
        line = IndentLine.objects.create(indent=indent, line_no=n, item_id=item_id, uom_id=uom_id, spec=spec,
                                         qty=sum((q for _, q, _ in rows), Decimal("0")),
                                         remarks="; ".join(r for _, _, r in rows if r)[:200])
        for ln, qty, _ in rows:
            IndentAllocation.objects.create(line=line, mr_line=ln, qty=qty)
            MaterialRequestLine.objects.filter(pk=ln.pk).update(indented_qty=F("indented_qty") + qty)


@transaction.atomic
def create(user, *, project, site, required_by, allocations, budget_code="", notes=""):
    ind = Indent.objects.create(org_id=project.org_id, entity_id=project.entity_id, project=project, site=site,
                                required_by=required_by, budget_code=budget_code, notes=notes,
                                created_by=user, updated_by=user)
    _allocate(ind, allocations)
    audit("indent.create", ind, actor=user)
    return ind


@transaction.atomic
def update(user, indent, expected_version, **data):
    ind = Indent.objects.select_for_update().get(pk=indent.pk)
    check_version(ind, expected_version)
    if ind.status not in EDITABLE:
        raise DomainError("Only draft or returned indents can be edited", code="NOT_EDITABLE", status=409)
    allocations = data.pop("allocations", None)
    for k in ("site", "required_by", "budget_code", "notes"):
        if k in data:
            setattr(ind, k, data[k])
    ind.save()
    if allocations is not None:
        _release(ind)
        ind.lines.all().delete()
        _allocate(ind, allocations)
    bump(ind, user)
    audit("indent.update", ind, actor=user)
    return ind


@transaction.atomic
def transition(user, indent, action, expected_version, note="", authz=None):
    ind = Indent.objects.select_for_update().get(pk=indent.pk)
    check_version(ind, expected_version)
    note = (note or "").strip()
    if action == "submit":
        if ind.status not in EDITABLE:
            raise DomainError("Cannot submit from this status", code="INVALID_TRANSITION", status=409)
        if not ind.lines.exists():
            raise DomainError("Add at least one line", field_errors={"allocations": ["required"]})
        if not ind.document_no:
            ind.document_no = next_document_no(ind.entity, ind.DOC_TYPE)
        engine.submit(ind, user)
        ind.status = S.IN_REVIEW
    elif action in ("approve", "return", "reject"):
        if ind.status != S.IN_REVIEW:
            raise DomainError("Indent is not in review", code="INVALID_TRANSITION", status=409)
        outcome = engine.decide(ind, user, action, note, authz=authz)
        if outcome == "approved":
            ind.status = S.APPROVED  # allocations locked from here
            emit("indent.approved", f"indent:{ind.pk}:approved:{ind.version}", {"id": str(ind.pk)})
        elif outcome == "returned":
            ind.status = S.RETURNED
        elif outcome == "rejected":
            ind.status = S.REJECTED
            _release(ind)
    elif action == "cancel":
        if ind.status not in (S.DRAFT, S.RETURNED, S.IN_REVIEW, S.APPROVED):
            raise DomainError("This indent cannot be cancelled", code="INVALID_TRANSITION", status=409)
        if ind.status != S.DRAFT and not note:
            raise DomainError("A note is required", field_errors={"note": ["required"]})
        if ind.lines.filter(sourced_qty__gt=0).exists():
            raise DomainError("Lines already sent for sourcing cannot be cancelled", code="ALREADY_SOURCED", status=409)
        engine.cancel(ind)
        _release(ind)  # PR-02: release reservations when cancelled
        ind.status = S.CANCELLED
    else:
        raise DomainError(f"Unknown action {action}", code="INVALID_TRANSITION")
    ind.save()
    bump(ind, user)
    if action not in ("approve", "return", "reject"):
        audit(f"indent.{action}", ind, actor=user, reason=note)
    return ind


def permitted_transitions(user, ind, authz):
    out = []
    if ind.status in EDITABLE and authz.can(ind.RESOURCE, "submit", ind).allowed:
        out.append("submit")
    if ind.status == S.IN_REVIEW and engine.eligible_task(ind, user, authz)[0]:
        out += ["approve", "return", "reject"]
    if ind.status in (S.DRAFT, S.RETURNED, S.IN_REVIEW, S.APPROVED) and authz.can(ind.RESOURCE, "submit", ind).allowed \
            and not ind.lines.filter(sourced_qty__gt=0).exists():
        out.append("cancel")
    return out


def auto_indent(mr, user):
    """Approved material request → its approved lines go straight to purchase as an approved indent (the request approval is
    the demand approval), so the buyer starts the quotation (RFQ) at once. Lines already indented are skipped."""
    from django.conf import settings
    if not getattr(settings, "AUTO_INDENT_ON_MR_APPROVAL", True): return None
    lines = [ln for ln in mr.lines.select_related("item", "uom").all() if ln.decision in ("approved", "") and ln.open_to_indent > 0]
    if not lines: return None
    with transaction.atomic():
        ind = Indent.objects.create(org_id=mr.org_id, entity_id=mr.entity_id, project_id=mr.project_id, site_id=mr.site_id,
                                    required_by=mr.need_by, notes=f"From {mr.document_no} (approved request)"[:400],
                                    created_by=user, updated_by=user)
        _allocate(ind, [{"mr_line": ln, "qty": ln.open_to_indent, "remarks": ""} for ln in lines])
        ind.document_no = next_document_no(ind.entity, ind.DOC_TYPE)
        ind.status = S.APPROVED
        ind.save(update_fields=["document_no", "status"])
        audit("indent.auto_from_request", ind, actor=user, reason=mr.document_no)
        emit("indent.approved", f"indent:{ind.pk}:approved:{ind.version}", {"id": str(ind.pk)})
    return ind
