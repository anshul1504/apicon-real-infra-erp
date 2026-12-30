"""Vendor PO link: on release the vendor gets an email with a short link to view, print and accept the PO (no login)."""
import logging
import secrets

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.services import audit

from .models import PurchaseOrder
from .quote_links import recipients

log = logging.getLogger(__name__)


def code_for(po):
    if not po.share_code:
        while True:
            c = secrets.token_urlsafe(8)[:10]
            if not PurchaseOrder.objects.filter(share_code=c).exists():
                break
        PurchaseOrder.objects.filter(pk=po.pk).update(share_code=c)
        po.share_code = c
    return po.share_code


def url_for(po):
    return f"{settings.WEB_APP_URL.rstrip('/')}/po/{code_for(po)}"


def resolve(code):
    if not code or len(code) > 16:
        return None
    return PurchaseOrder.objects.select_related("vendor", "entity", "project").filter(share_code=code).exclude(status__in=("rejected",)).first()


def send(po, actor=None):
    """Email the PO link to the vendor's contacts and record the dispatch. Returns {sent, sentTo, reason}."""
    from notify.services import mailable_address, send_branded
    from . import purchase_orders as svc
    all_to = recipients(po.vendor)
    to = [(e, n) for e, n in all_to if mailable_address(e)]
    if not all_to:
        return {"sent": False, "sentTo": [], "reason": "No contact email on the vendor"}
    if not to:
        return {"sent": False, "sentTo": [], "reason": "Contact email is a test/demo address — not mailed"}
    url = url_for(po)
    lines = [(l.item.name, f"{l.qty.normalize():f} {l.uom.code} @ ₹{l.rate:,.2f}", "", "system") for l in po.lines.select_related("item", "uom")]
    stats = [{"label": "PO", "value": po.document_no}, {"label": "Revision", "value": str(po.revision)}, {"label": "Total", "value": f"₹{po.total:,.2f}"}]
    try:
        for e, n in to:
            send_branded(e, n or po.vendor.legal_name, f"[BridgeLink] Purchase order {po.document_no} (rev {po.revision}) from Apicon Real Infra",
                         f"Please find purchase order {po.document_no} for {po.vendor.legal_name}. Open the link to view or download the PO PDF, and click Accept to confirm (you can add a remark).",
                         lines, "This link is personal to your company. Do not forward it.", eyebrow="Purchase order",
                         heading=po.document_no, stats=stats, cta=("View PO PDF & accept", url))
    except Exception as exc:
        log.warning("PO mail failed for %s: %s", po.pk, exc)
        return {"sent": False, "sentTo": [], "reason": "Mail server error — try again later"}
    if po.status in ("released", "amending"):
        svc.dispatch(actor or po.released_by or po.created_by, po, "email", ", ".join(e for e, _ in to), "PO link emailed")
    else:
        audit("purchase_order.link_emailed", po, actor=actor, data={"to": [e for e, _ in to], "status": po.status})
    return {"sent": True, "sentTo": [e for e, _ in to], "reason": ""}


def queue(po_id, actor_id=None):
    from .tasks import send_po_link

    def go():
        try:
            send_po_link.delay(str(po_id), str(actor_id) if actor_id else None)
        except Exception as exc:
            log.warning("PO link queue failed, sending inline: %s", exc)
            send_po_link(str(po_id), str(actor_id) if actor_id else None)
    transaction.on_commit(go)


def accept(po, name, remark=""):
    p = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if p.status not in ("released", "amending") or p.acknowledged_at:
        return p
    remark = " ".join((remark or "").split())[:1000]
    p.acknowledged_at, p.vendor_remark, p.acknowledged_name = timezone.now(), remark, (name or "").strip()[:120]
    p.save(update_fields=["acknowledged_at", "vendor_remark", "acknowledged_name"])
    audit("purchase_order.acknowledged", p, actor=None, data={"revision": p.revision, "via": "link", "name": (name or "")[:120], "remark": remark})
    try:
        from .handoff import BUYER_ROLES, _send, _users
        users = set(_users(BUYER_ROLES + ["MANAGEMENT_VIEWER", "SUPER_ADMIN"], "purchase_order", p))  # purchase, management, super admin
        if p.created_by_id:
            users.add(p.created_by)
        _send(users, f"poack:{p.pk}:{p.revision}", f"{p.vendor.legal_name} accepted {p.document_no}", f"Rev {p.revision}" + (f" · {name}" if name else "") + (f" — “{remark[:200]}”" if remark else ""),
              f"/procurement/purchase-orders/{p.pk}", "alert")
        # Requester of the material request and the store: purchased, expected on the PO delivery date.
        from django.db.models import Min
        from .handoff import STORE_ROLES, _requesters
        from .models import PurchaseOrderSchedule
        due = PurchaseOrderSchedule.objects.filter(line__po=p).aggregate(d=Min("due_date"))["d"]
        items = ", ".join(l.item.name for l in p.lines.select_related("item")[:3])
        when = f"expected by {due:%d %b %Y}" if due else "delivery date as per PO"
        req = _requesters(dict(lines__indent_allocations__line__rfq_lines__award_lines__po_lines__po=p))
        _send(req - users, f"poackreq:{p.pk}:{p.revision}", f"Your material is purchased · {p.document_no}",
              f"{items} · {p.vendor.legal_name} accepted the order · {when}", f"/procurement/purchase-orders/{p.pk}", "alert")
        store = set(_users(STORE_ROLES, "purchase_order", p)) - users
        _send(store, f"poackstore:{p.pk}:{p.revision}", f"Material coming · {p.document_no}",
              f"{p.vendor.legal_name} accepted · {items} · {when}", "/procurement/grn", "alert")
    except Exception:
        pass
    return p
