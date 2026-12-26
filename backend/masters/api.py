from rest_framework import serializers

from core.api.scoped import ScopedReadOnlyViewSet
from core.models import Project, Site
from projects.models import WbsNode

from .models import Item, Uom, UomConversion, Warehouse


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
        fields = ["id", "code", "name", "category", "baseUom", "units", "hsn_code", "is_active"]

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
