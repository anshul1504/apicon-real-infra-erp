"""PR-03 RFQ API (buyer side) and VN-04 vendor portal."""
from decimal import Decimal

from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action, api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.throttling import AnonRateThrottle
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import AuditEvent, Project
from core.services import DomainError, Forbidden, audit
from vendors.models import Vendor

from . import rfqs as svc
from .mr_insights import MACHINE_RE
from masters.models import ItemCategory, Uom

from .models import IndentLine, Quotation, Rfq, RfqLine


def _q(v):
    return f"{v.normalize():f}" if isinstance(v, Decimal) else str(v)


class LineIn(serializers.Serializer):
    indentLineId = serializers.PrimaryKeyRelatedField(queryset=IndentLine.objects.all(), source="indent_line")
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)
    spec = serializers.CharField(max_length=500, required=False, allow_blank=True)


class RfqIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    bidDeadline = serializers.DateTimeField(source="bid_deadline")
    deliveryTerms = serializers.CharField(max_length=300, required=False, allow_blank=True, source="delivery_terms")
    paymentTerms = serializers.CharField(max_length=300, required=False, allow_blank=True, source="payment_terms")
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = LineIn(many=True)
    vendorIds = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), many=True, source="vendors")
    vendorLines = serializers.DictField(child=serializers.ListField(child=serializers.UUIDField()), required=False, source="vendor_lines")  # vendorId → indent line ids


class RfqPatch(RfqIn):
    expectedVersion = serializers.IntegerField()
    title = serializers.CharField(max_length=200, required=False)
    bidDeadline = serializers.DateTimeField(source="bid_deadline", required=False)
    lines = LineIn(many=True, required=False)
    vendorIds = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), many=True, source="vendors", required=False)


class ActionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["publish", "amend", "invite", "set_items", "open", "close", "cancel"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    bidDeadline = serializers.DateTimeField(required=False)
    vendorIds = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), many=True, required=False)
    lineIds = serializers.ListField(child=serializers.UUIDField(), required=False)  # invite: items the new vendor(s) quote; empty = all


DETAIL_KEYS = ("make", "model", "phase", "capacity", "warranty")


class QuoteAltIn(serializers.Serializer):
    description = serializers.CharField(max_length=200)
    make = serializers.CharField(max_length=80, required=False, allow_blank=True)
    model = serializers.CharField(max_length=80, required=False, allow_blank=True)
    spec = serializers.CharField(max_length=300, required=False, allow_blank=True)
    rate = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    taxPct = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("40"), required=False)
    leadTimeDays = serializers.IntegerField(min_value=0, max_value=365, required=False)
    remarks = serializers.CharField(max_length=300, required=False, allow_blank=True)


class QuoteLineIn(serializers.Serializer):
    rfqLineId = serializers.PrimaryKeyRelatedField(queryset=RfqLine.objects.all(), source="rfq_line")
    rate = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True)  # blank = only an alternative offered
    taxPct = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("40"),
                                      required=False, source="tax_pct")
    freight = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False)
    leadTimeDays = serializers.IntegerField(min_value=0, max_value=365, required=False, source="lead_time_days")
    offeredItem = serializers.CharField(max_length=200, required=False, allow_blank=True, source="offered_item")
    offeredSpec = serializers.CharField(max_length=500, required=False, allow_blank=True, source="offered_spec")
    offeredGrade = serializers.CharField(max_length=60, required=False, allow_blank=True, source="offered_grade")
    offeredDetails = serializers.DictField(child=serializers.CharField(max_length=80, allow_blank=True), required=False, source="offered_details")
    alternatives = QuoteAltIn(many=True, required=False, max_length=3)
    remarks = serializers.CharField(max_length=300, required=False, allow_blank=True)
    # PR-04 normalisation: quoted per another unit → factor = RFQ units in one quoted unit
    quoteUomId = serializers.PrimaryKeyRelatedField(queryset=Uom.objects.all(), source="quote_uom", required=False, allow_null=True)
    uomFactor = serializers.DecimalField(max_digits=14, decimal_places=6, min_value=Decimal("0.000001"), required=False,
                                         source="uom_factor")


class QuoteIn(serializers.Serializer):
    validityDays = serializers.IntegerField(min_value=1, max_value=365, required=False, source="validity_days")
    deliveryTerms = serializers.CharField(max_length=300, required=False, allow_blank=True, source="delivery_terms")
    paymentTerms = serializers.CharField(max_length=300, required=False, allow_blank=True, source="payment_terms")
    notes = serializers.CharField(required=False, allow_blank=True)
    currency = serializers.ChoiceField(choices=["INR", "USD", "EUR", "GBP", "JPY", "CNY", "AED"], required=False)
    fxRate = serializers.DecimalField(max_digits=12, decimal_places=4, min_value=Decimal("0.0001"), required=False, source="fx_rate")
    lines = QuoteLineIn(many=True)


class BuyerQuoteIn(QuoteIn):
    vendorId = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all(), source="vendor")


class LateIn(serializers.Serializer):
    accept = serializers.BooleanField()
    note = serializers.CharField(max_length=300)


def line_row(ln):
    return {"id": str(ln.pk), "lineNo": ln.line_no, "item": {"id": str(ln.item_id), "code": ln.item.code, "name": ln.item.name},
            "uom": ln.uom.code, "qty": _q(ln.qty), "spec": ln.spec, "indentNo": ln.indent_line.indent.document_no,
            "indentId": str(ln.indent_line.indent_id)}


def split_grade(spec):
    """RFQ spec text is "Grade Fe500D · 12 mm …" (from the request) → {grade, size} for the vendor page."""
    parts = [p.strip() for p in (spec or "").split("·")]
    grade = next((p[6:].strip() for p in parts if p.lower().startswith("grade ")), "")
    return {"grade": grade, "size": " · ".join(p for p in parts if p and not p.lower().startswith("grade "))}


def quote_row(q, rfq, *, with_rates):
    row = {"id": str(q.id), "vendor": {"id": str(q.vendor_id), "name": q.vendor.legal_name}, "revision": q.revision,
           "rfqRevision": q.rfq_revision, "submittedAt": q.submitted_at.isoformat(), "via": q.via, "isCurrent": q.is_current,
           "isLate": q.is_late, "lateStatus": q.late_status, "lateNote": q.late_note, "sealed": not with_rates,
           "countsInOpening": svc.counts_for_opening(q)}
    if with_rates:
        lines, total = [], Decimal("0")
        for l in q.lines.all():  # normalised to INR per RFQ UOM (PR-04)
            base = (l.unit_rate_inr * l.rfq_line.qty).quantize(Decimal("0.01"))
            tax = (base * l.tax_pct / 100).quantize(Decimal("0.01"))
            freight = l.freight_inr.quantize(Decimal("0.01"))
            landed = base + tax + freight
            total += landed
            lines.append({"rfqLineId": str(l.rfq_line_id), "rate": _q(l.rate), "unitRateInr": _q(l.unit_rate_inr.quantize(Decimal("0.01"))),
                          "quoteUom": l.quote_uom.code if l.quote_uom_id else None, "uomFactor": _q(l.uom_factor),
                          "taxPct": _q(l.tax_pct), "freight": _q(freight),
                          "leadTimeDays": l.lead_time_days, "offeredItem": l.offered_item, "offeredSpec": l.offered_spec,
                          "offeredGrade": l.offered_grade, "remarks": l.remarks, "offeredDetails": l.offered_details or {},
                          "alternatives": l.alternatives or [], "instead": l.instead,
                          "amount": _q(base), "tax": _q(tax), "landed": _q(landed)})
        row.update({"currency": q.currency, "fxRate": _q(q.fx_rate), "lines": lines, "total": _q(total), "validityDays": q.validity_days, "deliveryTerms": q.delivery_terms,
                    "paymentTerms": q.payment_terms, "notes": q.notes})
    return row


class RfqOut(serializers.ModelSerializer):
    documentNo = serializers.CharField(source="document_no")
    bidDeadline = serializers.DateTimeField(source="bid_deadline")
    deliveryTerms = serializers.CharField(source="delivery_terms")
    paymentTerms = serializers.CharField(source="payment_terms")
    openedAt = serializers.DateTimeField(source="opened_at")
    project = serializers.SerializerMethodField()
    lines = serializers.SerializerMethodField()
    invites = serializers.SerializerMethodField()
    bids = serializers.SerializerMethodField()
    createdBy = serializers.SerializerMethodField()
    permittedActions = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()
    award = serializers.SerializerMethodField()
    vendorPicks = serializers.SerializerMethodField()
    entityId = serializers.UUIDField(source="entity_id", read_only=True)

    class Meta:
        model = Rfq
        fields = ["id", "entityId", "documentNo", "status", "version", "revision", "title", "bidDeadline", "deliveryTerms",
                  "paymentTerms", "notes", "openedAt", "project", "lines", "invites", "bids", "createdBy",
                  "permittedActions", "permissions", "award", "vendorPicks"]

    def get_vendorPicks(self, o):
        out = []
        for a in o.awards.filter(vendor_pick=True).exclude(status__in=("cancelled", "rejected")).prefetch_related("lines__vendor").order_by("created_at"):
            v = next(iter(a.lines.all()), None)
            out.append({"id": str(a.pk), "documentNo": a.document_no, "status": a.status, "total": _q(a.total), "items": len(a.lines.all()),
                        "vendor": {"id": str(v.vendor_id), "name": v.vendor.legal_name} if v else None,
                        "poNo": next((p.document_no for p in a.purchase_orders.all()), None) if hasattr(a, "purchase_orders") else None})
        return out

    def get_award(self, o):
        a = o.awards.filter(vendor_pick=False).exclude(status__in=("cancelled", "rejected")).order_by("-created_at").first()
        return {"id": str(a.pk), "documentNo": a.document_no, "status": a.status, "total": _q(a.total)} if a else None

    def get_project(self, o):
        return {"id": str(o.project_id), "code": o.project.code, "name": o.project.name}

    def get_lines(self, o):
        return [line_row(l) for l in o.lines.all()]

    def get_invites(self, o):
        quotes = {}
        for q in o.quotations.all():
            quotes.setdefault(q.vendor_id, []).append(q)
        return [{"vendor": {"id": str(i.vendor_id), "name": i.vendor.legal_name, "city": i.vendor.city,
                            "eligible": i.vendor.award_eligible},
                 "status": i.status, "declineReason": i.decline_reason, "revisions": len(quotes.get(i.vendor_id, [])),
                 "link": {"sentAt": i.link_sent_at, "sentTo": i.link_sent_to, "openedAt": i.link_opened_at},
                 "items": [f"{l.item.name}" for l in i.lines.all()], "lineIds": [str(l.pk) for l in i.lines.all()]}  # empty = all items
                for i in o.invites.all()]

    def get_bids(self, o):
        # PR-03: sealed until authorised opening — no rates leave the server before that
        return [quote_row(q, o, with_rates=not svc.sealed(o)) for q in o.quotations.all() if q.is_current]

    def get_createdBy(self, o):
        return o.created_by.get_full_name() or o.created_by.username

    def get_permittedActions(self, o):
        v = self.context["view"]
        return svc.permitted_actions(v.request.user, o, v.authz)

    def get_permissions(self, o):
        v = self.context["view"]
        return {"edit": o.status == Rfq.Status.DRAFT and v.authz.can(o.RESOURCE, "edit_draft", o).allowed}


class RfqListOut(serializers.ModelSerializer):
    documentNo = serializers.CharField(source="document_no")
    bidDeadline = serializers.DateTimeField(source="bid_deadline")
    items = serializers.SerializerMethodField()
    invited = serializers.SerializerMethodField()
    received = serializers.SerializerMethodField()
    latePending = serializers.SerializerMethodField()

    class Meta:
        model = Rfq
        fields = ["id", "documentNo", "status", "title", "bidDeadline", "revision", "items", "invited", "received", "latePending"]

    def get_items(self, o):
        return [f"{l.item.name} × {l.qty.normalize():f} {l.uom.code}" for l in o.lines.all()]

    def get_invited(self, o):
        return len(o.invites.all())

    def get_received(self, o):
        return len({q.vendor_id for q in o.quotations.all()})

    def get_latePending(self, o):
        return sum(1 for q in o.quotations.all() if q.late_status == Quotation.Late.PENDING)


PREFETCH = ("lines__item", "lines__uom", "lines__indent_line__indent", "invites__vendor", "quotations__vendor",
            "quotations__lines__rfq_line")


class RfqViewSet(ScopedViewSetMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    resource = "rfq"
    serializer_class = RfqListOut

    def base(self):
        return Rfq.objects.select_related("project", "created_by").prefetch_related(*PREFETCH)

    def get_queryset(self):
        qs = self.scope_filter(self.base())
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    def _get(self, pk):
        return self.get_object_or_404(self.base(), pk)

    def _out(self, r, code=200):
        return Response(RfqOut(self._get(r.pk), context={"view": self, "request": self.request}).data, status=code)

    def retrieve(self, request, pk=None):
        return self._out(self._get(pk))

    @extend_schema(request=RfqPatch, responses=RfqOut)
    def partial_update(self, request, pk=None):
        r = self._get(pk)
        if not self.authz.can(r.RESOURCE, "edit_draft", r).allowed:
            raise Forbidden("Not allowed")
        s = RfqPatch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        return self._out(svc.update(request.user, r, d.pop("expectedVersion"), **d))

    @extend_schema(request=ActionIn, responses=RfqOut)
    @action(detail=True, methods=["post"])
    def actions(self, request, pk=None):
        r = self._get(pk)
        s = ActionIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        need = "open" if d["action"] == "open" else "submit"
        if not self.authz.can(r.RESOURCE, need, r).allowed and not (d["action"] == "close" and self.authz.can(r.RESOURCE, "open", r).allowed):
            raise Forbidden("You are not allowed to do this")
        r = svc.act(request.user, r, d["action"], d["expectedVersion"], note=d.get("note", ""),
                    bid_deadline=d.get("bidDeadline"), vendors=d.get("vendorIds"), authz=self.authz, line_ids=d.get("lineIds"))
        return self._out(r)

    @extend_schema(request=BuyerQuoteIn, responses=RfqOut)
    @action(detail=True, methods=["post"])
    def quotes(self, request, pk=None):
        """Buyer records an offline (email/hard copy) quotation; it is sealed exactly like a portal bid."""
        r = self._get(pk)
        if not self.authz.can(r.RESOURCE, "submit", r).allowed:
            raise Forbidden("You are not allowed to record quotations")
        s = BuyerQuoteIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        svc.submit_quote(request.user, r, d.pop("vendor"), d, via="buyer")
        return self._out(r)

    @extend_schema(request=LateIn, responses=RfqOut)
    @action(detail=True, methods=["post"], url_path=r"late/(?P<quote_id>[0-9a-f-]+)")
    def late(self, request, pk=None, quote_id=None):
        r = self._get(pk)
        if not self.authz.can(r.RESOURCE, "approve", r).allowed:
            raise Forbidden("Only the procurement approver can decide late bids")
        q = Quotation.objects.filter(pk=quote_id, rfq=r).first()
        if not q:
            raise Http404
        s = LateIn(data=request.data)
        s.is_valid(raise_exception=True)
        svc.decide_late(request.user, q, s.validated_data["accept"], s.validated_data["note"])
        return self._out(r)

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        r = self._get(pk)
        events = AuditEvent.objects.filter(object_type=r._meta.label_lower, object_id=str(r.pk)).order_by("at")
        return Response({"audit": [{"at": e.at, "action": e.action, "reason": e.reason,
                                    "actor": (e.actor.get_full_name() or e.actor.username) if e.actor else None,
                                    "role": e.effective_role} for e in events]})


class QuickVendorIn(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    vendorType = serializers.ChoiceField(choices=Vendor.Type.choices, required=False)
    city = serializers.CharField(max_length=80, required=False, allow_blank=True)
    phone = serializers.RegexField(r"^[0-9+\- ]{7,15}$", required=False, allow_blank=True,
                                   error_messages={"invalid": "Enter a valid phone number"})
    email = serializers.EmailField(required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=15, required=False, allow_blank=True)
    contact = serializers.CharField(max_length=120, required=False, allow_blank=True)
    categoryIds = serializers.PrimaryKeyRelatedField(queryset=ItemCategory.objects.all(), many=True, required=False)


class ProjectRfqs(ScopedViewSetMixin, viewsets.GenericViewSet):
    """GET /projects/{id}/rfq-sources (approved indent balance) and POST /projects/{id}/rfqs."""
    resource = "rfq"

    def _project(self, pk):
        p = Project.objects.filter(pk=pk).first()
        if not p or not self.authz.check(self.resource, "create_draft", entity_id=p.entity_id, project_id=p.pk).allowed:
            raise Http404
        return p

    @extend_schema(responses=serializers.DictField())
    def sources(self, request, project_pk=None):
        p = self._project(project_pk)
        lines = [{"indentLineId": str(l.pk), "indentId": str(l.indent_id), "indentNo": l.indent.document_no,
                  "item": {"id": str(l.item_id), "code": l.item.code, "name": l.item.name, "categoryId": str(l.item.category_id or "")},
                  "uom": l.uom.code, "qty": _q(l.qty), "sourced": _q(l.sourced_qty), "toSource": _q(l.to_source),
                  "requiredBy": l.indent.required_by.isoformat(), "spec": l.spec} for l in svc.sourceable_lines(p)]
        vendors = [{"id": str(v.pk), "name": v.legal_name, "type": v.get_vendor_type_display(), "city": v.city,
                    "categoryIds": [str(c.pk) for c in v.categories.all()]}
                   for v in Vendor.objects.filter(org_id=p.org_id, status=Vendor.Status.ACTIVE).prefetch_related("categories")]
        return Response({"lines": lines, "vendors": vendors})

    @extend_schema(request=QuickVendorIn, responses=serializers.DictField())
    def add_vendor(self, request, project_pk=None):
        """POST /projects/{id}/rfq-vendors — buyer adds a vendor while sourcing; active at once, KYC later."""
        from vendors import services as vsvc
        p = Project.objects.filter(pk=project_pk, org_id=request.user.org_id).first()
        ok = p and (request.user.is_superuser or any(self.authz.check(r, a, entity_id=p.entity_id, project_id=p.pk).allowed
                                                     for r, a in (("rfq", "create_draft"), ("award", "approve"), ("vendor", "create_draft"))))
        if not ok:
            raise Http404
        s = QuickVendorIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        v = vsvc.quick_add(request.user, entity=p.entity, name=d["name"], vendor_type=d.get("vendorType") or Vendor.Type.SUPPLIER,
                           city=d.get("city", ""), phone=d.get("phone", ""), email=d.get("email", ""), gstin=d.get("gstin", ""),
                           contact=d.get("contact", ""), categories=d.get("categoryIds") or None)
        return Response({"id": str(v.pk), "name": v.legal_name, "type": v.get_vendor_type_display(), "city": v.city,
                         "categoryIds": [str(c.pk) for c in v.categories.all()]}, status=status.HTTP_201_CREATED)

    @extend_schema(request=RfqIn, responses={201: RfqOut})
    @idempotent
    def create(self, request, project_pk=None):
        p = self._project(project_pk)
        s = RfqIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        r = svc.create(request.user, project=p, **d)
        r = Rfq.objects.select_related("project", "created_by").prefetch_related(*PREFETCH).get(pk=r.pk)
        return Response(RfqOut(r, context={"view": self, "request": request}).data, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ VN-04 vendor portal
class PortalRfqViewSet(viewsets.GenericViewSet):
    """External vendor sees only RFQs it is invited to, and only its own quotations."""

    def _vendor(self):
        v = svc.vendor_of(self.request.user)
        if not v:
            raise Http404
        return v

    def _rfqs(self, v):
        return (Rfq.objects.filter(invites__vendor=v, status__in=[Rfq.Status.PUBLISHED, Rfq.Status.OPENED, Rfq.Status.AWARDED])
                .select_related("project").prefetch_related("lines__item", "lines__uom", "lines__indent_line__indent").distinct())

    def _row(self, r, v, detail=False):
        mine = [q for q in r.quotations.filter(vendor=v).prefetch_related("lines__rfq_line")]
        invite = r.invites.get(vendor=v)
        row = {"id": str(r.pk), "documentNo": r.document_no, "title": r.title, "status": r.status, "revision": r.revision,
               "bidDeadline": r.bid_deadline.isoformat(), "project": f"{r.project.code} · {r.project.name}",
               "inviteStatus": invite.status, "myRevisions": len(mine)}
        if detail:
            row.update({"deliveryTerms": r.delivery_terms, "paymentTerms": r.payment_terms, "notes": r.notes,
                        "lines": [line_row(l) | {"indentNo": "", "lineNo": n} for n, l in enumerate(svc.invite_lines(invite), start=1)],
                        "myQuotes": [quote_row(q, r, with_rates=True) for q in mine]})
        return row

    def list(self, request):
        v = self._vendor()
        return Response({"vendor": {"id": str(v.pk), "name": v.legal_name, "status": v.status},
                         "items": [self._row(r, v) for r in self._rfqs(v).order_by("-bid_deadline")]})

    def retrieve(self, request, pk=None):
        v = self._vendor()
        r = self._rfqs(v).filter(pk=pk).first()
        if not r:
            raise Http404
        return Response(self._row(r, v, detail=True))

    @extend_schema(request=QuoteIn)
    @action(detail=True, methods=["post"])
    def quote(self, request, pk=None):
        v = self._vendor()
        r = self._rfqs(v).filter(pk=pk).first()
        if not r:
            raise Http404
        s = QuoteIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if any(l["rfq_line"].rfq_id != r.pk for l in d["lines"]):
            raise Http404
        svc.submit_quote(request.user, r, v, d, via="portal")
        return Response(self._row(r, v, detail=True), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def decline(self, request, pk=None):
        v = self._vendor()
        r = self._rfqs(v).filter(pk=pk).first()
        if not r:
            raise Http404
        svc.decline(request.user, r, v, str(request.data.get("reason", "")))
        return Response(self._row(r, v, detail=True))


# ------------------------------------------------------------------ quote links (buyer side)
class LinksIn(serializers.Serializer):
    vendorIds = serializers.ListField(child=serializers.UUIDField(), required=False)
    rotate = serializers.BooleanField(required=False, default=False)


class RfqLinkViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    """POST /rfqs/{id}/send-links — (re)email quote links; POST /rfqs/{id}/quote-link — one vendor's link to share by hand."""
    resource = "rfq"

    def _rfq(self, pk):
        r = self.get_object_or_404(Rfq.objects.select_related("project"), pk)
        if not self.authz.can(r.RESOURCE, "submit", r).allowed:
            raise Forbidden("You are not allowed to send quote links")
        if r.status != Rfq.Status.PUBLISHED:
            raise DomainError("Quote links work only while the RFQ is collecting bids", code="INVALID_TRANSITION", status=409)
        return r

    @extend_schema(request=LinksIn, responses=serializers.DictField())
    def send(self, request, pk=None):
        from . import quote_links
        r = self._rfq(pk)
        s = LinksIn(data=request.data)
        s.is_valid(raise_exception=True)
        invites = r.invites.select_related("vendor")
        if s.validated_data.get("vendorIds"):
            invites = invites.filter(vendor_id__in=s.validated_data["vendorIds"])
        return Response({"items": quote_links.send(r, list(invites), actor=request.user, rotate=s.validated_data["rotate"], reason="manual")})

    @extend_schema(request=serializers.DictField(), responses=serializers.DictField())
    def link(self, request, pk=None):
        from . import quote_links
        r = self._rfq(pk)
        inv = r.invites.select_related("vendor").filter(vendor_id=request.data.get("vendorId")).first()
        if not inv:
            raise Http404
        url = quote_links.url_for(inv)
        audit("rfq.quote_link_copied", r, actor=request.user, data={"vendor": str(inv.vendor_id)})
        phone = next((c.phone for c in inv.vendor.contacts.all() if c.phone), "")
        return Response({"url": url, "vendor": inv.vendor.legal_name, "phone": phone, "documentNo": r.document_no, "title": r.title,
                         "deadline": r.bid_deadline})


# ------------------------------------------------------------------ quote links (vendor side, no login)
class LinkQuoteIn(QuoteIn):
    name = serializers.CharField(max_length=120)  # person submitting on behalf of the vendor


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
def public_quote(request, token):
    """GET: the RFQ as this vendor may see it (+ its own revisions). POST: submit / revise the sealed quotation."""
    from django.utils import timezone
    from iam import otp
    from . import quote_links
    inv = quote_links.resolve(token)
    if not inv:
        raise DomainError("This quotation link is not valid. Ask the buyer to resend it.", code="LINK_INVALID", status=404)
    r, v = inv.rfq, inv.vendor
    otp.rate_limit(f"quote-link:{inv.pk}", 60, 600)
    if request.method == "POST":
        s = LinkQuoteIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if any(l["rfq_line"].rfq_id != r.pk for l in d["lines"]):
            raise DomainError("Quote every line of this RFQ", field_errors={"lines": ["invalid"]})
        name = d.pop("name")
        svc.submit_quote(None, r, v, d, via="link", name=name)
        inv.refresh_from_db()
    elif not inv.link_opened_at:
        inv.link_opened_at = timezone.now()
        inv.save(update_fields=["link_opened_at"])
    r = Rfq.objects.select_related("project", "entity").prefetch_related("lines__item", "lines__uom", "lines__indent_line__indent").get(pk=r.pk)
    mine = list(r.quotations.filter(vendor=v).prefetch_related("lines__rfq_line"))
    accepting = r.status == Rfq.Status.PUBLISHED
    late = timezone.now() >= r.bid_deadline
    return Response({
        "buyer": getattr(r.entity, "name", "Apicon Real Infra"), "vendor": {"name": v.legal_name, "city": v.city, "eligible": v.award_eligible},
        "rfq": {"documentNo": r.document_no, "title": r.title, "status": r.status, "revision": r.revision, "bidDeadline": r.bid_deadline.isoformat(),
                "project": r.project.name, "deliveryTerms": r.delivery_terms, "paymentTerms": r.payment_terms, "notes": r.notes,
                "lines": [{"id": str(l.pk), "lineNo": n, "item": l.item.name, "code": l.item.code, "uom": l.uom.code,
                           "qty": _q(l.qty), "spec": l.spec, **split_grade(l.spec),
                           "isMachine": bool(MACHINE_RE.search(f"{l.item.name} {l.spec}"))}
                          for n, l in enumerate(svc.invite_lines(inv), start=1)]},  # vendor sees its own 1..n, not RFQ line nos
        "inviteStatus": inv.status, "accepting": accepting and v.award_eligible, "late": late,
        "contactName": next((c.name for c in v.contacts.all() if c.name), ""),  # pre-fills "Your name"
        "myQuotes": [quote_row(q, r, with_rates=True) | {"submittedName": q.submitted_name} for q in mine],
    }, status=201 if request.method == "POST" else 200)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
def public_quote_decline(request, token):
    from . import quote_links
    inv = quote_links.resolve(token)
    if not inv:
        raise DomainError("This quotation link is not valid. Ask the buyer to resend it.", code="LINK_INVALID", status=404)
    svc.decline(None, inv.rfq, inv.vendor, str(request.data.get("reason", ""))[:300])
    return Response({"ok": True})
