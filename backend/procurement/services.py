from django.db import transaction
from django.db.models import Q

from core.services import DomainError, audit, bump, check_version, emit, next_document_no
from masters.models import Item, UomConversion
from projects.models import WbsNode
from workflow import engine

from .models import Indent, MaterialRequest, MaterialRequestLine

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


PURCHASE_ROLES = {"PROCUREMENT_BUYER", "PROCUREMENT_APPROVER", "SUPER_ADMIN", "ORG_ADMIN"}


def is_purchase(authz):
    try:
        return bool(set(authz.roles()) & PURCHASE_ROLES)
    except Exception:
        return False


def can_review_edit(user, mr, authz):
    """Who may change a request after it left the requester: its current approver (in review) and purchase (in review /
    approved, until an RFQ, PO, reservation or issue has used it)."""
    S = MaterialRequest.Status
    if mr.status == S.IN_REVIEW:
        if is_purchase(authz):
            return True
        try:
            return bool(engine.eligible_task(mr, user, authz)[0])
        except Exception:
            return False
    if mr.status == S.APPROVED:
        return is_purchase(authz)
    return False


def _approved_lock(mr):
    """Why an approved request can no longer be edited here (None = free to edit)."""
    for ln in mr.lines.all():
        if ln.reserved_qty > 0 or ln.issued_qty > 0 or ln.stock_issues.exists():
            return "Stock is already reserved / issued against this request"
        for al in ln.indent_allocations.select_related("line"):
            if al.line.sourced_qty > 0:
                return f"RFQ / PO already started on indent {al.line.indent.document_no} — change it there"
    return None


@transaction.atomic
def review_edit(user, mr, expected_version, authz, **data):
    """Approver / purchase edits a submitted or approved request: items, qty, size, need-by, site, notes. Approved requests
    get their auto indent rebuilt from the edited lines."""
    from .indents import auto_indent
    mr = MaterialRequest.objects.select_for_update().get(pk=mr.pk)
    check_version(mr, expected_version)
    if not can_review_edit(user, mr, authz):
        raise DomainError("You cannot edit this request now", code="NOT_EDITABLE", status=409)
    S = MaterialRequest.Status
    if data.get("site") and data["site"].project_id != mr.project_id:
        raise DomainError("Site must belong to the request project", field_errors={"siteId": ["Choose a site in this project"]})
    approved = mr.status == S.APPROVED
    if approved and "lines" in data:
        why = _approved_lock(mr)
        if why:
            raise DomainError(why, code="NOT_EDITABLE", status=409)
    if "lines" in data:
        _validate_lines(mr.project, data["lines"])
        if approved:  # undo the auto indent made from the old lines
            for ln in mr.lines.all():
                for al in list(ln.indent_allocations.select_related("line__indent")):
                    il, ind = al.line, al.line.indent
                    al.delete()
                    if not il.allocations.exists():
                        il.delete()
                    if not ind.lines.exists() and ind.status != Indent.Status.CANCELLED:
                        ind.status = Indent.Status.CANCELLED
                        ind.save(update_fields=["status"])
        _write_lines(mr, data.pop("lines"))
        if approved:
            for ln in mr.lines.all():
                ln.approved_qty, ln.decision, ln.decided_by = ln.qty, "approved", user
                ln.save(update_fields=["approved_qty", "decision", "decided_by"])
    for f in ("need_by", "purpose", "notes", "site"):
        if f in data:
            setattr(mr, f, data[f])
    mr.save()
    bump(mr, user)
    audit("material_request.review_edit", mr, actor=user, data={"status": mr.status})
    if approved:
        try:
            auto_indent(mr, user)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("auto indent after edit failed for %s", mr.pk)
    if mr.created_by_id and mr.created_by_id != user.pk:
        try:
            _tell(mr.created_by, f"mr-edit:{mr.pk}:{mr.version}", f"{mr.document_no} edited by {user.get_full_name() or user.username}"[:200],
                  "Items / quantities were changed after you submitted — open to see the current request.", mr)
        except Exception:
            pass
    return mr


@transaction.atomic
def transition(user, mr, action, expected_version, note="", authz=None, lines=None):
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
        plan = approval_plan(mr, lines) if action == "approve" else None
        outcome = engine.decide(mr, user, action, note, authz=authz)
        if outcome == "approved":
            mr.status = S.APPROVED
            for ln, qty, dec, n, sp in plan:
                ln.approved_qty, ln.decision, ln.decision_note, ln.approved_spec, ln.decided_by = qty, dec, n, sp, user
                ln.save(update_fields=["approved_qty", "decision", "decision_note", "approved_spec", "decided_by"])
            emit("material_request.approved", f"mr:{mr.pk}:approved:{mr.version}", {"id": str(mr.pk)})
        elif outcome in ("returned", "rejected"):
            mr.status = outcome
        mr.save(update_fields=["status"])
        if outcome in ("approved", "returned", "rejected") and mr.created_by_id != user.pk:
            tell_requester(mr, user, outcome, note)
        if outcome == "approved":
            _auto_indent(mr, user)
            tell_followers(mr, user)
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


def approval_plan(mr, lines=None):
    """Line-wise approve. `lines` = [{id, approvedQty?}] the approver ticked (None = all). Unticked lines, and lines whose new
    item still waits for stores, stay 'waiting' (approved qty 0) — the approver decides them later. At least one line must pass."""
    from decimal import Decimal, InvalidOperation
    pick, other = None, {}
    if lines is not None:
        pick = {}
        for x in lines:
            if x.get("action") in ("reject", "hold"):
                n = str(x.get("note") or "").strip()
                if x["action"] == "reject" and not n: raise DomainError("Write a remark for the rejected line", field_errors={"lines": ["Remark required"]})
                other[str(x.get("id"))] = (x["action"], n[:200]); continue
            try: q = Decimal(str(x.get("approvedQty"))) if x.get("approvedQty") not in (None, "") else None
            except InvalidOperation: raise DomainError("Approved quantity must be a number", field_errors={"lines": ["Invalid quantity"]})
            if q is not None and q <= 0: raise DomainError("Approved quantity must be more than 0 — untick the line to keep it waiting", field_errors={"lines": ["Quantity > 0"]})
            pick[str(x.get("id"))] = (q, str(x.get("spec") or "").strip()[:300], str(x.get("note") or "").strip()[:200])
    plan, held_items = [], set()
    for ln in mr.lines.select_related("item"):
        act, n = other.get(str(ln.pk), (None, ""))
        if act == "reject":
            plan.append((ln, Decimal("0"), "rejected", n, "")); continue
        if ln.item.approval != "approved":
            held_items.add(ln.item.name); plan.append((ln, Decimal("0"), "waiting", n or "New item waits for stores approval", "")); continue
        if pick is None or str(ln.pk) in pick:
            q, sp, rmk = pick.get(str(ln.pk)) if pick else (None, "", "")
            if q is not None and q < ln.qty and not rmk:
                raise DomainError(f"Line {ln.line_no}: say why only {q.normalize()} of {ln.qty.normalize()} is approved", field_errors={"lines": ["Reason for less quantity"]})
            plan.append((ln, q if q is not None else ln.qty, "approved", rmk, sp if sp and sp != ln.spec else ""))
        else:
            plan.append((ln, Decimal("0"), "waiting", n, ""))
    if not any(p[2] == "approved" for p in plan):
        if held_items:
            raise DomainError("New item waits for stores approval: " + ", ".join(sorted(held_items))
                              + " (Item master → New item requests). Approve after that, or return the request.", code="ITEM_NOT_APPROVED", status=409)
        raise DomainError("Tick at least one line to approve", field_errors={"lines": ["Select a line"]})
    return plan


@transaction.atomic
def decide_lines(user, mr, expected_version, decisions, authz):
    """Approved request: approve or reject lines left waiting. [{id, action: approve|reject, approvedQty?, note?}]"""
    from decimal import Decimal, InvalidOperation
    mr = MaterialRequest.objects.select_for_update().get(pk=mr.pk)
    check_version(mr, expected_version)
    if mr.status != MaterialRequest.Status.APPROVED:
        raise DomainError("Lines are decided here only after the request is approved", code="INVALID_TRANSITION", status=409)
    by_id = {str(ln.pk): ln for ln in mr.lines.select_related("item")}
    done = []
    for x in decisions or []:
        ln = by_id.get(str(x.get("id")))
        if not ln or ln.decision != "waiting": raise DomainError("Only lines waiting for approval can be decided", field_errors={"lines": ["Not waiting"]})
        act = x.get("action")
        if act == "approve":
            if ln.item.approval != "approved":
                raise DomainError(f"Line {ln.line_no}: {ln.item.name} still waits for stores approval", code="ITEM_NOT_APPROVED", status=409)
            cap = max(ln.qty, ln.proposed_qty or 0)
            try: q = Decimal(str(x.get("approvedQty"))) if x.get("approvedQty") not in (None, "") else (ln.proposed_qty or ln.qty)
            except InvalidOperation: raise DomainError("Approved quantity must be a number", field_errors={"lines": ["Invalid quantity"]})
            if q <= 0 or q > cap: raise DomainError(f"Line {ln.line_no}: approve between 0 and {cap.normalize()}", field_errors={"lines": ["Quantity"]})
            if q < (ln.proposed_qty or ln.qty) and not str(x.get("note") or "").strip():
                raise DomainError(f"Line {ln.line_no}: say why less than {(ln.proposed_qty or ln.qty).normalize()} is approved", field_errors={"note": ["Reason for less quantity"]})
            sp = str(x.get("spec") or "").strip()[:300] or ln.proposed_spec or ln.approved_spec
            if ln.proposed_by_id and ln.proposed_by_id != user.pk:
                _tell(ln.proposed_by, f"mr-chg-ok:{ln.pk}:{mr.version}", f"{mr.document_no} L{ln.line_no}: change approved", f"{ln.item.name}: {q.normalize()} {sp}".strip(), mr)
            ln.approved_qty, ln.decision, ln.decision_note, ln.approved_spec = q, "approved", str(x.get("note") or "").strip()[:200], ("" if sp == ln.spec else sp)
        elif act == "reject":
            n = str(x.get("note") or "").strip()
            if not n: raise DomainError("Say why the line is rejected", field_errors={"note": ["required"]})
            if ln.proposed_by_id and ln.proposed_by_id != user.pk:
                _tell(ln.proposed_by, f"mr-chg-no:{ln.pk}:{mr.version}", f"{mr.document_no} L{ln.line_no}: change rejected", n[:200], mr)
            ln.approved_qty, ln.decision, ln.decision_note = Decimal("0"), "rejected", n[:200]
        else:
            raise DomainError("Choose approve or reject")
        ln.decided_by, ln.proposed_qty, ln.proposed_spec, ln.proposed_note, ln.proposed_by = user, None, "", "", None
        ln.save(update_fields=["approved_qty", "decision", "decision_note", "approved_spec", "decided_by", "proposed_qty", "proposed_spec", "proposed_note", "proposed_by"])
        done.append(f"L{ln.line_no} {ln.item.name}: {'approved ' + str(ln.approved_qty.normalize()) if act == 'approve' else 'rejected'}" + (f" — {ln.decision_note}" if ln.decision_note else ""))
    if not done: raise DomainError("Choose a line")
    bump(mr, user)
    audit("lines_decided", mr, actor=user, reason=", ".join(done)[:400])
    if any("approved" in x for x in done):
        _auto_indent(mr, user)
        tell_followers(mr, user)
    emit("material_request.approved", f"mr:{mr.pk}:lines:{mr.version}", {"id": str(mr.pk)})
    try:
        from notify.services import _add
        if mr.created_by_id != user.pk:
            _add(mr.created_by, f"mr-lines:{mr.pk}:{mr.version}", "approval", f"{mr.document_no}: lines decided", "; ".join(done)[:500], f"/procurement/material-requests/{mr.pk}", "info")
    except Exception:  # notice is best effort
        pass
    return mr


def tell_requester(mr, user, outcome, note=""):
    """The person who raised the request sees the decision line by line, with every remark."""
    who = user.get_full_name() or user.username
    if outcome == "approved":
        parts = []
        for ln in mr.lines.select_related("item", "uom"):
            q = f"{ln.approved_qty.normalize()}/{ln.qty.normalize()} {ln.uom.code}"
            tag = {"approved": f"approved {q}", "waiting": "later", "rejected": "rejected"}.get(ln.decision, f"approved {q}")
            parts.append(f"L{ln.line_no} {ln.item.name}: {tag}" + (f" — {ln.decision_note}" if ln.decision_note else "")
                         + (f" (spec: {ln.approved_spec})" if ln.approved_spec else ""))
        body = "; ".join(parts) + (f". Remark: {note}" if note else "")
        title = f"{mr.document_no} approved by {who}"
    else:
        body, title = note or "", f"{mr.document_no} {outcome} by {who}"
    _tell(mr.created_by, f"mr-dec:{mr.pk}:{mr.version}", title[:200], body[:500], mr)


def _auto_indent(mr, user):
    import logging
    from .indents import auto_indent
    try:
        auto_indent(mr, user)
    except Exception:  # the request stays approved; purchase can still raise the indent by hand
        logging.getLogger(__name__).exception("auto indent failed for %s", mr.pk)


FOLLOW_ROLES = ["PROCUREMENT_BUYER", "PROCUREMENT_APPROVER", "STORE_KEEPER", "STORE_CHECKER", "PROJECT_MANAGER", "ORG_ADMIN", "SUPER_ADMIN"]


def tell_followers(mr, user):
    """Approved request: purchase (indent / RFQ / PO), stores (issue from stock), the project manager, admin and super admin
    who can see this request get a notice — each only if the request is within their access."""
    from iam.authz import Authz
    from iam.models import RoleAssignment, User
    ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=FOLLOW_ROLES).values_list("user_id", flat=True)) - {user.pk, mr.created_by_id}
    n = mr.lines.filter(approved_qty__gt=0).count()
    who = user.get_full_name() or user.username
    for u in User.objects.filter(pk__in=ids, is_active=True, party_id__isnull=True):
        try:
            if not Authz(u).can(mr.RESOURCE, "view", mr).allowed: continue
        except Exception:
            continue
        _tell(u, f"mr-ok:{mr.pk}:{mr.version}:{u.pk}", f"{mr.document_no} approved — {n} line{'s' if n != 1 else ''} to fulfil"[:200],
              f"{mr.project.code} · approved by {who}. Indent made — start the quotation (RFQ), or issue from stock.", mr)


def _tell(u, key, title, body, mr):
    try:
        from notify.services import _add
        _add(u, key, "approval", title, body, f"/procurement/material-requests/{mr.pk}", "info")
    except Exception:  # notice is best effort
        pass


@transaction.atomic
def propose_change(user, mr, expected_version, line_id, qty, spec, note):
    """Purchase cannot get the approved spec / quantity: the line goes back to the approver with the proposal."""
    from decimal import Decimal, InvalidOperation
    mr = MaterialRequest.objects.select_for_update().get(pk=mr.pk)
    check_version(mr, expected_version)
    if mr.status != MaterialRequest.Status.APPROVED:
        raise DomainError("Changes are proposed only on an approved request", code="INVALID_TRANSITION", status=409)
    ln = mr.lines.filter(pk=line_id).select_related("item").first()
    if not ln or ln.decision not in ("approved", "") or ln.approved_qty <= 0:
        raise DomainError("Only an approved line can be sent back for a change", field_errors={"lineId": ["Not approved"]})
    if ln.reserved_qty > 0 or ln.issued_qty > 0:
        raise DomainError("Stock is already reserved / issued on this line", code="INVALID_TRANSITION", status=409)
    note = (note or "").strip()
    if not note: raise DomainError("Say what is not available", field_errors={"note": ["required"]})
    try: q = Decimal(str(qty)) if qty not in (None, "") else ln.approved_qty
    except InvalidOperation: raise DomainError("Quantity must be a number", field_errors={"qty": ["Invalid"]})
    if q <= 0: raise DomainError("Quantity must be more than 0", field_errors={"qty": ["> 0"]})
    spec = (spec or "").strip()[:300]
    if q == ln.approved_qty and (not spec or spec == (ln.approved_spec or ln.spec)):
        raise DomainError("Change the quantity or the specification", field_errors={"qty": ["Same as approved"]})
    ln.proposed_qty, ln.proposed_spec, ln.proposed_note, ln.proposed_by = q, spec, note[:200], user
    ln.decision, ln.decision_note, ln.approved_qty = "waiting", f"Purchase asks: {note[:180]}", Decimal("0")
    ln.save(update_fields=["proposed_qty", "proposed_spec", "proposed_note", "proposed_by", "decision", "decision_note", "approved_qty"])
    bump(mr, user)
    audit("change_proposed", mr, actor=user, reason=f"L{ln.line_no}: {q.normalize()} {spec} — {note}"[:400])
    notify_approvers(mr)
    return mr


def notify_approvers(mr):
    """Waiting lines: the request's approvers get a bell notice now (Approvals keeps it until decided)."""
    from iam.authz import Authz
    from iam.models import RoleAssignment, User
    from iam.catalogue import MR_APPROVER_ROLES
    ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=MR_APPROVER_ROLES).values_list("user_id", flat=True))
    for u in User.objects.filter(pk__in=ids, is_active=True, party_id__isnull=True):
        if Authz(u).can(mr.RESOURCE, "approve", mr).allowed:
            _tell(u, f"mr-wait:{mr.pk}:{mr.version}:{u.pk}", f"{mr.document_no}: line needs your decision", "Purchase asked to change a line — approve or reject it", mr)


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
