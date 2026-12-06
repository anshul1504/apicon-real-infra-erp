from functools import cached_property

from django.http import Http404
from rest_framework import viewsets

from iam.authz import Authz


class ScopedViewSetMixin:
    """Every query is narrowed by the RBAC resolver; out-of-scope records are concealed as 404 (ORG-04)."""

    resource = ""
    entity_field = "entity_id"
    project_field = "project_id"
    site_field = "site_id"
    owner_field = "created_by_id"

    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def scope_filter(self, qs, action="view"):
        qs = qs.filter(self.authz.scope_q(self.resource, action, entity_field=self.entity_field,
                                          project_field=self.project_field, site_field=self.site_field,
                                          owner_field=self.owner_field))
        p = self.request.query_params
        if p.get("entity"):
            qs = qs.filter(**{self.entity_field: p["entity"]})
        if p.get("project") and self.project_field:
            qs = qs.filter(**{self.project_field: p["project"]})
        return qs

    def get_object_or_404(self, qs, pk):
        obj = self.scope_filter(qs).filter(pk=pk).first()
        if not obj:
            raise Http404
        return obj


class ScopedReadOnlyViewSet(ScopedViewSetMixin, viewsets.ReadOnlyModelViewSet):
    model_qs = None

    def get_queryset(self):
        return self.scope_filter(self.model_qs.all())
