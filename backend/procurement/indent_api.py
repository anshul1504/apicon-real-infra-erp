"""PR-02 Indent API."""
from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import AuditEvent, Project, Site
from core.services import Forbidden
from workflow import engine

from . import indents as svc
from .models import Indent, MaterialRequestLine


DECIDED = {"workflow.approve": "Approved", "workflow.reject": "Rejected", "workflow.return": "Returned",
           "indent.auto_from_request": "Approved", "indent.cancel": "Cancelled"}


def decided_by(o):
    """Who last approved / rejected / returned / cancelled the indent — the request approver for auto-made indents."""
    e = (AuditEvent.objects.filter(object_type=o._meta.label_lower, object_id=str(o.pk), action__in=list(DECIDED))
         .exclude(actor=None).select_related("actor").order_by("-at").first())
    if not e:
        return None
    return {"action": DECIDED[e.action], "by": e.actor.get_full_name() or e.actor.username, "at": e.at.isoformat(),
            "auto": e.action == "indent.auto_from_request"}


def raised_by(o):
    """Who raised the material requests behind this indent (site requesters)."""
    names = {}
    for ln in o.lines.all():
        for a in ln.allocations.all():
            u = a.mr_line.request.created_by
            names[u.pk] = u.get_full_name() or u.username
    return sorted(names.values())


def buyer_label(o):
    """Indents made automatically on request approval have no buyer yet — show that, not the approver's name."""
    if (o.notes or "").startswith("From ") and o.notes.endswith("(approved request)"):
        return "Auto · from approved request"
    return o.created_by.get_full_name() or o.created_by.username


class AllocIn(serializers.Serializer):
    mrLineId = serializers.PrimaryKeyRelatedField(queryset=MaterialRequestLine.objects.all(), source="mr_line")
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)
    remarks = serializers.CharField(max_length=200, required=False, allow_blank=True)


class IndentIn(serializers.Serializer):
    siteId = serializers.PrimaryKeyRelatedField(queryset=Site.objects.all(), source="site", required=False, allow_null=True)
    requiredBy = serializers.DateField(source="required_by")
    budgetCode = serializers.CharField(max_length=60, required=False, allow_blank=True, source="budget_code")
    notes = serializers.CharField(required=False, allow_blank=True)
    allocations = AllocIn(many=True)


class IndentPatch(IndentIn):
    expectedVersion = serializers.IntegerField()
    requiredBy = serializers.DateField(source="required_by", required=False)
    allocations = AllocIn(many=True, required=False)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["submit", "approve", "return", "reject", "cancel"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


def _q(v):
    return f"{v.normalize():f}" if v is not None else "0"


def demand_row(ln):
    r = ln.request
    return {"mrLineId": str(ln.pk), "mrId": str(r.pk), "documentNo": r.document_no, "lineNo": ln.line_no,
            "item": {"id": str(ln.item_id), "code": ln.item.code, "name": ln.item.name}, "uom": ln.uom.code,
            "wbs": "" if ln.wbs.code == "GEN" else f"{ln.wbs.code} {ln.wbs.name}", "site": r.site.name if r.site_id else "", "siteId": str(r.site_id or ""),
            "needBy": r.need_by.isoformat(), "approved": _q(ln.approved_qty), "indented": _q(ln.indented_qty),
            "toProcure": _q(ln.to_procure), "open": _q(ln.open_to_indent), "spec": svc.mr_spec(ln), "usage": ln.usage}


class IndentOut(serializers.ModelSerializer):
    entityId = serializers.UUIDField(source="entity_id")
    documentNo = serializers.CharField(source="document_no")
    requiredBy = serializers.DateField(source="required_by")
    budgetCode = serializers.CharField(source="budget_code")
    project = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    lines = serializers.SerializerMethodField()
    totals = serializers.SerializerMethodField()
    createdBy = serializers.SerializerMethodField()
    createdAt = serializers.DateTimeField(source="created_at")
    decision = serializers.SerializerMethodField()
    raisedBy = serializers.SerializerMethodField()
    permittedTransitions = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = Indent
        fields = ["id", "entityId", "documentNo", "status", "version", "requiredBy", "budgetCode", "notes", "project",
                  "site", "lines", "totals", "createdBy", "createdAt", "decision", "raisedBy", "permittedTransitions", "permissions"]

    def get_decision(self, o):
        return decided_by(o) if o.status in ("approved", "rejected", "returned", "cancelled", "closed") else None

    def get_raisedBy(self, o):
        return raised_by(o)

    def get_project(self, o):
        return {"id": str(o.project_id), "code": o.project.code, "name": o.project.name}

    def get_site(self, o):
        return {"id": str(o.site_id), "code": o.site.code, "name": o.site.name} if o.site_id else None

    def get_lines(self, o):
        out = []
        for ln in o.lines.all():
            out.append({"id": str(ln.pk), "lineNo": ln.line_no, "item": {"id": str(ln.item_id), "code": ln.item.code, "name": ln.item.name},
                        "uom": ln.uom.code, "qty": _q(ln.qty), "sourced": _q(ln.sourced_qty), "toSource": _q(ln.to_source),
                        "remarks": ln.remarks, "spec": ln.spec,
                        "allocations": [{"mrLineId": str(a.mr_line_id), "mrId": str(a.mr_line.request_id),
                                         "documentNo": a.mr_line.request.document_no, "mrLineNo": a.mr_line.line_no,
                                         "wbs": "" if a.mr_line.wbs.code == "GEN" else f"{a.mr_line.wbs.code} {a.mr_line.wbs.name}",
                                         "site": a.mr_line.request.site.name if a.mr_line.request.site_id else "",
                                         "needBy": a.mr_line.request.need_by.isoformat(), "qty": _q(a.qty),
                                         "requestApproved": _q(a.mr_line.approved_qty),
                                         "requestIndented": _q(a.mr_line.indented_qty),
                                         "requestOpen": _q(a.mr_line.open_to_indent)} for a in ln.allocations.all()]})
        return out

    def get_totals(self, o):
        lines = list(o.lines.all())
        return {"lines": len(lines), "requests": len({a.mr_line.request_id for ln in lines for a in ln.allocations.all()}),
                "sourced": sum(1 for ln in lines if ln.sourced_qty > 0)}

    def get_createdBy(self, o):
        return buyer_label(o)

    def get_permittedTransitions(self, o):
        v = self.context["view"]
        return svc.permitted_transitions(v.request.user, o, v.authz)

    def get_permissions(self, o):
        v = self.context["view"]
        return {"edit": o.status in svc.EDITABLE and v.authz.can(o.RESOURCE, "edit_draft", o).allowed}


class IndentListOut(serializers.ModelSerializer):
    documentNo = serializers.CharField(source="document_no")
    requiredBy = serializers.DateField(source="required_by")
    site = serializers.CharField(source="site.name", default="")
    items = serializers.SerializerMethodField()
    requests = serializers.SerializerMethodField()
    createdBy = serializers.SerializerMethodField()
    decision = serializers.SerializerMethodField()
    raisedBy = serializers.SerializerMethodField()
    sourcing = serializers.SerializerMethodField()

    class Meta:
        model = Indent
        fields = ["id", "documentNo", "status", "requiredBy", "site", "items", "requests", "createdBy", "decision", "raisedBy", "sourcing"]

    def get_sourcing(self, o):
        """How far purchase has gone: lines still to send for quotation vs lines already sourced."""
        lines = list(o.lines.all())
        return {"lines": len(lines), "toSource": sum(1 for ln in lines if ln.to_source > 0),
                "sourced": sum(1 for ln in lines if ln.sourced_qty > 0)}

    def get_raisedBy(self, o):
        return raised_by(o)

    def get_items(self, o):
        return [f"{ln.item.name} × {ln.qty.normalize():f} {ln.uom.code}" for ln in o.lines.all()]

    def get_decision(self, o):
        return decided_by(o) if o.status in ("approved", "rejected", "returned", "cancelled", "closed") else None

    def get_requests(self, o):
        return sorted({a.mr_line.request.document_no for ln in o.lines.all() for a in ln.allocations.all()})

    def get_createdBy(self, o):
        return buyer_label(o)


PREFETCH = ("lines__item", "lines__uom", "lines__allocations__mr_line__request__site", "lines__allocations__mr_line__request__created_by", "lines__allocations__mr_line__wbs")


class IndentViewSet(ScopedViewSetMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    resource = "indent"
    serializer_class = IndentListOut

    def base(self):
        return Indent.objects.select_related("project", "site", "created_by").prefetch_related(*PREFETCH)

    def get_queryset(self):
        qs = self.scope_filter(self.base())
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    def _get(self, pk):
        return self.get_object_or_404(self.base(), pk)

    def _out(self, ind, code=200):
        return Response(IndentOut(self._get(ind.pk), context={"view": self, "request": self.request}).data, status=code)

    def retrieve(self, request, pk=None):
        return self._out(self._get(pk))

    @extend_schema(request=IndentPatch, responses=IndentOut)
    def partial_update(self, request, pk=None):
        ind = self._get(pk)
        if not self.authz.can(ind.RESOURCE, "edit_draft", ind).allowed:
            raise Forbidden("Not allowed to edit indents")
        s = IndentPatch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if d.get("site") and d["site"].project_id != ind.project_id:
            raise Forbidden("Site does not belong to project", code="WRONG_SITE")
        ind = svc.update(request.user, ind, d.pop("expectedVersion"), **d)
        return self._out(ind)

    @extend_schema(request=TransitionIn, responses=IndentOut)
    @action(detail=True, methods=["post"])
    def transitions(self, request, pk=None):
        ind = self._get(pk)
        s = TransitionIn(data=request.data)
        s.is_valid(raise_exception=True)
        act = s.validated_data["action"]
        if act in ("submit", "cancel") and not self.authz.can(ind.RESOURCE, "submit", ind).allowed:
            raise Forbidden("Not allowed")
        ind = svc.transition(request.user, ind, act, s.validated_data["expectedVersion"], s.validated_data.get("note", ""),
                             authz=self.authz)
        return self._out(ind)

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        ind = self._get(pk)
        events = AuditEvent.objects.filter(object_type=ind._meta.label_lower, object_id=str(ind.pk)).order_by("at")
        return Response({"approvals": engine.history(ind), "audit": [
            {"at": e.at, "action": e.action, "actor": (e.actor.get_full_name() or e.actor.username) if e.actor else None,
             "role": e.effective_role, "reason": e.reason} for e in events]})


class ProjectIndents(ScopedViewSetMixin, viewsets.GenericViewSet):
    """GET /projects/{id}/indent-demand (buyer queue) and POST /projects/{id}/indents."""

    resource = "indent"

    def _project(self, project_pk, action_):
        project = Project.objects.filter(pk=project_pk).first()
        if not project or not self.authz.check(self.resource, action_, entity_id=project.entity_id, project_id=project.pk).allowed:
            raise Http404
        return project

    @extend_schema(responses=serializers.DictField())
    def demand(self, request, project_pk=None):
        project = self._project(project_pk, "create_draft")
        site = Site.objects.filter(pk=request.query_params.get("site"), project=project).first() if request.query_params.get("site") else None
        return Response({"items": [demand_row(ln) for ln in svc.open_demand(project, site)]})

    @extend_schema(request=IndentIn, responses={201: IndentOut})
    @idempotent
    def create(self, request, project_pk=None):
        project = self._project(project_pk, "create_draft")
        s = IndentIn(data=request.data)
        s.is_valid(raise_exception=True)
        v = s.validated_data
        if v.get("site") and v["site"].project_id != project.pk:
            raise Forbidden("Site does not belong to project", code="WRONG_SITE")
        ind = svc.create(request.user, project=project, site=v.get("site"), required_by=v["required_by"],
                         allocations=v["allocations"], budget_code=v.get("budget_code", ""), notes=v.get("notes", ""))
        ind = Indent.objects.select_related("project", "site", "created_by").prefetch_related(*PREFETCH).get(pk=ind.pk)
        return Response(IndentOut(ind, context={"view": self, "request": request}).data, status=status.HTTP_201_CREATED)
