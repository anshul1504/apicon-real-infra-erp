"""Mobile app API: every ERP register as native lists and record views.

GET /mobile/modules                       modules → registers the user can view (with counts and create rights)
GET /mobile/registers/{resource}          normalised rows (search, status filter, cursor paging) + status facets
GET /mobile/records/{resource}/{id}       normalised record: header, field groups, line table, my pending approval, timeline

Every query is filtered by `Authz.scope_q(resource, 'view')` — the phone can never list or open a record the web
would hide. Creation and full editing still use the ERP's own forms (opened in the app's in-app viewer)."""
from decimal import Decimal

from django.apps import apps
from django.db import models
from django.db.models import Count, Q
from django.http import Http404
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.api.paging import window
from core.app_config import get_config, is_app, module_hidden
from core.search_api import MODELS, TEXT, TITLE, REL_TITLE
from iam.authz import Authz
from workflow.engine import RECORD_PATHS

# app label → (module key, title, colour) in menu order
MODULES = [("procurement", "Procurement & Stores", "#465AA3"), ("vendors", "Vendors", "#7C8BC4"), ("projects", "Projects & Planning", "#367A3F"),
           ("contracts", "Work & Contractors", "#E08E0B"), ("quality", "Quality & Snags", "#DC3545"), ("sales", "Sales & Billing", "#2F8F9D"),
           ("accounting", "Accounts", "#0E121D"), ("hr", "HR & People", "#8E5BD0"), ("labour", "Labour", "#C9671A"),
           ("assets", "Assets", "#4D5765"), ("plant", "Plant & Machinery", "#5B6B2F"), ("helpdesk", "IT Helpdesk", "#1B7F5A")]
APP_MODULE = {"snags": "quality"}
# registers that have an ERP "new" form (verified against the web routes)
NEW_FORM = {"material_request", "indent", "rfq", "purchase_order", "goods_receipt", "material_bill", "gate_pass", "material_transfer", "purchase_return",
            "stock_adjustment", "vendor", "vendor_assessment", "tender", "contract_security", "client_boq", "dpr", "work_catalogue", "work_order",
            "wo_variation", "measurement", "labour_report", "contractor_bill", "completion_certificate", "qc_inspection", "quality_snag", "sales_order",
            "client_measurement", "ra_bill", "client_certificate", "client_receipt", "journal", "vendor_payment", "employee", "leave_request",
            "expense_claim", "candidate", "vacancy", "labour_worker", "labour_attendance", "labour_wage", "asset", "asset_maintenance", "machine",
            "machine_repair", "machine_log"}
SELF_SERVICE = {"leave_request", "expense_claim", "it_ticket"}  # everyone may raise their own
DATE_FIELDS = ("document_date", "date", "report_date", "bill_date", "receipt_date", "voucher_date", "required_by", "bid_deadline", "start_date", "created_at")
AMOUNT_FIELDS = ("grand_total", "total", "net_payable", "net_amount", "amount", "contract_value", "value", "estimated_value")
LABELS = {"rfq": "RFQs", "dpr": "DPRs", "bbs": "BBS schedules", "client_boq": "Client BOQs", "it_ticket": "IT tickets", "ra_bill": "RA bills",
          "raw_material_qc": "Material QC", "qc_inspection": "QC inspections", "wo_variation": "Work order variations"}
SYSTEM = {"created_at", "updated_at", "created_by", "updated_by", "entity", "submitted_at", "submitted_by"}
HIDDEN = {"id", "org", "version", "search_vector", "password", "security_version", "link_nonce", "deleted_at"}


def _model(resource):
    if resource not in MODELS:
        raise Http404
    return apps.get_model(MODELS[resource])


def _viewable(authz):
    return {r for (_role, r, a) in authz.grants if a == "view"} | {"it_ticket"}


def _scoped(request, resource, authz):
    M = _model(resource)
    if resource not in _viewable(authz):
        raise Http404
    if is_app(request) and module_hidden(get_config(request.user.org_id), APP_MODULE.get(M._meta.app_label, M._meta.app_label)):
        raise Http404  # MB-ADMIN: module hidden from the app by the administrator
    q = authz.scope_q(resource, "view")
    if resource == "it_ticket":
        q |= Q(created_by=request.user)
    names = {f.name for f in M._meta.fields}
    qs = M.objects.filter(q)
    ent = request.query_params.get("entity")
    if ent and "entity" in names:
        qs = qs.filter(entity_id=ent)
    return M, names, qs


def _val(v):
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def _row(resource, o, names):
    title = next((str(getattr(o, f)) for f in TITLE if f in names and getattr(o, f, None)), "")
    if resource == "employee":
        title = f"{o.first_name} {o.last_name}".strip()
    doc = getattr(o, "document_no", "") or ""
    sub = " · ".join(str(getattr(o, r)) for r in REL_TITLE if r in names and getattr(o, r + "_id", None))
    date = next((getattr(o, f) for f in DATE_FIELDS if f in names and getattr(o, f, None)), None)
    amt = next((getattr(o, f) for f in AMOUNT_FIELDS if f in names and getattr(o, f, None) is not None), None)
    return {"id": str(o.pk), "documentNo": doc or title or "Draft", "title": title if title != doc else "", "sub": sub,
            "status": getattr(o, "status", "") or "", "date": _val(date), "amount": _val(amt)}


@api_view(["GET"])
def modules(request):
    authz = Authz(request.user)
    view, create = _viewable(authz), {r for (_role, r, a) in authz.grants if a == "create_draft"}
    by = {}
    for resource, label in MODELS.items():
        if resource not in view:
            continue
        M = apps.get_model(label)
        app = APP_MODULE.get(M._meta.app_label, M._meta.app_label)
        try:
            _M, _n, qs = _scoped(request, resource, authz)
            count = qs.count()
        except Exception:
            continue
        path = RECORD_PATHS.get(resource, "")
        base = path.split("/{}")[0] if "{}" in path else path
        by.setdefault(app, []).append({"resource": resource, "label": LABELS.get(resource) or str(M._meta.verbose_name_plural).title(), "count": count,
                                       "newForm": f"{base}/new" if resource in NEW_FORM and (resource in create or resource in SELF_SERVICE) else None,
                                       "webList": base})
    out = [{"key": k, "title": t, "color": c, "registers": sorted(by[k], key=lambda r: -r["count"]), "total": sum(r["count"] for r in by[k])}
           for k, t, c in MODULES if by.get(k)]
    return Response({"items": out})


@api_view(["GET"])
def register(request, resource):
    authz = Authz(request.user)
    M, names, qs = _scoped(request, resource, authz)
    facets = []
    if "status" in names:
        facets = [{"status": r["status"], "count": r["n"]} for r in qs.values("status").annotate(n=Count("pk")).order_by("-n")]
        if request.query_params.get("status"):
            qs = qs.filter(status=request.query_params["status"])
    q = (request.query_params.get("q") or "").strip()[:80]
    if q:
        cols = [f.name for f in M._meta.fields if f.name in TEXT and isinstance(f, models.CharField)]
        for t in q.split():
            cond = Q()
            for c in cols:
                cond |= Q(**{f"{c}__icontains": t})
            qs = qs.filter(cond)
    rel = [r for r in REL_TITLE if r in names]
    qs = qs.select_related(*rel).order_by("-updated_at" if "updated_at" in names else "-pk")
    rows, nxt = window(request, qs, default=30, maximum=100)
    return Response({"resource": resource, "label": LABELS.get(resource) or str(M._meta.verbose_name_plural).title(), "facets": facets,
                     "items": [_row(resource, o, names) for o in rows], "nextCursor": nxt})


def _label(rel):
    """Readable name of a linked record (models without a useful __str__ show their number / name)."""
    if hasattr(rel, "get_full_name") and rel.get_full_name():
        return rel.get_full_name()
    s = str(rel)
    if " object (" not in s:
        return s
    for a in ("document_no", "code", "name", "legal_name", "title", "agreement_no", "reference"):
        v = getattr(rel, a, None)
        if v:
            return str(v)
    return rel._meta.verbose_name.title()


def _display(o, f):
    if isinstance(f, (models.JSONField, models.BinaryField, models.FileField)):
        return None
    if f.choices:
        v = getattr(o, f"get_{f.name}_display")()
    elif isinstance(f, models.ForeignKey):
        if not getattr(o, f.attname):
            return None
        v = _label(getattr(o, f.name))
    else:
        v = getattr(o, f.name)
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, Decimal):
        return f"{v.normalize():f}"
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v)[:500]


def _lines(o):
    """First child table that looks like document lines (lines / items)."""
    for rel in o._meta.related_objects:
        if not rel.one_to_many:
            continue
        name = rel.get_accessor_name()
        if not (name in ("lines", "items") or name.endswith("_lines")):
            continue
        C = rel.related_model
        cols = [f for f in C._meta.concrete_fields if f.name not in HIDDEN and f.name != rel.field.name and not isinstance(f, (models.JSONField, models.FileField))][:7]
        rows = []
        for c in getattr(o, name).all()[:60]:
            rows.append([_display(c, f) or "" for f in cols])
        if rows:
            return {"title": str(C._meta.verbose_name_plural).title(), "columns": [str(f.verbose_name).capitalize() for f in cols], "rows": rows}
    return None


@api_view(["GET"])
def record(request, resource, pk):
    from core.models import AuditEvent
    from workflow import engine
    from core.api.views import approval_item
    authz = Authz(request.user)
    M, names, qs = _scoped(request, resource, authz)
    o = qs.filter(pk=pk).first()
    if not o:
        raise Http404
    head = _row(resource, o, names)
    fields = []
    for f in M._meta.concrete_fields:
        if f.name in HIDDEN or f.name in ("status", "document_no"):
            continue
        v = _display(o, f)
        if v is not None:
            fields.append({"label": str(f.verbose_name).capitalize(), "value": v, "group": "system" if f.name in SYSTEM else "main", "kind": "money" if f.name in AMOUNT_FIELDS else
                           "date" if isinstance(f, (models.DateField, models.DateTimeField)) else "text"})
    fields.sort(key=lambda x: x["group"] == "system")
    task = next((approval_item(t, d) for t, d in engine.inbox(request.user) if str(d.pk) == str(o.pk) and t.instance.resource == resource), None)
    events = AuditEvent.objects.filter(object_type=M._meta.label_lower, object_id=str(o.pk)).select_related("actor").order_by("-at")[:25]
    path = RECORD_PATHS.get(resource, "")
    return Response({**head, "resource": resource, "register": str(M._meta.verbose_name).title(), "fields": fields, "lines": _lines(o),
                     "approval": task, "webLink": path.format(o.pk) if "{}" in path else path,
                     "timeline": [{"at": e.at, "action": e.action.split(".")[-1].replace("_", " "), "by": (e.actor.get_full_name() or e.actor.username) if e.actor else "System",
                                   "note": e.reason} for e in events]})
