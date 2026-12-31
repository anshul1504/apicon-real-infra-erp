"""PR-05 Purchase Order API (buyer / signatory) and vendor-portal PO view."""
import re
from decimal import Decimal

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action, api_view, authentication_classes, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.throttling import AnonRateThrottle
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import AuditEvent, LegalEntity, Project, Site
from core.services import Forbidden
from masters.models import Item
from vendors.models import Vendor
from workflow import engine

from . import purchase_orders as svc
from .models import Award, AwardLine, PurchaseOrder
from .rfq_api import _q
from .rfqs import vendor_of


class SchedIn(serializers.Serializer):
    date = serializers.DateField(source="due_date")
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)


class LineIn(serializers.Serializer):
    awardLineId = serializers.PrimaryKeyRelatedField(queryset=AwardLine.objects.select_related("rfq_line__uom"),
                                                     source="award_line", required=False)
    lineId = serializers.UUIDField(source="line_id", required=False)
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)
    schedule = SchedIn(many=True)


class TermsIn(serializers.Serializer):
    issuingEntityId = serializers.PrimaryKeyRelatedField(queryset=LegalEntity.objects.filter(is_active=True), source="issuing_entity", required=False, allow_null=True)
    siteId = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), source="site", required=False, allow_null=True)
    shipTo = serializers.CharField(source="ship_to", max_length=1000)
    placeOfSupply = serializers.CharField(source="place_of_supply", max_length=80)
    deliveryTerms = serializers.CharField(source="delivery_terms", max_length=300, required=False, allow_blank=True)
    paymentTerms = serializers.CharField(source="payment_terms", max_length=300, required=False, allow_blank=True)
    retentionPct = serializers.DecimalField(source="retention_pct", max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("20"), required=False)
    ldClause = serializers.CharField(source="ld_clause", max_length=300, required=False, allow_blank=True)
    inspection = serializers.ChoiceField(choices=PurchaseOrder.Inspection.choices, required=False)
    testCertificate = serializers.BooleanField(source="test_certificate", required=False)
    qcRequired = serializers.BooleanField(source="qc_required", required=False)
    labTestRequired = serializers.BooleanField(source="lab_test_required", required=False)
    warranty = serializers.CharField(max_length=300, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class PoIn(TermsIn):
    awardId = serializers.PrimaryKeyRelatedField(queryset=Award.objects.all(), source="award")
    vendorId = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), source="vendor")
    lines = LineIn(many=True)


class DirectLineIn(serializers.Serializer):
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.filter(is_active=True), source="item")
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal("0.001"))
    rate = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    taxPct = serializers.DecimalField(source="tax_pct", max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("40"), required=False)
    spec = serializers.CharField(max_length=500, required=False, allow_blank=True)


class DirectPoIn(TermsIn):
    vendorId = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), source="vendor")
    reason = serializers.CharField(max_length=400)
    deliveryDate = serializers.DateField(source="delivery_date", required=False, allow_null=True)
    shipTo = serializers.CharField(source="ship_to", max_length=1000, required=False, allow_blank=True)
    placeOfSupply = serializers.CharField(source="place_of_supply", max_length=80, required=False, allow_blank=True)
    lines = DirectLineIn(many=True)


class PoPatch(TermsIn):
    expectedVersion = serializers.IntegerField()
    shipTo = serializers.CharField(source="ship_to", max_length=1000, required=False)
    placeOfSupply = serializers.CharField(source="place_of_supply", max_length=80, required=False)
    amendmentReason = serializers.CharField(source="amendment_reason", max_length=500, required=False, allow_blank=True)
    lines = LineIn(many=True, required=False)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["submit", "approve", "return", "reject", "amend", "discard_amendment", "cancel", "reactivate"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


class DispatchIn(serializers.Serializer):
    via = serializers.ChoiceField(choices=["email", "whatsapp", "hand", "courier", "portal"])
    to = serializers.CharField(max_length=200, required=False, allow_blank=True)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


def _who(u):
    return (u.get_full_name() or u.username) if u else None


def received_value(p):
    """Landed value of what was actually received (line amount + tax + freight, pro-rata to received qty)."""
    out = Decimal("0")
    for l in p.lines.all():
        if l.qty and l.received_qty:
            out += (l.amount + l.tax + l.freight) * min(l.received_qty / l.qty, Decimal("1"))
    return out.quantize(Decimal("0.01"))


LIVE_PAY = ("cancelled", "rejected", "void", "voided")


def advances(p):
    """Advance requests on the PO with the state of the payment made against each."""
    out = []
    for a in p.advances.all():
        if a.cancelled:
            continue
        pay = a.payment if a.payment_id and a.payment.status not in LIVE_PAY else None
        out.append({"id": str(a.pk), "amount": _q(a.amount), "note": a.note, "requestedAt": a.requested_at.isoformat(), "requestedBy": _who(a.requested_by),
                    "requestedById": str(a.requested_by_id), "status": a.status, "decidedBy": _who(a.decided_by) if a.decided_by_id else None,
                    "decidedAt": a.decided_at.isoformat() if a.decided_at else None, "decisionNote": a.decision_note,
                    "state": a.status if a.status != "approved" else "pending" if not pay else "paid" if pay.posted_at else "in_progress",
                    "payment": {"id": str(pay.pk), "documentNo": pay.document_no, "status": pay.status} if pay else None})
    return out


def advance_paid(p):
    return sum((Decimal(a["amount"]) for a in advances(p) if a["status"] == "approved" and a["state"] == "paid"), Decimal("0"))


def payment_calc(p):
    recv = received_value(p)
    adv = p.payment_advance_amount if p.payment_advance_amount is not None else advance_paid(p)
    return {"poTotal": _q(p.total), "receivedValue": _q(recv), "advance": _q(adv), "balance": _q(max(recv - adv, Decimal("0")))}


def final_payment(p):
    """Payments made for the PO's final bill (advances excluded). 'Make payment' stays only while something is still unpaid (partial payment)."""
    if p.status != "closed" or not p.payment_requested_at:
        return None
    adv = {a.payment_id for a in p.advances.all() if a.payment_id}
    pays = sorted([x for x in p.vendor_payments.all() if x.status not in LIVE_PAY and x.pk not in adv], key=lambda x: x.created_at)
    if not pays:
        return None
    last = pays[-1]
    done = sum((x.amount for x in pays), Decimal("0"))
    remaining = max(Decimal(payment_calc(p)["balance"]) - done, Decimal("0"))
    return {"id": str(last.pk), "documentNo": last.document_no, "status": last.status, "count": len(pays), "paidAmount": _q(done), "remaining": _q(remaining),
            "paid": remaining <= 0 and all(x.status == "paid" or x.posted_at for x in pays), "inProgress": any(x.status != "paid" and not x.posted_at for x in pays)}


def po_row(p, view=None, detail=True):
    e, v = p.issuing_entity or p.entity, p.vendor
    row = {"id": str(p.pk), "documentNo": p.document_no, "status": p.status, "version": p.version, "revision": p.revision, "entityId": str(p.entity_id), "issuingEntity": {"id": str(e.pk), "name": e.name, "code": e.code},
           "inAmendment": p.in_amendment or p.status == "amending", "vendor": {"id": str(v.pk), "name": v.legal_name},
           "project": {"id": str(p.project_id), "code": p.project.code, "name": p.project.name},
           "award": {"id": str(p.award_id), "documentNo": p.award.document_no, "rfqId": str(p.award.rfq_id)},
           "total": _q(p.total), "createdAt": p.created_at.isoformat(), "createdBy": _who(p.created_by),
           "releasedAt": p.released_at.isoformat() if p.released_at else None, "acknowledgedAt": p.acknowledged_at.isoformat() if p.acknowledged_at else None, "vendorRemark": p.vendor_remark, "acknowledgedName": p.acknowledged_name,
           "paymentRequestedAt": p.payment_requested_at.isoformat() if p.payment_requested_at else None, "paymentRequestedBy": _who(p.payment_requested_by) if p.payment_requested_by_id else None, "paymentNote": p.payment_note, "payment": payment_calc(p) if p.status == "closed" else None, "finalPayment": final_payment(p), "paymentAdvancePaid": p.payment_advance_paid, "paymentAdvanceAmount": _q(p.payment_advance_amount) if p.payment_advance_amount is not None else None, "paymentAdvanceRef": p.payment_advance_ref, "paymentBank": p.payment_bank, "advances": advances(p) if detail else None,
           "items": [f"{ln.item.name} × {ln.qty.normalize():f} {ln.uom.code}" for ln in p.lines.all()],
           "nextDelivery": min((s.due_date.isoformat() for ln in p.lines.all() for s in ln.schedule.all()), default=None)}
    if not detail:
        return row
    from .dispatch import row as dispatch_row
    row["vendorDispatches"] = [dispatch_row(d) for d in p.vendor_dispatches.all()[:20]]
    row.update({
        "site": {"id": str(p.site_id), "name": p.site.name} if p.site_id else None, "shipTo": p.ship_to, "placeOfSupply": p.place_of_supply,
        "intraState": p.intra_state, "deliveryTerms": p.delivery_terms, "paymentTerms": p.payment_terms,
        "retentionPct": _q(p.retention_pct), "ldClause": p.ld_clause, "inspection": p.inspection,
        "inspectionLabel": p.get_inspection_display(), "testCertificate": p.test_certificate, "qcRequired": p.qc_required, "labTestRequired": p.lab_test_required, "warranty": p.warranty, "notes": p.notes,
        "amendmentReason": p.amendment_reason, "subtotal": _q(p.subtotal), "cgst": _q(p.cgst), "sgst": _q(p.sgst),
        "igst": _q(p.igst), "freight": _q(p.freight),
        "billTo": {"name": e.name, "gstin": e.gstin, "pan": e.pan, "address": e.address, "city": e.city, "state": e.state,
                   "pincode": e.pincode, "email": e.email, "phone": e.phone},
        "vendorInfo": {"name": v.legal_name, "gstin": v.gstin, "pan": v.pan, "address": v.address, "city": v.city,
                       "state": v.state, "code": v.document_no},
        "lines": [{"id": str(ln.pk), "lineNo": ln.line_no, "awardLineId": str(ln.award_line_id), "item": {"code": ln.item.code, "name": ln.item.name, "hsn": getattr(ln.item, "hsn_code", "")},
                   "uom": ln.uom.code, "spec": ln.spec, "qty": _q(ln.qty), "releasedQty": _q(ln.released_qty), "receivedQty": _q(ln.received_qty),
                   "outstanding": _q(ln.outstanding), "rate": _q(ln.rate), "taxPct": _q(ln.tax_pct), "amount": _q(ln.amount),
                   "tax": _q(ln.tax), "freight": _q(ln.freight), "awardOpen": _q(ln.award_line.open_qty),
                   "schedule": [{"date": s.due_date.isoformat(), "qty": _q(s.qty)} for s in ln.schedule.all()]} for ln in p.lines.all()],
        "revisions": [{"revision": r.revision, "total": _q(r.total), "reason": r.reason, "releasedAt": r.released_at.isoformat(),
                       "releasedBy": _who(r.released_by), "snapshot": r.snapshot} for r in p.revisions.all()],
        "dispatches": [{"via": d.via, "to": d.to, "note": d.note, "at": d.at.isoformat(), "by": _who(d.by), "revision": d.revision}
                       for d in p.dispatches.all()],
        "acknowledgedBy": _who(p.acknowledged_by),
        "signedBy": ({"name": _who(p.revisions.first().released_by), "image": p.revisions.first().signature}
                     if p.status in ("released", "amending", "closed") and p.revisions.exists() else None),
        "committed": _q(svc.committed(p.project)),
    })
    row['receipts'] = [{'id':str(r.pk), 'documentNo':r.document_no, 'status':r.status, 'challanNo':r.gate.challan_no}
                       for r in __import__('procurement.models',fromlist=['GoodsReceipt']).GoodsReceipt.objects.filter(gate__po=p)]
    if view is not None:
        row["permittedActions"] = svc.permitted_transitions(view.request.user, p, view.authz)
        # PR-15: signed copies / PO documents may be attached while the PO is live (tagged with its revision).
        row["permissions"] = {"attach": p.status in ("draft", "returned", "released", "amending")
                              and view.authz.can(p.RESOURCE, "edit_draft", p).allowed,
                              "pay": view.authz.check("vendor_payment", "create_draft", entity_id=p.entity_id).allowed,
                              "decideAdvance": view.authz.can(p.RESOURCE, "approve", p).allowed,
                              "requestAdvance": p.status not in ("rejected", "cancelled", "closed") and (view.authz.can(p.RESOURCE, "submit", p).allowed or view.authz.can(p.RESOURCE, "approve", p).allowed),
                              "sendForPayment": p.status == "closed" and (view.authz.can(p.RESOURCE, "submit", p).allowed or view.authz.can(p.RESOURCE, "approve", p).allowed)}
    return row


PREFETCH = ("lines__item", "lines__uom", "lines__schedule", "lines__award_line", "revisions__released_by", "dispatches__by")


def base_qs():
    return PurchaseOrder.objects.select_related("vendor", "project", "entity", "issuing_entity", "site", "award", "created_by",
                                                "acknowledged_by").prefetch_related(*PREFETCH)


class PurchaseOrderViewSet(ScopedViewSetMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    resource = "purchase_order"

    def get_queryset(self):
        qs = self.scope_filter(base_qs())
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    def list(self, request):
        rows = list(self.get_queryset()[:200])
        can_pay = bool(rows) and self.authz.check("vendor_payment", "create_draft", entity_id=rows[0].entity_id).allowed
        return Response({"items": [po_row(p, detail=False) for p in rows], "canPay": can_pay})

    def _get(self, pk):
        return self.get_object_or_404(base_qs(), pk)

    def _out(self, pk):
        return Response(po_row(self._get(pk), self))

    def retrieve(self, request, pk=None):
        return self._out(pk)

    @extend_schema(request=PoPatch)
    def partial_update(self, request, pk=None):
        p = self._get(pk)
        if not self.authz.can(p.RESOURCE, "edit_draft", p).allowed:
            raise Forbidden("Not allowed to edit purchase orders")
        s = PoPatch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if d.get("site") and d["site"].project_id != p.project_id:
            raise Forbidden("Site does not belong to project", code="WRONG_SITE")
        if "issuing_entity" in d:
            _check_entity(d, p.project)
        svc.update(request.user, p, d.pop("expectedVersion"), **d)
        return self._out(pk)

    @extend_schema(request=TransitionIn)
    @action(detail=True, methods=["post"])
    def transitions(self, request, pk=None):
        p = self._get(pk)
        s = TransitionIn(data=request.data)
        s.is_valid(raise_exception=True)
        act = s.validated_data["action"]
        if act not in ("approve", "return", "reject") and not self.authz.can(p.RESOURCE, "submit", p).allowed:
            raise Forbidden("Not allowed")
        svc.transition(request.user, p, act, s.validated_data["expectedVersion"], s.validated_data.get("note", ""), authz=self.authz)
        return self._out(pk)

    @extend_schema(request=DispatchIn)
    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_record(self, request, pk=None):
        p = self._get(pk)
        if not self.authz.can(p.RESOURCE, "submit", p).allowed:
            raise Forbidden("Not allowed")
        s = DispatchIn(data=request.data)
        s.is_valid(raise_exception=True)
        svc.dispatch(request.user, p, **s.validated_data)
        return self._out(pk)

    @extend_schema(request=None, responses=serializers.DictField())
    @action(detail=True, methods=["post"], url_path="vendor-link")
    def vendor_link(self, request, pk=None):
        """Short vendor link to view / accept this PO; with {"send": true} it is emailed to the vendor now."""
        from . import po_links
        p = self._get(pk)
        # client 2026-12-29: share right after the PO is made (draft too); the vendor page shows it is awaiting signature
        if not self.authz.can(p.RESOURCE, "view", p).allowed or p.status in ("cancelled", "rejected"):
            raise Forbidden("This PO cannot be shared")
        po_links.code_for(p)
        from .quote_links import recipients
        contacts = list(p.vendor.contacts.all())
        phone = next((c.phone for c in contacts if c.phone), "")
        out = {"url": po_links.url_for(p), "vendor": p.vendor.legal_name, "emails": [e for e, _ in recipients(p.vendor)], "phone": phone,
               "documentNo": p.document_no, "total": str(p.total), "emailedAt": p.dispatches.filter(via="email").order_by("-at").values_list("at", flat=True).first()}
        if request.data.get("send"):
            if not self.authz.can(p.RESOURCE, "submit", p).allowed and not self.authz.can(p.RESOURCE, "approve", p).allowed:
                raise Forbidden("Not allowed")
            out.update(po_links.send(p, request.user))
        return Response(out)

    @action(detail=True, methods=['post'], url_path='close')
    def close(self, request, pk=None):
        from .receipts import close_po
        class CloseIn(serializers.Serializer):
            expectedVersion = serializers.IntegerField(min_value=1)
            short = serializers.BooleanField(default=False)
            note = serializers.CharField(required=False, allow_blank=True, max_length=1000)
        s = CloseIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        close_po(request.user, self._get(pk), d['expectedVersion'], d['short'], d.get('note',''), self.authz)
        return self._out(pk)

    @action(detail=True, methods=['post'], url_path='request-advance')
    def request_advance(self, request, pk=None):
        """Released PO → accounts: pay an advance now (deducted from the final payment)."""
        from django.db import transaction
        from core.services import DomainError, audit, bump
        from .handoff import _send, _users
        from .models import PoAdvance
        with transaction.atomic():
            p = PurchaseOrder.objects.select_for_update().get(pk=self._get(pk).pk)
            if not (self.authz.can(p.RESOURCE, "submit", p).allowed or self.authz.can(p.RESOURCE, "approve", p).allowed):
                raise Forbidden("Not allowed")
            if p.status in ("rejected", "cancelled", "closed"):
                raise DomainError("Advance cannot be requested on this PO", status=409)
            try:
                amt = Decimal(str(request.data.get("amount") or "0")).quantize(Decimal("0.01"))
            except Exception:
                amt = Decimal("0")
            if amt <= 0:
                raise DomainError("Enter the advance amount", field_errors={"amount": ["required"]})
            taken = sum((Decimal(a["amount"]) for a in advances(p) if a["status"] != "rejected"), Decimal("0"))
            if taken + amt > p.total:
                raise DomainError(f"Advances would exceed the PO value ₹{p.total:,.2f} (already ₹{taken:,.2f})", field_errors={"amount": ["too high"]})
            a = PoAdvance.objects.create(po=p, amount=amt, note=str(request.data.get("note", "") or "")[:500].strip(), requested_by=request.user)
            bump(p, request.user)
            audit("purchase_order.advance_requested", p, actor=request.user, data={"amount": str(amt), "note": a.note})
        try:
            from .handoff import APPROVER_ROLES
        except Exception:
            APPROVER_ROLES = ["PROCUREMENT_APPROVER"]
        try:
            users = set(_users(list(APPROVER_ROLES) + ["MANAGEMENT_VIEWER", "SUPER_ADMIN"], "purchase_order", p)) - {request.user}
            who = request.user.get_full_name() or request.user.username
            _send(users, f"poadvreq:{a.pk}", f"Approve advance · {p.document_no or 'PO draft'}",
                  f"{p.vendor.legal_name} · advance ₹{amt:,.0f} of PO ₹{p.total:,.0f} · asked by {who}" + (f" — {a.note[:200]}" if a.note else ""),
                  f"/procurement/purchase-orders/{p.pk}", "approval")
        except Exception:
            pass
        return self._out(pk)

    @action(detail=True, methods=['post'], url_path='advance-decision')
    def advance_decision(self, request, pk=None):
        """PO approver / management approves or rejects an advance request (maker-checker: not the requester)."""
        from django.db import transaction
        from django.utils import timezone
        from core.services import DomainError, audit, bump
        from .handoff import _send, _users
        from .models import PoAdvance
        dec = request.data.get("decision")
        if dec not in ("approve", "reject"):
            raise DomainError("decision must be approve or reject", field_errors={"decision": ["invalid"]})
        with transaction.atomic():
            p = PurchaseOrder.objects.select_for_update().get(pk=self._get(pk).pk)
            if not self.authz.can(p.RESOURCE, "approve", p).allowed:
                raise Forbidden("Only the PO approver / management can decide advances")
            a = PoAdvance.objects.select_for_update().filter(po=p, pk=request.data.get("advanceId"), cancelled=False).first()
            if not a:
                raise DomainError("Advance request not found", status=404)
            if a.status != "requested":
                raise DomainError("Already decided", status=409)
            if a.requested_by_id == request.user.pk:
                raise DomainError("You asked for this advance — another approver must decide (maker-checker)", status=409)
            note = str(request.data.get("note", "") or "")[:500].strip()
            if dec == "reject" and not note:
                raise DomainError("Give a reason", field_errors={"note": ["required"]})
            a.status, a.decided_by, a.decided_at, a.decision_note = ("approved" if dec == "approve" else "rejected"), request.user, timezone.now(), note
            a.save(update_fields=["status", "decided_by", "decided_at", "decision_note"])
            bump(p, request.user)
            audit(f"purchase_order.advance_{a.status}", p, actor=request.user, reason=note, data={"amount": str(a.amount)})
        try:
            who = request.user.get_full_name() or request.user.username
            if a.status == "approved":
                users = set(_users(["AP_AR_MAKER", "FINANCE_CHECKER", "ACCOUNTANT", "MANAGEMENT_VIEWER", "SUPER_ADMIN"], "purchase_order", p)) - {request.user}
                _send(users, f"poadv:{a.pk}", f"Advance payment due · {p.document_no or 'PO'}",
                      f"{p.vendor.legal_name} · advance ₹{a.amount:,.0f} approved by {who}" + (" · pay after PO release" if p.status in ("draft", "in_review", "returned") else ""),
                      "/accounts/payments-due", "alert")
            _send({a.requested_by}, f"poadvdec:{a.pk}", f"Advance {a.status} · {p.document_no or 'PO'}", f"₹{a.amount:,.0f} {a.status} by {who}" + (f" — {note}" if note else ""),
                  f"/procurement/purchase-orders/{p.pk}", "alert")
        except Exception:
            pass
        return self._out(pk)

    @action(detail=True, methods=['post'], url_path='send-for-payment')
    def send_for_payment(self, request, pk=None):
        """Closed PO → accounts: everything received, now pay the vendor (client 2026-12-29)."""
        from django.db import transaction
        from django.utils import timezone
        from core.services import DomainError, audit, check_version, bump
        from .handoff import _send, _users
        with transaction.atomic():
            p = PurchaseOrder.objects.select_for_update().get(pk=self._get(pk).pk)
            check_version(p, request.data.get("expectedVersion"))
            if not (self.authz.can(p.RESOURCE, "submit", p).allowed or self.authz.can(p.RESOURCE, "approve", p).allowed):
                raise Forbidden("Not allowed")
            if p.status != "closed":
                raise DomainError("Only a closed PO can be sent for payment", status=409)
            if p.payment_requested_at:
                raise DomainError("Already sent to accounts for payment", status=409)
            p.payment_requested_at, p.payment_requested_by = timezone.now(), request.user
            p.payment_note = str(request.data.get("note", "") or "")[:1000].strip()
            adv = request.data.get("advancePaid")
            p.payment_advance_paid = None if adv in (None, "") else bool(adv) and str(adv).lower() not in ("false", "0", "no")
            if p.payment_advance_paid:
                try:
                    amt = Decimal(str(request.data.get("advanceAmount") or "0"))
                except Exception:
                    raise DomainError("Enter the advance amount", field_errors={"advanceAmount": ["invalid"]})
                if amt <= 0:
                    raise DomainError("Enter the advance amount paid", field_errors={"advanceAmount": ["required"]})
                if amt > received_value(p):
                    raise DomainError(f"Advance is more than the received value ₹{received_value(p):,.2f}", field_errors={"advanceAmount": ["too high"]})
                p.payment_advance_amount, p.payment_advance_ref = amt, str(request.data.get("advanceRef", "") or "")[:200].strip()
            else:
                p.payment_advance_amount, p.payment_advance_ref = None, ""
            b = request.data.get("bank") or {}
            if isinstance(b, dict):
                ifsc = str(b.get("ifsc", "") or "").upper().strip()
                if ifsc and not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", ifsc):
                    raise DomainError("IFSC looks wrong (e.g. SBIN0001234)", field_errors={"ifsc": ["invalid"]})
                acct = re.sub(r"\s", "", str(b.get("accountNo", "") or ""))
                if acct and not re.match(r"^\d{6,20}$", acct):
                    raise DomainError("Account number should be 6–20 digits", field_errors={"accountNo": ["invalid"]})
                p.payment_bank = {k: v for k, v in {"accountName": str(b.get("accountName", "") or "")[:120].strip(), "accountNo": acct, "ifsc": ifsc, "bankName": str(b.get("bankName", "") or "")[:120].strip()}.items() if v}
            if not p.payment_bank:  # nothing typed: carry the vendor master bank so accounts sees where to pay
                v = p.vendor
                p.payment_bank = {k: x for k, x in {"accountName": v.bank_account_name, "accountNo": v.bank_account_no, "ifsc": v.bank_ifsc, "bankName": v.bank_name}.items() if x}
            p.save(update_fields=["payment_requested_at", "payment_requested_by", "payment_note", "payment_advance_paid", "payment_advance_amount", "payment_advance_ref", "payment_bank"]); bump(p, request.user)
            audit("purchase_order.sent_for_payment", p, actor=request.user, data={"note": p.payment_note, "advance": str(p.payment_advance_amount or ""), "bankGiven": bool(p.payment_bank)})
        try:
            users = set(_users(["AP_AR_MAKER", "FINANCE_CHECKER", "ACCOUNTANT", "MANAGEMENT_VIEWER", "SUPER_ADMIN"], "purchase_order", p)) - {request.user}
            who = request.user.get_full_name() or request.user.username
            c = payment_calc(p)
            _send(users, f"popay:{p.pk}", f"Vendor payment due · {p.document_no}",
                  f"{p.vendor.legal_name} · received ₹{Decimal(c['receivedValue']):,.0f}" + (f" − advance ₹{Decimal(c['advance']):,.0f}" if p.payment_advance_paid else "") + f" = pay ₹{Decimal(c['balance']):,.0f} · sent by {who}" + (f" — {p.payment_note[:200]}" if p.payment_note else ""),
                  f"/procurement/purchase-orders/{p.pk}", "alert")
        except Exception:
            pass
        return self._out(pk)

    @action(detail=False, methods=["get"], url_path="payments-due")
    def payments_due(self, request):
        """Accounts → Payments due: closed POs sent for vendor payment, with the linked payment's status."""
        from django.db.models import Q
        qs = self.scope_filter(base_qs()).filter(Q(payment_requested_at__isnull=False) | Q(advances__isnull=False)).distinct().select_related("vendor", "project", "payment_requested_by").prefetch_related("lines", "vendor_payments", "advances__payment", "advances__requested_by")
        if request.query_params.get("project"):
            qs = qs.filter(project_id=request.query_params["project"])
        items = []
        for p in qs.order_by("-updated_at")[:300]:
            for a in advances(p):
                if a["status"] != "approved" or p.status in ("draft", "in_review", "returned", "rejected", "cancelled"):
                    continue
                items.append({"id": f"adv:{a['id']}", "kind": "advance", "advanceId": a["id"], "poId": str(p.pk), "documentNo": p.document_no,
                              "vendor": {"id": str(p.vendor_id), "name": p.vendor.legal_name}, "project": p.project.code, "sentAt": a["requestedAt"],
                              "sentBy": a["requestedBy"], "note": a["note"], "advancePaid": None, "bank": {}, "amount": a["amount"],
                              "calc": {"poTotal": _q(p.total), "receivedValue": "0", "advance": "0", "balance": a["amount"]}, "state": a["state"], "payment": a["payment"]})
            if not p.payment_requested_at:
                continue
            fp = final_payment(p)
            last = p.vendor_payments.get(pk=fp["id"]) if fp else None
            state = "pending" if not fp else "paid" if fp["paid"] else "in_progress" if fp["inProgress"] or Decimal(fp["remaining"]) <= 0 else "partial"
            items.append({"id": str(p.pk), "kind": "final", "poId": str(p.pk), "documentNo": p.document_no, "vendor": {"id": str(p.vendor_id), "name": p.vendor.legal_name}, "project": p.project.code,
                          "sentAt": p.payment_requested_at.isoformat(), "sentBy": _who(p.payment_requested_by) if p.payment_requested_by_id else "",
                          "note": p.payment_note, "advancePaid": p.payment_advance_paid, "bank": p.payment_bank, "calc": payment_calc(p), "state": state, "remaining": fp["remaining"] if fp else payment_calc(p)["balance"],
                          "payment": {"id": str(last.pk), "documentNo": last.document_no, "status": last.status} if last else None})
        can = self.authz.check("vendor_payment", "create_draft", entity_id=qs.first().entity_id).allowed if qs.exists() else False
        items.sort(key=lambda x: x["sentAt"], reverse=True)
        return Response({"items": items, "canPay": can})

    @action(detail=True, methods=["get"], url_path="payment-pack")
    def payment_pack(self, request, pk=None):
        """What accounts needs to pay a closed PO: bills already attached at GRN / gate / PO, bank proof, vendor master bank."""
        from files.models import FileObject
        from .models import GateEntry, GoodsReceipt
        p = self._get(pk)
        grns = list(GoodsReceipt.objects.filter(gate__po=p).exclude(status="cancelled").values_list("pk", "document_no"))
        gates = list(GateEntry.objects.filter(po=p).exclude(status="cancelled").values_list("pk", "document_no"))
        where = {str(k): n for k, n in grns + gates}
        where[str(p.pk)] = p.document_no
        fs = FileObject.objects.filter(owner_id__in=[k for k, _ in grns + gates] + [p.pk], status="complete", is_removed=False, is_current=True).order_by("-created_at")
        out = lambda f: {"id": str(f.pk), "filename": f.filename, "contentType": f.content_type, "docType": f.doc_type, "on": where.get(str(f.owner_id), ""), "createdAt": f.created_at.isoformat()}
        v = p.vendor
        return Response({"advancePaid": _q(advance_paid(p)), "calc": payment_calc(p), "bills": [out(f) for f in fs if f.doc_type == "invoice"], "bankProof": [out(f) for f in fs if f.doc_type == "bank_proof"],
                         "grns": [n for _, n in grns], "entityId": str(p.entity_id),
                         "vendorBank": {k: x for k, x in {"accountName": v.bank_account_name, "accountNo": v.bank_account_no, "ifsc": v.bank_ifsc, "bankName": v.bank_name}.items() if x}})

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        p = self._get(pk)
        events = AuditEvent.objects.filter(object_type=p._meta.label_lower, object_id=str(p.pk)).order_by("at")
        return Response({"approvals": engine.history(p), "audit": [
            {"at": e.at, "action": e.action, "actor": _who(e.actor), "role": e.effective_role, "reason": e.reason} for e in events]})


class ProjectPos(ScopedViewSetMixin, viewsets.GenericViewSet):
    """GET /projects/{id}/po-sources and POST /projects/{id}/purchase-orders."""
    resource = "purchase_order"

    def _project(self, pk):
        p = Project.objects.select_related("entity").filter(pk=pk).first()
        if not p or not self.authz.check(self.resource, "create_draft", entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    @extend_schema(responses=serializers.DictField())
    def sources(self, request, project_pk=None):
        p = self._project(project_pk)
        awards = []
        for a in Award.objects.filter(project=p, status=Award.Status.APPROVED).select_related("rfq").order_by("-created_at"):
            vendors = []
            for v, lines in svc.po_sources(a).items():
                q = next((x for x in a.rfq.quotations.all() if x.vendor_id == v.pk and x.is_current), None)
                vendors.append({"id": str(v.pk), "name": v.legal_name, "state": v.state, "eligible": v.award_eligible,
                                "paymentTerms": (q.payment_terms if q else "") or a.rfq.payment_terms,
                                "deliveryTerms": (q.delivery_terms if q else "") or a.rfq.delivery_terms,
                                "lines": [{"awardLineId": str(l.pk), "item": {"code": l.rfq_line.item.code, "name": l.rfq_line.item.name},
                                           "uom": l.rfq_line.uom.code, "spec": l.rfq_line.spec, "awarded": _q(l.qty),
                                           "ordered": _q(l.ordered_qty), "open": _q(l.open_qty), "rate": _q(l.rate),
                                           "taxPct": _q(l.tax_pct), "requiredBy": l.rfq_line.indent_line.indent.required_by.isoformat()}
                                          for l in lines]})
            if vendors:
                awards.append({"id": str(a.pk), "documentNo": a.document_no, "rfq": {"documentNo": a.rfq.document_no, "title": a.rfq.title},
                               "vendors": vendors})
        sites = [{"id": str(s.pk), "name": s.name, "address": s.address} for s in p.sites.filter(is_active=True)]
        e = p.entity
        return Response({"awards": awards, "sites": sites, "entities": _entities(p), "defaults": {"placeOfSupply": e.state, "billTo": e.name, "issuingEntityId": str(e.pk)}})

    @extend_schema(request=PoIn)
    @idempotent
    def create(self, request, project_pk=None):
        p = self._project(project_pk)
        s = PoIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if d["award"].project_id != p.pk or (d.get("site") and d["site"].project_id != p.pk):
            raise Http404
        _check_entity(d, p)
        po = svc.create(request.user, **d)
        return Response(po_row(base_qs().get(pk=po.pk), _Ctx(self)), status=status.HTTP_201_CREATED)


    def _direct_ok(self, p):
        u = self.request.user
        # client 2026-12-29: purchase buyer too (PO still goes for the normal sign & release)
        return u.is_superuser or any(self.authz.check(r, a, entity_id=p.entity_id, project_id=p.pk).allowed
                                     for r, a in (("award", "approve"), ("purchase_order", "create_draft")))

    def _direct_project(self, pk):
        p = Project.objects.select_related("entity").filter(pk=pk).first()
        if not p:
            raise Http404
        return p

    @extend_schema(responses=serializers.DictField())
    def direct_check(self, request, project_pk=None):
        p = self._direct_project(project_pk)
        if not self._direct_ok(p):
            return Response({"allowed": False})
        vendors = [{"id": str(v.pk), "name": v.legal_name, "city": v.city}
                   for v in Vendor.objects.filter(org_id=p.org_id, status=Vendor.Status.ACTIVE).order_by("legal_name")]
        sites = [{"id": str(x.pk), "name": x.name} for x in p.sites.filter(is_active=True)]
        return Response({"allowed": True, "vendors": vendors, "sites": sites, "placeOfSupply": p.entity.state,
                         "entities": _entities(p), "issuingEntityId": str(p.entity_id)})

    @extend_schema(request=DirectPoIn)
    @idempotent
    def direct(self, request, project_pk=None):
        """Purchase manager orders directly from a vendor — request / indent / RFQ / comparison skipped, reason recorded."""
        p = self._direct_project(project_pk)
        if not self._direct_ok(p):
            raise Forbidden("Only the purchase manager / approver, management or super admin can make a direct PO")
        s = DirectPoIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if d.get("site") and d["site"].project_id != p.pk:
            raise Http404
        _check_entity(d, p)
        site = d.get("site")
        d["ship_to"] = d.get("ship_to") or (f"{site.name}, {site.address}" if site else p.name)
        d["place_of_supply"] = d.get("place_of_supply") or (d.get("issuing_entity") or p.entity).state
        from . import direct_po
        po = direct_po.create(request.user, project=p, **d)
        return Response(po_row(base_qs().get(pk=po.pk), _Ctx(self)), status=status.HTTP_201_CREATED)


def _entities(p):
    """Companies of the organisation a PO can be issued in (project's company first)."""
    rows = LegalEntity.objects.filter(org_id=p.org_id, is_active=True).order_by("name")
    out = [{"id": str(e.pk), "name": e.name, "code": e.code, "state": e.state, "gstin": e.gstin} for e in rows]
    return sorted(out, key=lambda x: x["id"] != str(p.entity_id))


def _check_entity(d, p):
    e = d.get("issuing_entity")
    if e and e.org_id != p.org_id:
        raise Http404
    if e and e.pk == p.entity_id:
        d["issuing_entity"] = None  # same as the project's company


class _Ctx:
    def __init__(self, view):
        self.request, self.authz = view.request, view.authz


# ------------------------------------------------------------------ VN-04 portal: the vendor's released POs
class PortalPoViewSet(viewsets.GenericViewSet):
    def _vendor(self):
        v = vendor_of(self.request.user)
        if not v:
            raise Http404
        return v

    def _qs(self, v):
        return base_qs().filter(vendor=v, revisions__isnull=False).distinct()

    def _row(self, p):
        """Vendors see the last *released* revision — never an amendment still in preparation."""
        snap = p.revisions.first()
        row = po_row(p)
        for k in ("committed", "permittedActions", "awardOpen"):
            row.pop(k, None)
        row["receipts"] = [r for r in row["receipts"] if r["status"] == "posted"]
        row["status"] = ("cancelled" if p.status == "cancelled" else "closed" if p.status == "closed"
                         else "released" if snap else "awaiting_signature")  # shared before signing: view only, no accept
        row["amendmentPending"] = p.status == "amending" or (p.status == "in_review" and p.in_amendment)
        if snap:  # figures and lines exactly as signed
            sn = snap.snapshot
            row.update({k: sn[k] for k in ("subtotal", "cgst", "sgst", "igst", "freight", "total") if k in sn})
            row["revision"] = snap.revision
            cur = {l["id"]: l for l in row["lines"]}
            row["lines"] = [{**cur.get(l["id"], {}), "qty": l["qty"], "rate": l["rate"], "taxPct": l["taxPct"], "amount": l["amount"],
                             "schedule": l["schedule"]} for l in sn["lines"]]
            for l in row["lines"]:
                l.pop("awardOpen", None)
        return row

    def list(self, request):
        v = self._vendor()
        return Response({"items": [self._row(p) for p in self._qs(v)]})

    def retrieve(self, request, pk=None):
        p = self._qs(self._vendor()).filter(pk=pk).first()
        if not p:
            raise Http404
        return Response(self._row(p))

    @action(detail=True, methods=["post"])
    def acknowledge(self, request, pk=None):
        p = self._qs(self._vendor()).filter(pk=pk).first()
        if not p:
            raise Http404
        svc.acknowledge(request.user, p)
        return Response(self._row(base_qs().get(pk=pk)))


@extend_schema(request=None, responses=serializers.DictField())
@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
def public_po(request, code):
    """Vendor opens the emailed PO link (no login): GET shows the released PO; POST {name} accepts it."""
    from django.db import transaction
    from . import po_links
    p = po_links.resolve(code)
    if not p:
        raise Http404
    if request.method == "POST":
        with transaction.atomic():
            po_links.accept(p, str(request.data.get("name", ""))[:120], str(request.data.get("remark", ""))[:1000])
        p.refresh_from_db()
    row = PortalPoViewSet()._row(p)
    from .dispatch import row as dispatch_row
    row.update({"acceptedAt": p.acknowledged_at, "acceptedName": p.acknowledged_name, "remark": p.vendor_remark, "buyer": getattr(p.issuing_entity or p.entity, "name", ""),
                "vendorDispatches": [{k: v for k, v in dispatch_row(d).items() if k != "files"} for d in p.vendor_dispatches.all()[:20]],
                "dispatchLines": [{"lineNo": l.line_no, "item": l.item.name, "spec": l.spec, "uom": l.uom.code, "ordered": str(l.released_qty.normalize()), "pending": str(l.outstanding.normalize())} for l in p.lines.select_related("item", "uom").order_by("line_no")]})
    return Response(row)


@extend_schema(request=None, responses=serializers.DictField())
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def public_po_dispatch(request, code):
    """Vendor intimates dispatch from the PO link: vehicle, driver, challan, qty per line and photos (no login)."""
    from . import po_links, dispatch
    p = po_links.resolve(code)
    if not p:
        raise Http404
    d = dispatch.create(p, request.data, request.FILES)
    return Response({k: v for k, v in dispatch.row(d).items() if k != "files"}, status=201)
