from django.db import transaction
from django.db.models import Q

from core.services import DomainError, audit, bump, check_version, emit, next_document_no
from masters.models import Item, UomConversion
from projects.models import WbsNode
from workflow import engine

from .models import MaterialRequest, MaterialRequestLine

EDITABLE = {MaterialRequest.Status.DRAFT, MaterialRequest.Status.RETURNED}


def general_wbs(project):
    """WBS is optional on a request line: lines without one book to the project's "General (not allocated)" node."""
    from projects.models import WbsNode
    node, _ = WbsNode.objects.get_or_create(project=project, code="GEN", defaults={"name": "General (not allocated)"})
    return node


def _validate_lines(project, lines):
    errors = {}
    for ln in lines:
        if not ln.get("wbs"):
            ln["wbs"] = general_wbs(project)
    for i, ln in enumerate(lines):
        e = []
        if ln["qty"] <= 0:
            e.append("Quantity must be positive")
        item = ln["item"]
        if item.org_id != project.org_id or ln["uom"].org_id != project.org_id:
            e.append("Item and UOM must belong to the project organisation")
        if item.approval == "rejected":
            e.append(f"Item request {item.name} was rejected by stores — choose another item")
        elif not item.is_active and item.approval != "pending":  # a pending new item may be used until stores decide
            e.append("Item is inactive")
        wbs = ln["wbs"]
        if wbs.project_id != project.pk or not wbs.is_active:
            e.append("WBS is inactive or belongs to another project")
        f = ln.get("factor")
        if ln["uom"].pk != item.base_uom_id and f and f > 0 and ln["uom"].org_id == item.org_id and not UomConversion.objects.filter(
                is_active=True, from_uom=ln["uom"], to_uom=item.base_uom).filter(Q(item=item) | Q(item__isnull=True)).exists():
            # Unit picked on the request with its size (e.g. 1 Bag = 50 Kg): saved as this item's conversion.
            UomConversion.objects.create(item=item, from_uom=ln["uom"], to_uom=item.base_uom, factor=f)
        if ln["uom"].pk != item.base_uom_id and not UomConversion.objects.filter(
            is_active=True,
                from_uom=ln["uom"], to_uom=item.base_uom).filter(Q(item=item) | Q(item__isnull=True)).exists():
            e.append("UOM does not match the item and has no conversion")
        if e:
            errors[f"lines[{i}]"] = e
    if not lines:
        errors["lines"] = ["At least one line is required"]
    if errors:
        raise DomainError("Validation failed", field_errors=errors)


def _write_lines(mr, lines):
    mr.lines.all().delete()
    for i, ln in enumerate(lines, start=1):
        MaterialRequestLine.objects.create(request=mr, line_no=i, item=ln["item"], uom=ln["uom"], wbs=ln["wbs"],
                                           qty=ln["qty"], remarks=ln.get("remarks", ""), grade=ln.get("grade", ""), spec=ln.get("spec", ""), usage=ln.get("usage", ""),
                                           length=ln.get("length"), width=ln.get("width"), thickness=ln.get("thickness"))


@transaction.atomic
def create(user, *, project, site, need_by, lines, purpose="", notes="", client_draft_id=""):
    if client_draft_id:
        existing = MaterialRequest.objects.filter(created_by=user, client_draft_id=client_draft_id).first()
        if existing:
            return existing
    _validate_lines(project, lines)
    mr = MaterialRequest.objects.create(
        org_id=project.org_id, entity_id=project.entity_id, project=project, site=site, need_by=need_by,
        purpose=purpose, notes=notes, client_draft_id=client_draft_id, created_by=user, updated_by=user)
    _write_lines(mr, lines)
    audit("create", mr, actor=user)
    return mr


@transaction.atomic
def update(user, mr, expected_version, **data):
    mr = MaterialRequest.objects.select_for_update().get(pk=mr.pk)
    check_version(mr, expected_version)
    if mr.status not in EDITABLE:
        raise DomainError("Only draft or returned requests can be edited", code="NOT_EDITABLE", status=409)
    if data.get("site") and data["site"].project_id != mr.project_id:
        raise DomainError("Site must belong to the request project", field_errors={"siteId": ["Choose a site in this project"]})
    if "lines" in data:
        _validate_lines(mr.project, data["lines"])
        _write_lines(mr, data.pop("lines"))
    for f in ("need_by", "purpose", "notes", "site"):
        if f in data:
            setattr(mr, f, data[f])
    mr.save()
    bump(mr, user)
    audit("update", mr, actor=user)
    return mr


@transaction.atomic
def transition(user, mr, action, expected_version, note="", authz=None):
    mr = MaterialRequest.objects.select_for_update().get(pk=mr.pk)
    check_version(mr, expected_version)
    S = MaterialRequest.Status
    if action == "submit":
        if mr.status not in EDITABLE:
            raise DomainError("Cannot submit from this status", code="INVALID_TRANSITION", status=409)
        if not mr.document_no:
            mr.document_no = next_document_no(mr.entity, mr.DOC_TYPE)
        engine.submit(mr, user)
        mr.status = S.IN_REVIEW
        mr.save(update_fields=["status", "document_no"])
    elif action in ("approve", "return", "reject"):
        if mr.status != S.IN_REVIEW:
            raise DomainError("Request is not in review", code="INVALID_TRANSITION", status=409)
        waiting = [ln.item for ln in mr.lines.select_related("item") if ln.item.approval != "approved"]
        if action == "approve" and waiting:
            raise DomainError("New item waits for stores approval: " + ", ".join(sorted({i.name for i in waiting}))
                              + " (Item master → New item requests). Approve after that, or return the request.", code="ITEM_NOT_APPROVED", status=409)
        outcome = engine.decide(mr, user, action, note, authz=authz)
        if outcome == "approved":
            mr.status = S.APPROVED
            mr.lines.update(approved_qty=models_F("qty"))
            emit("material_request.approved", f"mr:{mr.pk}:approved:{mr.version}", {"id": str(mr.pk)})
        elif outcome in ("returned", "rejected"):
            mr.status = outcome
        mr.save(update_fields=["status"])
    elif action == "cancel":
        if mr.status not in (S.DRAFT, S.RETURNED, S.IN_REVIEW):
            raise DomainError("Only unexecuted requests can be cancelled", code="INVALID_TRANSITION", status=409)
        if mr.status != S.DRAFT and not (note or "").strip():
            raise DomainError("A note is required", field_errors={"note": ["required"]})
        engine.cancel(mr)
        mr.status = S.CANCELLED
        mr.save(update_fields=["status"])
    else:
        raise DomainError(f"Unknown action {action}", code="INVALID_TRANSITION")
    bump(mr, user)
    if action not in ("approve", "return", "reject"):
        audit(action, mr, actor=user, reason=note)
    return mr


def models_F(name):
    from django.db.models import F
    return F(name)


def permitted_transitions(user, mr, authz):
    S = MaterialRequest.Status
    out = []
    if mr.status in EDITABLE and authz.can(mr.RESOURCE, "submit", mr).allowed:
        out += ["submit", "cancel"]
    if mr.status == S.IN_REVIEW:
        task, _ = engine.eligible_task(mr, user, authz)
        if task:
            out += ["approve", "return", "reject"]
        if mr.created_by_id == user.pk:
            out.append("cancel")
    return out
