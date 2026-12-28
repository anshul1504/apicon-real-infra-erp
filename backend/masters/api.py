import re

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from core.services import DomainError, Forbidden, audit

from core.api.scoped import ScopedReadOnlyViewSet
from core.models import Project, Site
from projects.models import WbsNode

from .models import Item, ItemCategory, Uom, UomConversion, Warehouse


class UomSerializer(serializers.ModelSerializer):
    class Meta:
        model = Uom
        fields = ["id", "code", "name", "decimals"]


class ItemSerializer(serializers.ModelSerializer):
    baseUom = UomSerializer(source="base_uom")
    category = serializers.CharField(source="category.name", default=None)
    units = serializers.SerializerMethodField()

    class Meta:
        model = Item
        fields = ["id", "code", "name", "category", "baseUom", "units", "hsn_code", "is_active", "approval", "requestedBy"]

    requestedBy = serializers.SerializerMethodField()

    def get_requestedBy(self, obj):
        return str(obj.requested_by_id) if obj.requested_by_id else None

    def get_units(self, obj):
        """Units this item can be requested in: base (factor 1) + active conversions to the base unit."""
        c = self.context.setdefault("_conv", None)
        if c is None:
            c = {"item": {}, "global": {}}
            for cv in UomConversion.objects.filter(from_uom__org_id=obj.org_id, is_active=True).select_related("from_uom"):
                key = ("item", cv.item_id) if cv.item_id else ("global", cv.to_uom_id)
                c[key[0]].setdefault(key[1], {}).setdefault(cv.from_uom_id, cv)
            self.context["_conv"] = c
        out = {obj.base_uom_id: {"id": str(obj.base_uom_id), "code": obj.base_uom.code, "factor": "1"}}
        for src in (c["item"].get(obj.pk, {}), c["global"].get(obj.base_uom_id, {})):
            for uid, cv in src.items():
                out.setdefault(uid, {"id": str(uid), "code": cv.from_uom.code, "factor": f"{cv.factor.normalize():f}"})
        return list(out.values())


class WarehouseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Warehouse
        fields = ["id", "code", "name", "project", "site", "status"]


class WbsSerializer(serializers.ModelSerializer):
    class Meta:
        model = WbsNode
        fields = ["id", "code", "name", "parent", "project", "uom", "quantity", "is_active"]


class ProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ["id", "code", "name", "entity", "client_name", "status", "timezone", "start_date", "end_date"]


class SiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Site
        fields = ["id", "code", "name", "project", "address", "is_active"]


def _org_scoped(model, resource):
    """Org-wide masters: visible when the user holds a view grant in any entity of the org."""

    class V(ScopedReadOnlyViewSet):
        pagination_class = None

        def get_queryset(self):
            if not self.authz.check(resource, "view", entity_id=self._any_entity()).allowed:
                return model.objects.none()
            qs = model.objects.filter(org=self.request.user.org)
            q = self.request.query_params.get("q")
            if q and hasattr(model, "name"):
                qs = qs.filter(name__icontains=q) | qs.filter(code__icontains=q)
            return qs.order_by("code")

        def _any_entity(self):
            for g in self.authz.grantables:
                if (g.role, resource, "view") in self.authz.grants:
                    return g.entity_id
            return None

    V.resource = resource
    return V


class ItemViewSet(_org_scoped(Item, "item")):
    serializer_class = ItemSerializer

    def get_queryset(self):  # speed: unit and category in the same query (was 2 queries per item → 2 s for 1,100 items)
        return super().get_queryset().select_related("base_uom", "category")

    @action(detail=False, methods=["post"], url_path="quick")
    def quick(self, request):
        """Ask for a missing item while raising a material request. It is NOT added to the catalogue: it waits as a pending
        item (code NEW-00001…) that only the requester can use, until stores approve it in Item master → New item requests.
        A same-name catalogue or pending item is returned instead of a duplicate."""
        g = self.authz.grants
        if not (self.authz.has_any_role("SUPER_ADMIN") or any(r == "item" and a in ("create", "administer") for (_ro, r, a) in g)
                or any(r == "material_request" and a == "create_draft" for (_ro, r, a) in g)):
            raise Forbidden("You cannot add items.")
        org = request.user.org_id
        name = re.sub(r"\s+", " ", str(request.data.get("name", ""))).strip()[:200]
        errs = {}
        if len(name) < 2: errs["name"] = ["Enter the item name"]
        uom = Uom.objects.filter(org_id=org, id=request.data.get("uomId"), is_active=True).first() if request.data.get("uomId") else None
        if not uom: errs["uomId"] = ["Choose the unit"]
        cat = None
        if request.data.get("category"):
            cat = ItemCategory.objects.filter(org_id=org, name__iexact=str(request.data["category"]).strip()).first()
        if errs: raise DomainError("Check the item", field_errors=errs)
        same = Item.objects.filter(org_id=org, name__iexact=name).exclude(approval="rejected").select_related("base_uom", "category").first()
        if same and same.approval == "pending" and same.requested_by_id != request.user.pk:
            raise DomainError(f"{same.name} is already asked for and waits for stores approval.")
        if same:
            return Response({**ItemSerializer(same, context={"request": request}).data, "existing": True})
        with transaction.atomic():
            last = (Item.objects.select_for_update().filter(org_id=org, code__regex=r"^NEW-[0-9]+$")
                    .values_list("code", flat=True))
            n = max([int(c[4:]) for c in last] or [0]) + 1
            it = Item.objects.create(org_id=org, code=f"NEW-{n:05d}", name=name, base_uom=uom, category=cat, is_active=False,
                                     approval="pending", requested_by=request.user, request_note=str(request.data.get("note", ""))[:300])
            audit("item.requested", it, actor=request.user, data={"name": name, "uom": uom.code})
            notify_item_approvers(it, request.user)
        return Response({**ItemSerializer(it, context={"request": request}).data, "existing": False}, status=201)


ITEM_APPROVER_ROLES = ("STORE_KEEPER", "PROCUREMENT_BUYER", "STORE_CHECKER", "PROCUREMENT_APPROVER", "ORG_ADMIN")


def notify_item_approvers(it, requester):
    """Stores / procurement people who keep the item master get a bell notice for the new item request."""
    from iam.models import RoleAssignment
    from notify.services import _add
    users = {ra.user for ra in RoleAssignment.objects.filter(RoleAssignment.active_q(), org_id=it.org_id, role_id__in=ITEM_APPROVER_ROLES, user__is_active=True)
             .select_related("user") if ra.user_id != requester.pk}
    who = requester.get_full_name() or requester.username
    for u in users:
        _add(u, f"item-req:{it.pk}:{u.pk}", "approval", f"New item request — {it.name}", f"{who} asked for {it.name} ({it.base_uom.code}). Approve or reject it.",
             "/procurement/items?tab=requests", "warning")


class UomViewSet(_org_scoped(Uom, "uom")):
    serializer_class = UomSerializer


class WarehouseViewSet(ScopedReadOnlyViewSet):
    resource = "warehouse"
    model_qs = Warehouse.objects
    serializer_class = WarehouseSerializer
    owner_field = None


class ProjectViewSet(ScopedReadOnlyViewSet):
    resource = "project"
    model_qs = Project.objects
    serializer_class = ProjectSerializer
    project_field = "id"
    site_field = None
    owner_field = None


class SiteViewSet(ScopedReadOnlyViewSet):
    resource = "site"
    model_qs = Site.objects
    serializer_class = SiteSerializer
    entity_field = "project__entity_id"
    site_field = "id"
    owner_field = None


class WbsViewSet(ScopedReadOnlyViewSet):
    resource = "wbs"
    model_qs = WbsNode.objects
    serializer_class = WbsSerializer
    entity_field = "project__entity_id"
    site_field = None
    owner_field = None
    pagination_class = None
