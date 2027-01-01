"""Purchase document chain: from any document (request, indent, RFQ, comparison, PO, arrival, GRN, bill) find every linked
document across MR → indent → RFQ → award → PO → arrival → GRN → bill / issue, and the next step with a button.
Each node is shown only if the user may view it; next steps only if the user may do them."""
from decimal import Decimal

from django.db.models import Q

from .models import (Award, GateEntry, GoodsReceipt, Indent, IndentLine, MaterialBill, MaterialIssue, MaterialRequest,
                     PurchaseOrder, QualityInspection, Rfq)

STAGES = [  # key, label, model, link
    ("material_request", "Request", MaterialRequest, "/procurement/material-requests/{id}"),
    ("indent", "Indent", Indent, "/procurement/indents/{id}"),
    ("rfq", "RFQ", Rfq, "/procurement/rfqs/{id}"),
    ("award", "Comparison", Award, "/procurement/comparison/{id}"),
    ("purchase_order", "Purchase order", PurchaseOrder, "/procurement/purchase-orders/{id}"),
    ("gate_entry", "Arrival", GateEntry, "/procurement/grn/gate/{id}"),
    ("goods_receipt", "GRN", GoodsReceipt, "/procurement/grn/{id}"),
    ("raw_material_qc", "Quality check", QualityInspection, "/procurement/quality-check/{id}"),
    ("material_bill", "Bill", MaterialBill, "/procurement/billing/{id}"),
    ("material_issue", "Issued", MaterialIssue, "/procurement/issues/{id}"),
]
MODEL = {k: m for k, _, m, _ in STAGES}


def _indent_lines(kind, obj):
    if kind == "material_request":
        return IndentLine.objects.filter(allocations__mr_line__request=obj)
    if kind == "indent":
        return obj.lines.all()
    if kind == "rfq":
        return IndentLine.objects.filter(rfq_lines__rfq=obj)
    if kind == "award":
        return IndentLine.objects.filter(rfq_lines__award_lines__award=obj)
    if kind == "purchase_order":
        return IndentLine.objects.filter(rfq_lines__award_lines__po_lines__po=obj)
    if kind == "gate_entry":
        return IndentLine.objects.filter(rfq_lines__award_lines__po_lines__po=obj.po)
    if kind == "goods_receipt":
        return IndentLine.objects.filter(rfq_lines__award_lines__po_lines__po=obj.gate.po)
    if kind == "material_bill":
        return IndentLine.objects.filter(rfq_lines__award_lines__po_lines__po__gate_entries__receipt__lines__bill_lines__bill=obj)
    if kind == "raw_material_qc":
        return IndentLine.objects.filter(rfq_lines__award_lines__po_lines__po__gate_entries__receipt__lines__lot__inspections=obj)
    if kind == "material_issue":
        return IndentLine.objects.filter(allocations__mr_line=obj.request_line)
    return IndentLine.objects.none()


def linked(kind, obj):
    """{stage: queryset} of every document connected to obj."""
    il = list(_indent_lines(kind, obj).values_list("pk", flat=True).distinct())
    mrs = MaterialRequest.objects.filter(lines__indent_allocations__line__in=il).distinct()
    if kind == "material_request":
        mrs = MaterialRequest.objects.filter(Q(pk=obj.pk) | Q(pk__in=mrs.values("pk")))
    pos = PurchaseOrder.objects.filter(lines__award_line__rfq_line__indent_line__in=il).distinct()
    gates = GateEntry.objects.filter(po__in=pos)
    grns = GoodsReceipt.objects.filter(gate__in=gates)
    out = {
        "material_request": mrs,
        "indent": Indent.objects.filter(lines__in=il).distinct(),
        "rfq": Rfq.objects.filter(lines__indent_line__in=il).distinct(),
        "award": Award.objects.filter(lines__rfq_line__indent_line__in=il).exclude(status="cancelled").distinct(),
        "purchase_order": pos,
        "gate_entry": gates,
        "goods_receipt": grns,
        "raw_material_qc": QualityInspection.objects.filter(lot__receipt_line__receipt__in=grns),
        "material_bill": MaterialBill.objects.filter(lines__receipt_line__receipt__in=grns).distinct(),
        "material_issue": MaterialIssue.objects.filter(request_line__request__in=mrs),
    }
    out = {k: MODEL[k].objects.filter(pk__in=qs.values("pk")) for k, qs in out.items()}  # plain querysets, no DISTINCT mix
    out[kind] = MODEL[kind].objects.filter(Q(pk__in=out[kind].values("pk")) | Q(pk=obj.pk))  # the document itself always belongs
    return out


def _can(authz, resource, action, obj):
    try:
        return authz.can(resource, action, obj).allowed
    except Exception:
        return False


def _can_create(authz, resource, obj):
    try:
        return authz.check(resource, "create_draft", entity_id=obj.entity_id, project_id=obj.project_id).allowed
    except Exception:
        return False


def next_steps(authz, docs):
    """The buttons that move this chain on, for what the user may do."""
    out = []
    for i in docs["indent"]:
        if i.status == "approved" and any(l.to_source > 0 for l in i.lines.all()) and _can_create(authz, "rfq", i):
            out.append({"label": f"Make RFQ · {i.document_no}", "link": f"/procurement/rfqs/new?indent={i.pk}"})
    from django.utils import timezone
    from .rfqs import all_responded
    for r in docs["rfq"].filter(status="published"):
        if (timezone.now() >= r.bid_deadline or all_responded(r)) and _can(authz, "rfq", "open", r):
            out.append({"label": f"Open bids · {r.document_no}", "link": f"/procurement/rfqs/{r.pk}"})
    for r in docs["rfq"]:
        if r.status == "opened" and not docs["award"].filter(rfq=r).exclude(status="rejected").exists() \
                and _can_create(authz, "award", r):
            out.append({"label": f"Compare & award · {r.document_no}", "link": f"/procurement/rfqs/{r.pk}/award"})
    for a in docs["award"].filter(status="approved"):
        if not _can_create(authz, "purchase_order", a):
            continue
        for v in {al.vendor_id: al.vendor for al in a.lines.select_related("vendor")}.values():
            open_qty = sum((al.open_qty for al in a.lines.filter(vendor=v)), Decimal("0"))
            if open_qty > 0 and not PurchaseOrder.objects.filter(award=a, vendor=v).exclude(status__in=["cancelled", "rejected"]).exists():
                out.append({"label": f"Raise PO · {v.legal_name}", "link": f"/procurement/purchase-orders/new?award={a.pk}&vendor={v.pk}"})
    for p in docs["purchase_order"].filter(status="released"):
        from .receipts import awaiting
        if any(awaiting(l) > 0 for l in p.lines.all()) and _can_create(authz, "goods_receipt", p):
            out.append({"label": f"Create GRN · {p.document_no}", "link": f"/procurement/grn/new?po={p.pk}"})
    for g in docs["gate_entry"].filter(status="draft", receipt__isnull=True):
        if _can_create(authz, "goods_receipt", g):
            out.append({"label": f"Count & make GRN · {g.document_no}", "link": f"/procurement/grn/new?gate={g.pk}"})
    for r in docs["goods_receipt"].filter(status="posted"):
        po = r.gate.po if r.gate_id else None
        if po:
            continue  # client flow: PO delivered → close → send for vendor payment (no separate vendor bill step)
        if not docs["material_bill"].filter(lines__receipt_line__receipt=r).exists() and _can_create(authz, "material_bill", r):
            out.append({"label": f"Book vendor bill · {r.document_no}", "link": f"/procurement/billing/new?grn={r.pk}"})
    for p in docs["purchase_order"].filter(status="released"):
        from .models import GoodsReceipt
        if p.lines.exists() and sum((l.outstanding for l in p.lines.all()), Decimal("0")) <= 0 \
                and not GoodsReceipt.objects.filter(gate__po=p, status__in=["draft", "in_review", "returned"]).exists() and _can(authz, "purchase_order", "close", p):
            out.append({"label": f"Close PO · {p.document_no}", "link": f"/procurement/purchase-orders/{p.pk}"})
    for p in docs["purchase_order"].filter(status="closed", payment_requested_at__isnull=True):
        if _can(authz, "purchase_order", "submit", p) or _can(authz, "purchase_order", "approve", p):
            out.append({"label": f"Send for vendor payment · {p.document_no}", "link": f"/procurement/purchase-orders/{p.pk}"})
    for qa in docs["raw_material_qc"].filter(status__in=["draft", "returned"]):
        if _can(authz, "raw_material_qc", "edit_draft", qa) or _can(authz, "raw_material_qc", "submit", qa):
            out.append({"label": f"Do quality check · {qa.document_no or 'lot'}", "link": f"/procurement/quality-check/{qa.pk}"})
    if docs["goods_receipt"].filter(status="posted").exists():
        for m in docs["material_request"].filter(status="approved"):
            if any(l.to_procure > 0 or l.approved_qty > l.issued_qty for l in m.lines.all()) and _can_create(authz, "material_issue", m):
                out.append({"label": f"Issue to site · {m.document_no}", "link": f"/procurement/issues/new?mr={m.pk}"})
    return out[:8]


def chain(authz, kind, obj):
    docs = linked(kind, obj)
    stages = []
    for key, label, model, link in STAGES:
        rows = []
        for d in docs[key].order_by("created_at")[:30]:
            if d.pk != obj.pk and not _can(authz, model.RESOURCE, "view", d):
                continue
            rows.append({"id": str(d.pk), "no": getattr(d, "document_no", "") or "Draft", "status": d.status,
                         "link": link.format(id=d.pk), "current": d.pk == obj.pk})
        stages.append({"key": key, "label": label, "docs": rows})
    return {"stages": stages, "next": next_steps(authz, docs)}
