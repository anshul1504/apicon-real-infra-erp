"""VN-01 Vendor database API. Entity-scoped; bank details masked unless the viewer holds vendor:view_bank."""
from django.db.models import Count, Q
from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import AuditEvent, LegalEntity
from core.services import Forbidden, audit
from masters.models import ItemCategory
from workflow import engine

from . import services
from .models import Vendor


class ContactIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    designation = serializers.CharField(max_length=80, required=False, allow_blank=True)
    phone = serializers.RegexField(r"^[0-9+\- ]{7,15}$", required=False, allow_blank=True,
                                   error_messages={"invalid": "Enter a valid phone number"})
    email = serializers.EmailField(required=False, allow_blank=True)
    isPrimary = serializers.BooleanField(required=False, default=False, source="is_primary")


class VendorIn(serializers.Serializer):
    legalName = serializers.CharField(max_length=200, source="legal_name")
    tradeName = serializers.CharField(max_length=200, required=False, allow_blank=True, source="trade_name")
    vendorType = serializers.ChoiceField(choices=Vendor.Type.choices, source="vendor_type")
    pan = serializers.CharField(max_length=10, required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=15, required=False, allow_blank=True)
    msmeNo = serializers.CharField(max_length=30, required=False, allow_blank=True, source="msme_no")
    categoryIds = serializers.PrimaryKeyRelatedField(queryset=ItemCategory.objects.all(), many=True, required=False,
                                                     source="categories")
    services = serializers.CharField(max_length=300, required=False, allow_blank=True)
    address = serializers.CharField(max_length=300, required=False, allow_blank=True)
    city = serializers.CharField(max_length=80, required=False, allow_blank=True)
    state = serializers.CharField(max_length=80, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)
    bankAccountName = serializers.CharField(max_length=120, required=False, allow_blank=True, source="bank_account_name")
    bankAccountNo = serializers.CharField(max_length=20, required=False, allow_blank=True, source="bank_account_no")
    bankIfsc = serializers.CharField(max_length=11, required=False, allow_blank=True, source="bank_ifsc")
    bankName = serializers.CharField(max_length=120, required=False, allow_blank=True, source="bank_name")
    contacts = ContactIn(many=True, required=False)


class VendorCreate(VendorIn):
    entityId = serializers.PrimaryKeyRelatedField(queryset=LegalEntity.objects.all(), source="entity")


class VendorPatch(VendorIn):
    expectedVersion = serializers.IntegerField()
    legalName = serializers.CharField(max_length=200, source="legal_name", required=False)
    vendorType = serializers.ChoiceField(choices=Vendor.Type.choices, source="vendor_type", required=False)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["submit", "approve", "return", "reject", "block", "unblock",
                                              "approve_bank", "reject_bank"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


def mask(no):
    return f"XXXX{no[-4:]}" if no else ""


class VendorOut(serializers.ModelSerializer):
    entity = serializers.SerializerMethodField()
    documentNo = serializers.CharField(source="document_no")
    legalName = serializers.CharField(source="legal_name")
    tradeName = serializers.CharField(source="trade_name")
    vendorType = serializers.CharField(source="vendor_type")
    vendorTypeLabel = serializers.CharField(source="get_vendor_type_display")
    msmeNo = serializers.CharField(source="msme_no")
    categories = serializers.SerializerMethodField()
    contacts = serializers.SerializerMethodField()
    bank = serializers.SerializerMethodField()
    pendingBank = serializers.SerializerMethodField()
    blockReason = serializers.CharField(source="block_reason")
    awardEligible = serializers.BooleanField(source="award_eligible")
    createdBy = serializers.SerializerMethodField()
    createdAt = serializers.DateTimeField(source="created_at")
    updatedAt = serializers.DateTimeField(source="updated_at")
    permittedTransitions = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = Vendor
        fields = ["id", "entity", "documentNo", "status", "version", "legalName", "tradeName", "vendorType",
                  "vendorTypeLabel", "pan", "gstin", "msmeNo", "categories", "services", "address", "city", "state",
                  "pincode", "contacts", "bank", "pendingBank", "blockReason", "awardEligible", "createdBy",
                  "createdAt", "updatedAt", "permittedTransitions", "permissions"]

    def _view(self):
        return self.context["view"]

    def _full_bank(self, o):
        return self._view().authz.can(o.RESOURCE, "view_bank", o).allowed

    def get_entity(self, o):
        return {"id": str(o.entity_id), "code": o.entity.code, "name": o.entity.name}

    def get_categories(self, o):
        return [{"id": str(c.pk), "code": c.code, "name": c.name} for c in o.categories.all()]

    def get_contacts(self, o):
        return [{"name": c.name, "designation": c.designation, "phone": c.phone, "email": c.email,
                 "isPrimary": c.is_primary} for c in o.contacts.all()]

    def get_bank(self, o):
        full = self._full_bank(o)
        return {"accountName": o.bank_account_name, "accountNo": o.bank_account_no if full else mask(o.bank_account_no),
                "ifsc": o.bank_ifsc, "bankName": o.bank_name, "masked": not full}

    def get_pendingBank(self, o):
        if not o.pending_bank:
            return None
        full = self._full_bank(o)
        p = o.pending_bank
        return {"accountName": p.get("bank_account_name", ""),
                "accountNo": p.get("bank_account_no", "") if full else mask(p.get("bank_account_no", "")),
                "ifsc": p.get("bank_ifsc", ""), "bankName": p.get("bank_name", ""),
                "requestedBy": (o.pending_bank_by.get_full_name() or o.pending_bank_by.username) if o.pending_bank_by_id else None}

    def get_createdBy(self, o):
        return o.created_by.get_full_name() or o.created_by.username

    def get_permittedTransitions(self, o):
        v = self._view()
        return services.permitted_transitions(v.request.user, o, v.authz)

    def get_permissions(self, o):
        a = self._view().authz
        can_edit = a.can(o.RESOURCE, "edit_draft", o).allowed
        return {"edit": can_edit and o.status not in (Vendor.Status.IN_REVIEW, Vendor.Status.REJECTED),
                "viewBank": self._full_bank(o)}


class VendorListOut(serializers.ModelSerializer):
    documentNo = serializers.CharField(source="document_no")
    legalName = serializers.CharField(source="legal_name")
    vendorType = serializers.CharField(source="vendor_type")
    vendorTypeLabel = serializers.CharField(source="get_vendor_type_display")
    categories = serializers.SerializerMethodField()
    primaryContact = serializers.SerializerMethodField()
    awardEligible = serializers.BooleanField(source="award_eligible")
    bankChangePending = serializers.SerializerMethodField()
    entityCode = serializers.CharField(source="entity.code")
    updatedAt = serializers.DateTimeField(source="updated_at")

    class Meta:
        model = Vendor
        fields = ["id", "version", "documentNo", "status", "legalName", "vendorType", "vendorTypeLabel", "gstin", "pan", "city",
                  "categories", "categoryIds", "primaryContact", "awardEligible", "bankChangePending", "entityCode", "updatedAt"]

    categoryIds = serializers.SerializerMethodField()

    def get_categories(self, o):
        return [c.name for c in o.categories.all()]

    def get_categoryIds(self, o):
        return [str(c.pk) for c in o.categories.all()]

    def get_primaryContact(self, o):
        c = next(iter(o.contacts.all()), None)
        return {"name": c.name, "phone": c.phone, "email": c.email} if c else None

    def get_bankChangePending(self, o):
        return bool(o.pending_bank)


class VendorViewSet(ScopedViewSetMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """GET/POST /vendors, GET/PATCH /vendors/{id}, POST /vendors/{id}/transitions, GET /vendors/{id}/history."""

    resource = "vendor"
    project_field = None
    site_field = None
    serializer_class = VendorListOut

    def base(self):
        return Vendor.objects.select_related("entity", "created_by", "pending_bank_by").prefetch_related(
            "categories", "contacts")

    def get_queryset(self):
        qs = self.scope_filter(self.base())
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("type"):
            qs = qs.filter(vendor_type=p["type"])
        if p.get("category"):
            qs = qs.filter(categories__pk=p["category"])
        if p.get("q"):
            t = p["q"].strip()
            qs = qs.filter(Q(legal_name__icontains=t) | Q(trade_name__icontains=t) | Q(gstin__icontains=t)
                           | Q(pan__icontains=t) | Q(document_no__icontains=t) | Q(city__icontains=t)
                           | Q(services__icontains=t))
        if p.get("bankPending") == "1":
            qs = qs.filter(pending_bank__isnull=False)
        return qs.distinct()

    def _get(self, pk):
        return self.get_object_or_404(self.base(), pk)

    def _out(self, v, code=200):
        return Response(VendorOut(self._get(v.pk), context={"view": self, "request": self.request}).data, status=code)

    @extend_schema(responses=serializers.DictField())
    @action(detail=False, methods=["get"])
    def summary(self, request):
        """Counts per status for the list header."""
        rows = self.scope_filter(Vendor.objects.all()).values("status").annotate(n=Count("id"))
        out = {r["status"]: r["n"] for r in rows}
        out["bankPending"] = self.scope_filter(Vendor.objects.filter(pending_bank__isnull=False)).count()
        return Response(out)

    @extend_schema(responses=serializers.ListField())
    @action(detail=False, methods=["get"])
    def categories(self, request):
        """Item categories a vendor can be tagged with (organisation master)."""
        return Response([{"id": str(c.pk), "code": c.code, "name": c.name}
                         for c in ItemCategory.objects.filter(org_id=request.user.org_id).order_by("name")])

    @extend_schema(responses=serializers.DictField())
    @action(detail=False, methods=["get"])
    def dedupe(self, request):
        """Live duplicate check while typing (VN-01 'detect duplicates')."""
        p = request.query_params
        org = request.user.org_id
        hard, soft = services.duplicates(org, pan=(p.get("pan") or "").strip().upper(),
                                         gstin=(p.get("gstin") or "").strip().upper(), name=p.get("name") or "",
                                         exclude=p.get("exclude") or None)
        visible = set(self.scope_filter(Vendor.objects.all()).values_list("pk", flat=True))
        row = lambda v: {"id": str(v.pk) if v.pk in visible else None, "legalName": v.legal_name,
                         "documentNo": v.document_no, "status": v.status}
        return Response({"exact": [row(v) for v in hard], "similar": [row(v) for v in soft if v not in hard]})

    def retrieve(self, request, pk=None):
        return self._out(self._get(pk))

    @extend_schema(request=VendorCreate, responses={201: VendorOut})
    @idempotent
    def create(self, request):
        s = VendorCreate(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        entity = d.pop("entity")
        if entity.org_id != request.user.org_id or not self.authz.check(self.resource, "create_draft", entity_id=entity.pk).allowed:
            raise Http404
        v = services.create(request.user, entity=entity, data=d)
        return self._out(v, status.HTTP_201_CREATED)

    @extend_schema(request=VendorPatch, responses=VendorOut)
    def partial_update(self, request, pk=None):
        v = self._get(pk)
        if not self.authz.can(v.RESOURCE, "edit_draft", v).allowed:
            raise Forbidden("Not allowed to edit vendors")
        s = VendorPatch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        v = services.update(request.user, v, d.pop("expectedVersion"), d)
        return self._out(v)

    @extend_schema(request=TransitionIn, responses=VendorOut)
    @action(detail=True, methods=["post"])
    def transitions(self, request, pk=None):
        v = self._get(pk)
        s = TransitionIn(data=request.data)
        s.is_valid(raise_exception=True)
        act = s.validated_data["action"]
        need = {"submit": "submit", "block": "block", "unblock": "block", "approve_bank": "approve_bank",
                "reject_bank": "approve_bank"}.get(act)
        if need and not self.authz.can(v.RESOURCE, need, v).allowed:
            raise Forbidden("You are not allowed to do this")
        v = services.transition(request.user, v, act, s.validated_data["expectedVersion"],
                                s.validated_data.get("note", ""), authz=self.authz)
        return self._out(v)

    @action(detail=True, methods=["get"])
    def payments(self, request, pk=None):
        """Payments made to this vendor with UTR and payment screenshot — for anyone who may view the vendor (purchase too). Client 2026-12-31."""
        from accounting.models import VendorPayment
        from accounting.paid_notice import proofs
        v = self._get(pk)
        out = []
        for p in VendorPayment.objects.filter(vendor=v, status__in=["paid", "released", "approved", "in_review"]).select_related("source_po").order_by("-pay_date", "-created_at")[:100]:
            out.append({"id": str(p.pk), "documentNo": p.document_no, "status": p.status, "payDate": p.pay_date, "paidOn": p.cleared_on, "amount": f"{p.amount:.2f}", "mode": p.mode,
                        "utr": p.clearing_ref if p.clearing_ref != p.document_no else "", "po": {"id": str(p.source_po_id), "documentNo": p.source_po.document_no} if p.source_po_id else None,
                        "proofs": [{"id": str(f.pk), "filename": f.filename, "contentType": f.content_type} for f in proofs(p)]})
        return Response({"items": out})

    @action(detail=True, methods=["get"], url_path=r"payment-proof/(?P<file_id>[0-9a-f-]{36})")
    def payment_proof(self, request, pk=None, file_id=None):
        """Opens a payment screenshot of this vendor's payment (vendor viewers may lack the accounts role)."""
        from django.core.files.storage import default_storage
        from django.http import FileResponse, Http404
        from accounting.models import VendorPayment
        from files.models import FileObject
        v = self._get(pk)
        f = FileObject.objects.filter(pk=file_id, org=request.user.org, owner_type="accounting.vendorpayment", status="complete", is_removed=False).first()
        if not f or not VendorPayment.objects.filter(pk=f.owner_id, vendor=v).exists():
            raise Http404
        try:
            handle = default_storage.open(f.storage_key, "rb")
        except FileNotFoundError:
            raise Http404
        audit("file.download", f, actor=request.user)
        r = FileResponse(handle, as_attachment=True, content_type=f.content_type, filename=f.filename)
        r["Cache-Control"] = "private, no-store"; r["X-Content-Type-Options"] = "nosniff"
        return r

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        v = self._get(pk)
        events = AuditEvent.objects.filter(object_type=v._meta.label_lower, object_id=str(v.pk)).order_by("at")
        return Response({
            "approvals": engine.history(v),
            "audit": [{"at": e.at, "action": e.action, "actor": (e.actor.get_full_name() or e.actor.username) if e.actor else None,
                       "role": e.effective_role, "version": e.object_version, "reason": e.reason} for e in events],
        })
