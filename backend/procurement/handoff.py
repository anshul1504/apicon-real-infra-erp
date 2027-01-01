"""Hand-off notices along the purchase chain so the next person knows it is their turn (best effort, never blocks):
comparison approved → buyer raises PO; PO released → stores expect material, requester knows; GRN posted → requester knows."""
from decimal import Decimal
from django.db.models import Min

from .models import MaterialRequest, PurchaseOrderSchedule

BUYER_ROLES = ["PROCUREMENT_BUYER", "PROCUREMENT_APPROVER"]
STORE_ROLES = ["STORE_KEEPER", "GATE_OPERATOR", "STORE_CHECKER"]


def _users(roles, resource, obj, exclude=()):
    from iam.authz import Authz
    from iam.models import RoleAssignment, User
    ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=roles, org_id=obj.org_id)
              .values_list("user_id", flat=True)) - set(exclude)
    for u in User.objects.filter(pk__in=ids, is_active=True, party_id__isnull=True):
        try:
            if Authz(u).can(resource, "view", obj).allowed:
                yield u
        except Exception:
            continue


def _requesters(il_q):
    return {m.created_by for m in MaterialRequest.objects.filter(il_q).distinct().select_related("created_by")
            if m.created_by and m.created_by.is_active}


def _send(users, key, title, body, link, category="task"):
    from notify.services import _add
    for u in users:
        _add(u, f"{key}:{u.pk}", category, title[:200], body[:500], link)


def award_approved(a, actor):
    try:
        vendors = ", ".join(sorted({l.vendor.legal_name for l in a.lines.select_related("vendor")}))
        users = set(_users(BUYER_ROLES, "award", a, exclude=[actor.pk]))
        if a.rfq.created_by_id and a.rfq.created_by_id != actor.pk:
            users.add(a.rfq.created_by)
        _send(users, f"awardok:{a.pk}", f"{a.document_no} approved — raise PO", f"{a.rfq.document_no} · {vendors}",
              f"/procurement/comparison/{a.pk}")
        req = _requesters(dict(lines__indent_allocations__line__rfq_lines__award_lines__award=a))
        _send(req - {actor}, f"awardreq:{a.pk}", "Vendor finalised for your material request", f"{vendors} · PO next",
              f"/procurement/comparison/{a.pk}", "alert")
    except Exception:
        pass


def po_released(p, actor):
    try:
        due = PurchaseOrderSchedule.objects.filter(line__po=p).aggregate(d=Min("due_date"))["d"]
        when = f" · first delivery {due:%d %b}" if due else ""
        items = ", ".join(l.item.name for l in p.lines.select_related("item")[:3])
        _send(set(_users(STORE_ROLES, "purchase_order", p, exclude=[actor.pk])), f"poexp:{p.pk}:{p.revision}",
              f"Material expected · {p.document_no}", f"{p.vendor.legal_name} · {items}{when}", f"/procurement/purchase-orders/{p.pk}")
        req = _requesters(dict(lines__indent_allocations__line__rfq_lines__award_lines__po_lines__po=p))
        _send(req - {actor}, f"poreq:{p.pk}:{p.revision}", f"PO {p.document_no} placed for your request",
              f"{p.vendor.legal_name} · {items}{when}", f"/procurement/purchase-orders/{p.pk}", "alert")
    except Exception:
        pass


def grn_posted(r, actor):
    try:
        po = r.gate.po
        items = ", ".join(f"{l.item.name} {l.qty.normalize():f}" for l in r.lines.select_related("item")[:3])
        req = _requesters(dict(lines__indent_allocations__line__rfq_lines__award_lines__po_lines__po=po))
        _send(req - {actor}, f"grnreq:{r.pk}", f"Material received · {r.document_no}",
              f"{po.vendor.legal_name} · {items} · quality check, then issue from store", f"/procurement/grn/{r.pk}", "alert")
        if po.created_by_id and sum((l.outstanding for l in po.lines.all()), Decimal("0")) <= 0:
            _send({po.created_by}, f"grnfull:{po.pk}", f"Delivered in full · {po.document_no}", "Close the PO and send it for vendor payment",
                  f"/procurement/purchase-orders/{po.pk}", "alert")
    except Exception:
        pass
