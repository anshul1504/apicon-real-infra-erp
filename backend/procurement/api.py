from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import Project, Site
from core.services import DomainError, Forbidden
from masters.models import Item, Uom
from projects.models import WbsNode
from workflow import engine

from . import services
from .models import MaterialRequest, PurchaseOrder, PurchaseOrderSchedule


class LineIn(serializers.Serializer):
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source="item")
    uomId = serializers.PrimaryKeyRelatedField(queryset=Uom.objects.all(), source="uom")
    wbsId = serializers.PrimaryKeyRelatedField(queryset=WbsNode.objects.all(), source="wbs", required=False, allow_null=True)  # optional: General WBS
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)
    factor = serializers.DecimalField(max_digits=18, decimal_places=6, required=False, allow_null=True)  # 1 uom = factor × base unit
    length = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    width = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    thickness = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    grade = serializers.CharField(max_length=60, required=False, allow_blank=True)
    spec = serializers.CharField(max_length=300, required=False, allow_blank=True)
    usage = serializers.ChoiceField(choices=["consumable", "non_consumable", ""], required=False, allow_blank=True)
    remarks = serializers.CharField(max_length=200, required=False, allow_blank=True)


class MrIn(serializers.Serializer):
    siteId = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), source="site", required=False,
                                                allow_null=True)
    needBy = serializers.DateField(source="need_by")
    purpose = serializers.CharField(max_length=200, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    clientDraftId = serializers.CharField(max_length=64, required=False, allow_blank=True, source="client_draft_id")
    lines = LineIn(many=True)


class MrPatch(MrIn):
    expectedVersion = serializers.IntegerField()
    needBy = serializers.DateField(source="need_by", required=False)
    lines = LineIn(many=True, required=False)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["submit", "approve", "return", "reject", "cancel"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True)
    lines = serializers.ListField(child=serializers.DictField(), required=False, allow_null=True)


class LineOut(serializers.Serializer):
    id = serializers.UUIDField()
    lineNo = serializers.IntegerField(source="line_no")
    item = serializers.SerializerMethodField()
    uom = serializers.CharField(source="uom.code")
    uomId = serializers.UUIDField(source="uom_id")
    wbs = serializers.SerializerMethodField()
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)
    approvedQty = serializers.DecimalField(max_digits=18, decimal_places=3, source="approved_qty")
    reservedQty = serializers.DecimalField(max_digits=18, decimal_places=3, source="reserved_qty")
    issuedQty = serializers.DecimalField(max_digits=18, decimal_places=3, source="issued_qty")
    toProcure = serializers.DecimalField(max_digits=18, decimal_places=3, source="to_procure")
    indentedQty = serializers.DecimalField(max_digits=18, decimal_places=3, source="indented_qty")
    decision = serializers.CharField()
    decisionNote = serializers.CharField(source="decision_note")
    approvedSpec = serializers.CharField(source="approved_spec")
    decidedBy = serializers.SerializerMethodField()
    proposal = serializers.SerializerMethodField()

    def get_decidedBy(self, o):
        return (o.decided_by.get_full_name() or o.decided_by.username) if o.decided_by_id else None

    def get_proposal(self, o):
        if o.proposed_qty is None and not o.proposed_spec: return None
        return {"qty": str(o.proposed_qty.normalize()) if o.proposed_qty is not None else None, "spec": o.proposed_spec, "note": o.proposed_note,
                "by": (o.proposed_by.get_full_name() or o.proposed_by.username) if o.proposed_by_id else None}
    openToIndent = serializers.DecimalField(max_digits=18, decimal_places=3, source="open_to_indent")
    length = serializers.DecimalField(max_digits=12, decimal_places=2)
    width = serializers.DecimalField(max_digits=12, decimal_places=2)
    thickness = serializers.DecimalField(max_digits=12, decimal_places=2)
    grade = serializers.CharField()
    spec = serializers.CharField()
    usage = serializers.CharField()
    remarks = serializers.CharField()

    def get_item(self, o):
        return {"id": str(o.item_id), "code": o.item.code, "name": o.item.name, "approval": o.item.approval}

    def get_wbs(self, o):
        return {"id": str(o.wbs_id), "code": o.wbs.code, "name": o.wbs.name}


class MrOut(serializers.ModelSerializer):
    entityId = serializers.UUIDField(source="entity_id")
    documentNo = serializers.CharField(source="document_no")
    needBy = serializers.DateField(source="need_by")
    project = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    createdBy = serializers.SerializerMethodField()
    createdAt = serializers.DateTimeField(source="created_at")
    updatedAt = serializers.DateTimeField(source="updated_at")
    lines = LineOut(many=True)
    permittedTransitions = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = MaterialRequest
        fields = ["id", "entityId", "documentNo", "status", "version", "needBy", "purpose", "notes", "project", "site",
                  "createdBy", "createdAt", "updatedAt", "lines", "permittedTransitions", "permissions"]

    def get_project(self, o):
        return {"id": str(o.project_id), "code": o.project.code, "name": o.project.name}

    def get_site(self, o):
        return {"id": str(o.site_id), "code": o.site.code, "name": o.site.name} if o.site_id else None

    def get_createdBy(self, o):
        return o.created_by.get_full_name() or o.created_by.username

    def get_permittedTransitions(self, o):
        v = self.context["view"]
        return services.permitted_transitions(v.request.user, o, v.authz)

    def get_permissions(self, o):
        v = self.context["view"]
        return {"edit": (o.status in services.EDITABLE and v.authz.can(o.RESOURCE, "edit_draft", o).allowed) or services.can_review_edit(v.request.user, o, v.authz), "reserve": o.status == "approved" and v.authz.can(o.RESOURCE, "reserve", o).allowed,
                "proposeChange": o.status == "approved" and v.authz.check("indent", "create_draft", entity_id=o.entity_id, project_id=o.project_id).allowed,
                "decideLines": o.status == "approved" and any(l.decision == "waiting" for l in o.lines.all()) and v.authz.can(o.RESOURCE, "approve", o).allowed}


class MaterialRequestViewSet(ScopedViewSetMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    resource = "material_request"
    serializer_class = MrOut

    def get_queryset(self):
        qs = MaterialRequest.objects.select_related("project", "site", "created_by").prefetch_related(
            "lines__item", "lines__uom", "lines__wbs", "lines__decided_by", "lines__proposed_by")
        qs = self.scope_filter(qs)
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    def _get(self, pk):
        return self.get_object_or_404(self.get_queryset(), pk)

    def retrieve(self, request, pk=None):
        return Response(MrOut(self._get(pk), context=self.get_serializer_context()).data)

    @extend_schema(request=MrPatch, responses=MrOut)
    def partial_update(self, request, pk=None):
        mr = self._get(pk)
        s = MrPatch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if mr.status not in services.EDITABLE and services.can_review_edit(request.user, mr, self.authz):
            mr = services.review_edit(request.user, mr, d.pop("expectedVersion", None), self.authz, **d)
            return Response(MrOut(self._get(mr.pk), context=self.get_serializer_context()).data)
        if not self.authz.can(self.resource, "edit_draft", mr).allowed:
            raise Forbidden("Not allowed to edit")
        mr = services.update(request.user, mr, d.pop("expectedVersion", None), **d)
        return Response(MrOut(self._get(mr.pk), context=self.get_serializer_context()).data)

    @extend_schema(request=TransitionIn, responses=MrOut)
    @action(detail=True, methods=["post"])
    def transitions(self, request, pk=None):
        mr = self._get(pk)
        s = TransitionIn(data=request.data)
        s.is_valid(raise_exception=True)
        act = s.validated_data["action"]
        if act in ("submit",) and not self.authz.can(self.resource, "submit", mr).allowed:
            raise Forbidden("Not allowed to submit")
        if act == "cancel" and not (mr.created_by_id == request.user.pk or self.authz.can(self.resource, "submit", mr).allowed):
            raise Forbidden("Not allowed to cancel")
        mr = services.transition(request.user, mr, act, s.validated_data["expectedVersion"],
                                 s.validated_data.get("note", ""), authz=self.authz, lines=s.validated_data.get("lines"))
        return Response(MrOut(self._get(mr.pk), context=self.get_serializer_context()).data)

    @extend_schema(responses=serializers.DictField())
    @action(detail=True, methods=["get"])
    def insights(self, request, pk=None):
        """Per line: stock by store / site, same machines in the plant register, last purchases (for the approver)."""
        from .mr_insights import insights
        return Response(insights(self._get(pk)))

    @action(detail=True, methods=["get"], url_path="purchase-status")
    def purchase_status(self, request, pk=None):
        """Requester's view: which POs carry this request, vendor accepted or not, expected delivery, received so far."""
        from django.db.models import Min
        mr = self._get(pk)
        ids = MaterialRequest.objects.filter(pk=mr.pk).values_list("lines__indent_allocations__line__rfq_lines__award_lines__po_lines__po", flat=True)
        out = []
        for p in PurchaseOrder.objects.filter(pk__in=[i for i in ids if i]).exclude(status__in=["cancelled", "rejected"]).select_related("vendor").prefetch_related("lines__item", "lines__uom"):
            due = PurchaseOrderSchedule.objects.filter(line__po=p).aggregate(d=Min("due_date"))["d"]
            out.append({"id": str(p.pk), "documentNo": p.document_no, "vendor": p.vendor.legal_name, "status": p.status,
                        "acceptedAt": p.acknowledged_at.isoformat() if p.acknowledged_at else None, "expected": due.isoformat() if due else None,
                        "lines": [{"item": l.item.name, "uom": l.uom.code, "ordered": str(l.released_qty or l.qty), "received": str(l.received_qty)} for l in p.lines.all()]})
        return Response({"items": out})

    @action(detail=True, methods=["post"], url_path="propose-change")
    def propose_change(self, request, pk=None):
        """Purchase: the approved spec / quantity is not available — send the line back to the approver with what is."""
        mr = self._get(pk)
        if not self.authz.check("indent", "create_draft", entity_id=mr.entity_id, project_id=mr.project_id).allowed:
            raise Forbidden("Only purchase can propose a change")
        try: ver = int(request.data.get("expectedVersion"))
        except (TypeError, ValueError): raise DomainError("expectedVersion required", field_errors={"expectedVersion": ["required"]})
        d = request.data
        mr = services.propose_change(request.user, mr, ver, d.get("lineId"), d.get("qty"), d.get("spec"), d.get("note"))
        return Response(MrOut(self._get(mr.pk), context=self.get_serializer_context()).data)

    @action(detail=True, methods=["post"], url_path="decide-lines")
    def decide_lines(self, request, pk=None):
        """Approve / reject lines left waiting on an approved request (line-wise approval)."""
        mr = self._get(pk)
        if not self.authz.can(self.resource, "approve", mr).allowed:
            raise Forbidden("Not allowed to approve this request")
        try: ver = int(request.data.get("expectedVersion"))
        except (TypeError, ValueError): raise DomainError("expectedVersion required", field_errors={"expectedVersion": ["required"]})
        mr = services.decide_lines(request.user, mr, ver, request.data.get("lines") or [], self.authz)
        return Response(MrOut(self._get(mr.pk), context=self.get_serializer_context()).data)

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        mr = self._get(pk)
        from core.models import AuditEvent
        events = AuditEvent.objects.filter(object_type=mr._meta.label_lower, object_id=str(mr.pk)).order_by("at")
        return Response({
            "approvals": engine.history(mr),
            "audit": [{"at": e.at, "action": e.action, "actor": (e.actor.get_full_name() or e.actor.username) if e.actor else None,
                       "role": e.effective_role, "version": e.object_version, "reason": e.reason} for e in events],
        })


class ProjectMaterialRequests(ScopedViewSetMixin, viewsets.GenericViewSet):
    """POST /projects/{projectId}/material-requests (API-03)."""

    resource = "material_request"
    serializer_class = MrOut

    @extend_schema(request=MrIn, responses={201: MrOut})
    @idempotent
    def create(self, request, project_pk=None):
        project = Project.objects.filter(pk=project_pk).first()
        if not project:
            raise Http404
        d = self.authz.check(self.resource, "create_draft", entity_id=project.entity_id, project_id=project.pk)
        if not d.allowed:
            raise Http404  # conceal other projects
        s = MrIn(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        site = v.get("site")
        if site and site.project_id != project.pk:
            raise Forbidden("Site does not belong to project", code="WRONG_SITE")
        mr = services.create(request.user, project=project, site=site, need_by=v["need_by"], lines=v["lines"],
                             purpose=v.get("purpose", ""), notes=v.get("notes", ""),
                             client_draft_id=v.get("client_draft_id", ""))
        mr = MaterialRequest.objects.select_related("project", "site", "created_by").get(pk=mr.pk)
        return Response(MrOut(mr, context={"view": self, "request": request}).data, status=status.HTTP_201_CREATED)
