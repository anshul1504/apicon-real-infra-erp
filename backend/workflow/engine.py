"""Approval engine. Documents call submit()/decide(); the engine never auto-approves on escalation."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, emit
from iam.authz import Authz

from .models import ApprovalTemplate, WorkflowInstance, WorkflowTask

NOTE_REQUIRED = {"return", "reject"}


def _label(doc):
    return doc._meta.label_lower


def active_instance(doc):
    return (WorkflowInstance.objects.filter(object_type=_label(doc), object_id=doc.pk,
                                            status=WorkflowInstance.Status.IN_REVIEW).first())


@transaction.atomic
def submit(doc, user, *, amount=None):
    """Materialise the route at submit (WF-02). Returns the instance."""
    tpl = (ApprovalTemplate.objects.filter(org_id=doc.org_id, doc_type=doc.DOC_TYPE, is_active=True)
           .order_by("-version").first())
    if not tpl:
        raise DomainError(f"No active approval template for {doc.DOC_TYPE}", code="NO_APPROVAL_TEMPLATE")
    stages = [s for s in tpl.stages.all() if s.applies(amount)]
    if not stages:
        raise DomainError("No approval stage applies to this amount", code="NO_APPROVAL_STAGE")
    first_seq = min(s.sequence for s in stages)
    inst = WorkflowInstance.objects.create(
        object_type=_label(doc), object_id=doc.pk, resource=doc.RESOURCE, template=tpl, revision=doc.version,
        current_sequence=first_seq, entity_id=doc.entity_id, project_id=doc.project_id,
        site_id=getattr(doc, "site_id", None), amount=amount, submitted_by=user)
    now = timezone.now()
    for s in stages:
        WorkflowTask.objects.create(
            instance=inst, sequence=s.sequence, stage_name=s.name, sla_hours=s.sla_hours, roles=s.roles, action=s.action,
            separation_of_duties=s.separation_of_duties,
            status=WorkflowTask.Status.PENDING if s.sequence == first_seq else WorkflowTask.Status.WAITING,
            due_at=now + timedelta(hours=s.sla_hours) if s.sequence == first_seq else None)
    _freeze_evidence(inst, doc)
    emit("workflow.task_opened", f"wf:{inst.pk}:{first_seq}:open", {"instance": str(inst.pk)})
    return inst


def _freeze_evidence(inst, doc):
    """PR-15: link the exact current attachment revisions (with checksums) to this approval route."""
    from files.models import ApprovalEvidence, FileObject
    files = FileObject.objects.filter(org_id=doc.org_id, owner_type=_label(doc), owner_id=doc.pk, status="complete",
                                      is_removed=False, is_current=True)
    ApprovalEvidence.objects.bulk_create([ApprovalEvidence(instance=inst, file=f, revision=f.revision, checksum_sha256=f.checksum_sha256,
                                                           doc_type=f.doc_type, filename=f.filename) for f in files])


# Client 2027-01-02: Super admin may approve a GRN even if they made it or cleared the earlier stage.
SUPER_ADMIN_SOD_FREE = {"goods_receipt"}


def self_approval_exempt(user, resource, authz=None):
    """Client-approved exception to maker-checker: per person (User.self_approval_resources) or Super admin on listed resources."""
    if resource in (getattr(user, "self_approval_resources", None) or []):
        return True
    return resource in SUPER_ADMIN_SOD_FREE and (authz or Authz(user)).has_any_role("SUPER_ADMIN")


def task_roles(task):
    """Roles that may decide a stage: the stage's roles plus Super admin (client: every approval also reaches super admin)."""
    r = list(task.roles or [])
    return r if not r or "SUPER_ADMIN" in r else r + ["SUPER_ADMIN"]


def eligible_task(doc, user, authz=None, inst=None):
    """Return (task, decision) the user may act on now, or (None, reason)."""
    authz = authz or Authz(user)
    inst = inst or active_instance(doc)
    if not inst:
        return None, "NOT_IN_REVIEW"
    reason = "NO_GRANT"
    for task in inst.tasks.filter(status=WorkflowTask.Status.PENDING):
        d = authz.can(inst.resource, task.action, doc, amount=inst.amount, roles=task_roles(task))
        if not d.allowed:
            reason = d.reason
            continue
        exempt = self_approval_exempt(user, inst.resource, authz)
        if task.separation_of_duties and not exempt and user.pk in (inst.submitted_by_id, getattr(doc, "created_by_id", None)):
            reason = "SELF_APPROVAL"
            continue
        if inst.tasks.filter(decided_by=user, status=WorkflowTask.Status.APPROVED).exists() and task.separation_of_duties and not exempt:
            reason = "ALREADY_APPROVED_EARLIER_STAGE"
            continue
        return task, d
    return None, reason


@transaction.atomic
def decide(doc, user, action, note="", authz=None):
    """action ∈ approve | return | reject. Returns final outcome: 'pending' | 'approved' | 'returned' | 'rejected'."""
    if action not in ("approve", "return", "reject"):
        raise DomainError(f"Unknown decision {action}")
    if action in NOTE_REQUIRED and not (note or "").strip():
        raise DomainError("A note is required", field_errors={"note": ["required"]})
    inst = WorkflowInstance.objects.select_for_update().filter(
        object_type=_label(doc), object_id=doc.pk, status=WorkflowInstance.Status.IN_REVIEW).first()
    if not inst:
        raise DomainError("Document is not in review", code="NOT_IN_REVIEW", status=409)
    task, d = eligible_task(doc, user, authz, inst)
    if not task:
        raise Forbidden("You cannot decide this approval", code=d)
    if task.separation_of_duties and user.pk in (inst.submitted_by_id, getattr(doc, "created_by_id", None)):
        audit("workflow.self_approval", doc, actor=user, reason="Maker-checker exception for this person (client approved)",
              data={"resource": inst.resource, "action": action})
    now = timezone.now()
    task.status = {"approve": "approved", "return": "returned", "reject": "rejected"}[action]
    task.decided_by, task.decided_role, task.decided_at, task.note = user, d.role, now, note or ""
    task.delegated_from = d.delegated_from
    task.save()
    audit(f"workflow.{action}", doc, actor=user, role=d.role, reason=note,
          data={"stage": task.stage_name, "delegated_from": str(d.delegated_from or "")})

    if action in ("return", "reject"):
        inst.tasks.filter(status__in=["pending", "waiting"]).update(status=WorkflowTask.Status.SUPERSEDED)
        inst.status = "returned" if action == "return" else "rejected"
        inst.closed_at = now
        inst.save()
        return inst.status

    if inst.tasks.filter(sequence=inst.current_sequence, status=WorkflowTask.Status.PENDING).exists():
        return "pending"  # parallel stage still waiting
    nxt = inst.tasks.filter(status=WorkflowTask.Status.WAITING).order_by("sequence").first()
    if nxt:
        inst.current_sequence = nxt.sequence
        inst.save(update_fields=["current_sequence"])
        for t in inst.tasks.filter(sequence=nxt.sequence, status=WorkflowTask.Status.WAITING):
            t.status = WorkflowTask.Status.PENDING
            t.due_at = now + timedelta(hours=t.sla_hours)
            t.save(update_fields=["status", "due_at"])
        emit("workflow.task_opened", f"wf:{inst.pk}:{nxt.sequence}:open", {"instance": str(inst.pk)})
        return "pending"
    inst.status = WorkflowInstance.Status.APPROVED
    inst.closed_at = now
    inst.save()
    return "approved"


def cancel(doc):
    inst = active_instance(doc)
    if inst:
        inst.tasks.filter(status__in=["pending", "waiting"]).update(status=WorkflowTask.Status.SUPERSEDED)
        inst.status = WorkflowInstance.Status.CANCELLED
        inst.closed_at = timezone.now()
        inst.save()


def history(doc):
    out = []
    for inst in WorkflowInstance.objects.filter(object_type=_label(doc), object_id=doc.pk).order_by("submitted_at"):
        out.append({
            "revision": inst.revision, "status": inst.status, "submittedAt": inst.submitted_at,
            "submittedBy": inst.submitted_by.get_full_name() or inst.submitted_by.username,
            "tasks": [{"stage": t.stage_name, "status": t.status, "roles": t.roles,
                       "decidedBy": (t.decided_by.get_full_name() or t.decided_by.username) if t.decided_by else None,
                       "decidedRole": t.decided_role, "decidedAt": t.decided_at, "note": t.note,
                       "dueAt": t.due_at} for t in inst.tasks.select_related("decided_by")],
            "evidence": [{"fileId": str(e.file_id), "filename": e.filename, "revision": e.revision, "docType": e.doc_type or "other",
                          "checksum": e.checksum_sha256} for e in inst.evidence.all()],
        })
    return out


def inbox(user):
    """Pending tasks the user can decide now (GET /me/approvals)."""
    authz = Authz(user)
    roles = authz.roles()
    if not roles:
        return []
    from django.apps import apps
    out = []
    tasks = (WorkflowTask.objects.filter(status=WorkflowTask.Status.PENDING, instance__status="in_review")
             .select_related("instance").order_by("due_at"))
    for t in tasks:
        if not roles & set(task_roles(t)):
            continue
        inst = t.instance
        model = apps.get_model(inst.object_type)
        doc = model.objects.filter(pk=inst.object_id).first()
        if not doc:
            continue
        task, _ = eligible_task(doc, user, authz, inst)
        if task and task.pk == t.pk:
            out.append((t, doc))
    return out


RECORD_PATHS = {"contractor_bill":"/contracts/invoices/{}","contractor_settlement":"/contracts/invoices/settlements/{}","completion_certificate": "/contracts/completion/{}", "wo_snag_waiver": "/contracts/completion/waivers/{}","contract_attendance": "/contracts/labour-report/attendance?record={}","measurement": "/contracts/measurements/{}", "labour_report": "/contracts/labour-report/{}","work_order": "/contracts/work-orders/{}", "wo_variation": "/contracts/variations/{}","bbs":"/projects/bbs/{}", "contract_terms":"/projects/contract-admin", "eot":"/projects/contract-admin", "contract_advance":"/projects/contract-admin", "price_variation":"/projects/contract-admin", "budget":"/projects/budget/{}", "estimate":"/projects/estimates/{}", "drawing":"/projects/drawings/revisions/{}", "dpr":"/projects/dpr/{}", "schedule":"/projects/schedule/{}", "wbs_change":"/projects/wbs/changes/{}", "project_correction":"/projects/master/corrections/{}", "work_catalogue":"/projects/works/{}", "schedule_of_rates":"/projects/rate-schedules/{}", "client_boq":"/projects/boq/{}","contract_security":"/projects/securities/{}", "contract_security_action":"/projects/securities/actions/{}","tender": "/projects/tenders/{}", "client_agreement": "/projects/agreements/{}","material_estimate": "/procurement/consumption/estimates/{}", "material_bill": "/procurement/billing/{}","gate_pass": "/procurement/gate-pass/{}", "material_transfer": "/procurement/transfers/{}", "transfer_receipt": "/procurement/transfers/receipts/{}", "transfer_discrepancy": "/procurement/transfers/discrepancies/{}", "purchase_return": "/procurement/returns/{}", "purchase_return_credit": "/procurement/returns/credits/{}", "stock_adjustment": "/procurement/warehousing/adjustments/{}", "material_issue": "/procurement/issues/returns/{}", "goods_receipt": "/procurement/grn/{}", "raw_material_qc": "/procurement/quality-check/{}", "material_request": "/procurement/material-requests/{}", "vendor": "/vendors/list/{}",
                "indent": "/procurement/indents/{}", "rfq": "/procurement/rfqs/{}",
                "award": "/procurement/comparison/{}",
                "purchase_order": "/procurement/purchase-orders/{}"}


from vendors.integration import PATHS as VENDOR_PATHS
RECORD_PATHS.update(VENDOR_PATHS)
from quality.integration import PATHS as QC_PATHS
from snags.integration import PATHS as SNAG_PATHS
from bridge_quality.integration import PATHS as BRIDGE_QA_PATHS
RECORD_PATHS.update(QC_PATHS)
RECORD_PATHS.update(SNAG_PATHS)
RECORD_PATHS.update(BRIDGE_QA_PATHS)
from sales.integration import PATHS as SALES_PATHS
RECORD_PATHS.update(SALES_PATHS)
from labour.integration import PATHS as LABOUR_PATHS
RECORD_PATHS.update(LABOUR_PATHS)
from assets.integration import PATHS as ASSET_PATHS
RECORD_PATHS.update(ASSET_PATHS)
from plant.integration import PATHS as PLANT_PATHS
RECORD_PATHS.update(PLANT_PATHS)
from hr.integration import PATHS as HR_PATHS
RECORD_PATHS.update(HR_PATHS)
from accounting.integration import PATHS as ACCOUNTING_PATHS
RECORD_PATHS.update(ACCOUNTING_PATHS)
from helpdesk.integration import PATHS as HELPDESK_PATHS
RECORD_PATHS.update(HELPDESK_PATHS)
from security.integration import PATHS as SECURITY_PATHS
RECORD_PATHS.update(SECURITY_PATHS)

def record_link(resource, pk):
    """Web route of a workflow document (inbox, assistant, notifications)."""
    return RECORD_PATHS.get(resource, "/inbox").format(pk)
