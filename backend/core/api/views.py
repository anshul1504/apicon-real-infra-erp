from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from iam import job_profiles, modules
from iam.authz import Authz
from workflow import engine


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def me(request):
    u = request.user
    a = Authz(u)
    roles = sorted(a.roles())
    from hr.models import Employee
    emp = Employee.objects.filter(user=u).exclude(status__in=["cancelled", "rejected"]).values("designation").first()
    designation = (emp or {}).get("designation") or u.job_title or ""
    return Response({"id": str(u.pk), "username": u.username, "name": u.get_full_name() or u.username, "designation": designation,
                     "email": u.email, "has_avatar": bool(u.avatar), "version": u.version, "roles": roles, "modules": modules.for_roles(roles, job_profiles.allowed_modules(u, roles)), "profiles": job_profiles.mine(roles), "language": u.preferred_language,
                     "displayTimeZone": settings.DISPLAY_TIME_ZONE,
                     "mustChangePassword": u.must_change_password})


@extend_schema(responses=serializers.ListField())
@api_view(["GET"])
def contexts(request):
    """GET /contexts — authorised entity → project → site tree (ORG-01, AI-03 list_contexts)."""
    return Response({"items": Authz(request.user).contexts()})


def _award_title(doc):
    """Award in Approvals: vendor + each item with its size / spec, so the approver sees what is ordered."""
    if doc._meta.label_lower != "procurement.award":
        return ""
    try:
        rows = list(doc.lines.select_related("vendor", "rfq_line__item", "rfq_line__uom"))
        vendors = ", ".join(sorted({r.vendor.legal_name for r in rows}))
        items = "; ".join(f"{r.rfq_line.item.name}{f' ({r.rfq_line.spec})' if r.rfq_line.spec else ''} — {r.qty.normalize():f} {r.rfq_line.uom.code}"
                          for r in rows)
        return f"{vendors} · {items}"[:400]
    except Exception:
        return ""


@extend_schema(responses=serializers.ListField())
@api_view(["GET"])
def my_approvals(request):
    items = [approval_item(task, doc) for task, doc in engine.inbox(request.user)]
    items += item_request_approvals(request.user) + mr_waiting_lines(request.user) + po_advance_approvals(request.user)
    return Response({"items": items, "nextCursor": None})


def po_advance_approvals(user):
    """Advance requests on POs waiting for the PO approver / management (maker-checker)."""
    from iam.authz import Authz
    from procurement.models import PoAdvance
    a, out = Authz(user), []
    qs = (PoAdvance.objects.filter(po__org=user.org, status="requested", cancelled=False).exclude(requested_by=user)
          .select_related("po__project", "po__vendor", "requested_by").order_by("requested_at")[:200])
    for x in qs:
        po = x.po
        if not a.can(po.RESOURCE, "approve", po).allowed: continue
        out.append({"taskId": f"poadv:{x.pk}", "stage": "Advance approval", "dueAt": None, "resource": "purchase_order", "recordId": str(po.pk),
                    "documentNo": po.document_no or "PO draft", "link": f"/procurement/purchase-orders/{po.pk}", "title": f"Advance ₹{x.amount:,.0f} · {po.vendor.legal_name}" + (f" — {x.note[:120]}" if x.note else ""),
                    "status": po.status, "version": po.version, "projectId": str(po.project_id), "projectIds": [str(po.project_id)],
                    "submittedBy": x.requested_by.get_full_name() or x.requested_by.username, "submittedAt": x.requested_at,
                    "register": "PO Advance", "amount": str(x.amount), "decideApi": None, "noteRequired": [], "stageRoles": [], "project": po.project.code})
    return out


def mr_waiting_lines(user):
    """Approved material requests with lines left waiting (line-wise approval) stay in Approvals until each line is decided."""
    from iam.authz import Authz
    from procurement.models import MaterialRequest
    a, out = Authz(user), []
    qs = (MaterialRequest.objects.filter(org=user.org, status="approved", lines__decision="waiting", lines__item__approval="approved")
          .distinct().select_related("project", "created_by").order_by("need_by")[:200])
    for mr in qs:
        if not a.can(mr.RESOURCE, "approve", mr).allowed: continue
        n = mr.lines.filter(decision="waiting").count()
        out.append({"taskId": f"mrl:{mr.pk}", "stage": "Lines waiting", "dueAt": None, "resource": "material_request", "recordId": str(mr.pk),
                    "documentNo": mr.document_no, "link": f"/procurement/material-requests/{mr.pk}", "title": f"{n} line{'s' if n > 1 else ''} waiting approval",
                    "status": mr.status, "version": mr.version, "projectId": str(mr.project_id), "projectIds": [str(mr.project_id)],
                    "submittedBy": mr.created_by.get_full_name() or mr.created_by.username, "submittedAt": mr.updated_at,
                    "register": "Material Request", "amount": None, "decideApi": None, "noteRequired": [], "stageRoles": [], "project": mr.project.code})
    return out


def item_request_approvals(user):
    """New items asked from a material request wait for stores: they show in Approvals as their own register."""
    from masters.models import Item
    from masters.item_api import may_decide_items
    if not may_decide_items(user): return []
    out = []
    for o in Item.objects.filter(org=user.org, approval="pending").exclude(requested_by__isnull=True).select_related("requested_by", "base_uom").order_by("created_at")[:200]:
        if o.requested_by_id == user.pk and not user.is_superuser: continue
        out.append({"taskId": f"item:{o.pk}", "stage": "Stores review", "dueAt": None, "resource": "item_request", "recordId": str(o.pk),
                    "documentNo": o.code, "link": f"/procurement/items?tab=requests&id={o.pk}", "title": f"{o.name} ({o.base_uom.code})",
                    "status": "pending", "version": 1, "projectId": "", "projectIds": [],
                    "submittedBy": o.requested_by.get_full_name() or o.requested_by.username, "submittedAt": o.created_at,
                    "register": "New item request", "amount": None, "decideApi": None, "noteRequired": [], "stageRoles": [], "project": ""})
    return out


def approval_item(task, doc):
    """One pending approval as the inbox / phone sees it (also used by the mobile record view)."""
    return {
        "taskId": str(task.pk), "stage": task.stage_name, "dueAt": task.due_at,
        "resource": task.instance.resource, "recordId": str(doc.pk), "documentNo": doc.document_no,
        "link": engine.record_link(task.instance.resource, doc.pk),
        "title": _award_title(doc) or getattr(doc, "legal_name", "") or getattr(doc, "purpose", ""),
        "status": doc.status, "version": doc.version, "projectId": str(doc.project_id or ""),
        "projectIds": sorted({str(p) for p in (doc.project_id, getattr(doc, 'destination_project_id', None), getattr(doc, 'origin_project_id', None)) if p}),
        "submittedBy": task.instance.submitted_by.get_full_name() or task.instance.submitted_by.username,
        "submittedAt": task.instance.submitted_at,
        "register": doc._meta.verbose_name.title(), "amount": task.instance.amount,
        "decideApi": f"{DECIDE_API[task.instance.resource]}/{doc.pk}/transitions" if task.instance.resource in DECIDE_API else None,
        "noteRequired": sorted(engine.NOTE_REQUIRED), "stageRoles": task.roles,
        "project": getattr(getattr(doc, 'project', None), 'code', '') if getattr(doc, 'project_id', None) else '',
    }


# MB-02: registers whose approve / return / reject run through their own `/{api}/{id}/transitions` endpoint with
# {action, expectedVersion, note} — the phone calls exactly what the web detail page calls (same RBAC, version check and
# domain effects). Registers with extra decision inputs are opened in the ERP instead.
DECIDE_API = {"asset": "assets", "asset_depreciation": "asset-depreciation", "asset_disposal": "asset-disposals", "asset_issue": "asset-issues",
              "asset_maintenance": "asset-maintenance", "asset_verification": "asset-verifications", "attendance_period": "attendance-periods",
              "attendance_regularization": "attendance-regularizations", "candidate": "candidates", "cash_forecast": "cash-forecasts",
              "client_certificate": "client-certificates", "client_measurement": "client-measurements", "client_receipt": "client-receipts",
              "employee_change": "employee-changes", "employee_document": "employee-documents", "employee_separation": "employee-exits",
              "employee_loan": "employee-loans", "employee_transfer": "employee-transfers", "employee": "employees", "expense_claim": "expense-claims",
              "gl_account": "gl-accounts", "insurance_policy": "insurance-policies", "journal": "journals", "labour_attendance": "labour-attendance",
              "labour_payment": "labour-payments", "labour_rate": "labour-rates", "labour_trade": "labour-trades", "labour_wage": "labour-wages",
              "labour_worker": "labour-workers", "leave_request": "leave-requests", "machine_booking": "machine-bookings", "machine_downtime": "machine-downtime",
              "machine_fuel": "machine-fuel", "machine_log": "machine-logs", "machine_meter": "machine-meter-resets", "machine_repair": "machine-repairs",
              "machine_service": "machine-services", "machine_spec": "machine-specs", "machine_work_order": "machine-work-orders", "machine": "machines",
              "overtime": "overtime-claims", "payroll_config": "payroll-configs", "payroll_run": "payroll-runs", "posting_policy": "posting-policies",
              "ra_bill": "ra-bills", "review_cycle": "review-cycles", "sales_order": "sales-orders", "tenant_allotment": "tenant-allotments",
              "tenant_case": "tenant-cases", "vacancy": "vacancies", "vendor_payment": "vendor-payments",
              "award": "awards", "bank_reconciliation": "bank-reconciliations", "bbs": "bbs", "budget": "budgets",
              "contractor_settlement": "contractor-settlements", "dpr": "dprs", "drawing": "drawing-revisions", "estimate": "estimates",
              "financial_statement": "financial-statements", "indent": "indents", "loan_revision": "loan-revisions",
              "material_bill": "material-bills", "material_issue": "material-returns", "material_request": "material-requests",
              "parking_allocation": "parking", "project_correction": "project-corrections", "purchase_order": "purchase-orders",
              "purchase_return_credit": "purchase-return-credits", "purchase_return": "purchase-returns", "schedule": "schedules",
              "quality_snag_waiver": "snag-waivers", "stock_adjustment": "stock-adjustments", "tally_export": "tally-exports",
              "tax_working": "tax-working", "vendor": "vendors", "wbs_change": "wbs-changes", "wo_variation": "wo-variations",
              "work_catalogue": "work-catalogue", "work_order": "work-orders"}


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def my_approval_history(request):
    """GET /me/approvals/history?kind=submitted|decided — documents I sent for approval (with where they are now) or decisions I took."""
    from django.apps import apps
    from workflow.models import WorkflowInstance, WorkflowTask
    kind = request.query_params.get("kind", "submitted")
    if kind not in ("submitted", "decided"):
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"kind": "Use submitted or decided."})
    from iam.authz import Authz
    authz, rows = Authz(request.user), []
    if kind == "submitted":
        pairs = [(i, None) for i in WorkflowInstance.objects.filter(submitted_by=request.user).order_by("-submitted_at")[:100]]
    else:
        pairs = [(t.instance, t) for t in WorkflowTask.objects.filter(decided_by=request.user).select_related("instance").order_by("-decided_at")[:100]]
    for inst, t in pairs:
        try:
            doc = apps.get_model(inst.object_type).objects.filter(pk=inst.object_id).first()
        except LookupError:
            doc = None
        if not doc or not authz.can(inst.resource, "view", doc).allowed:  # access revoked since: not listed
            continue
        pending = inst.tasks.filter(status="pending").order_by("sequence").first() 
        rows.append({"id": str(t.pk if t else inst.pk), "documentNo": getattr(doc, "document_no", "") or "Draft", "register": doc._meta.verbose_name.title(),
                     "resource": inst.resource, "link": engine.record_link(inst.resource, doc.pk), "status": doc.status, "workflow": inst.status,
                     "stage": (t.stage_name if t else (pending.stage_name if pending else "")), "decision": (t.action or t.status) if t else "",
                     "note": t.note if t else "", "at": (t.decided_at if t else inst.submitted_at), "amount": inst.amount,
                     "waitingFor": (", ".join(r.replace("_", " ").title() for r in pending.roles) if pending and not t else "")})
    return Response({"items": rows})


@extend_schema(responses=serializers.DictField())
@api_view(["GET"])
def letterhead(request):
    """GET /letterhead?entity=|project= — company block for printed documents (name, address, GSTIN, PAN) of an entity in the user's org."""
    from core.models import LegalEntity as Entity, Project
    q = request.query_params
    e = None
    try:
        if q.get("entity"):
            e = Entity.objects.filter(pk=q["entity"], org=request.user.org).first()
        elif q.get("project"):
            p = Project.objects.filter(pk=q["project"], org=request.user.org).select_related("entity").first()
            e = p.entity if p else None
    except Exception:
        e = None
    if not e:
        from django.http import Http404
        raise Http404
    return Response({"name": e.name, "address": e.address, "city": e.city, "state": e.state, "pincode": e.pincode, "gstin": e.gstin, "pan": e.pan})
