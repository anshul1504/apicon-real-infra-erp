"""RBAC resolver (RBAC-02). One resolver for API calls, reports, exports and attachments.

Order: entity match → record/assignment visibility → role action grant → workflow stage (workflow app)
→ authority threshold & separation of duties → field masking.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from core.models import Project, Site

from .models import Delegation, RoleAssignment, RoleGrant
from .scope_contracts import record_anchors


@dataclass
class Grantable:
    role: str
    entity_id: object
    all_projects: bool
    project_ids: set
    site_ids: set
    amount_ceiling: Decimal | None
    delegated_from: object = None  # original user id when acting under delegation


@dataclass
class Decision:
    allowed: bool
    role: str = ""
    reason: str = ""
    delegated_from: object = None
    masked_fields: set = field(default_factory=set)


class Authz:
    def __init__(self, user, on=None):
        self.user = user
        self.on = on or timezone.localdate()
        self._grantables = None
        self._grants = None

    # ---- loading -------------------------------------------------------------------------
    @property
    def grantables(self) -> list[Grantable]:
        if self._grantables is None:
            out = []
            qs = (RoleAssignment.objects.filter(user=self.user, entity__is_active=True).filter(RoleAssignment.active_q(self.on))
                  .prefetch_related("projects", "sites"))
            for a in qs:
                out.append(self._from_assignment(a))
            dqs = (Delegation.objects.filter(delegate=self.user, is_revoked=False, assignment__user__is_active=True, assignment__entity__is_active=True, valid_from__lte=self.on, valid_to__gte=self.on)
                   .select_related("assignment").prefetch_related("assignment__projects", "assignment__sites"))
            for d in dqs:
                a = d.assignment
                if not RoleAssignment.objects.filter(pk=a.pk).filter(RoleAssignment.active_q(self.on)).exists():
                    continue
                g = self._from_assignment(a)
                g.delegated_from = d.original_id
                if d.amount_ceiling is not None:
                    g.amount_ceiling = min(d.amount_ceiling, g.amount_ceiling or d.amount_ceiling)
                out.append(g)
            self._grantables = out
        return self._grantables

    @staticmethod
    def _from_assignment(a):
        return Grantable(role=a.role_id, entity_id=a.entity_id, all_projects=a.all_projects,
                         project_ids={p.pk for p in a.projects.all()}, site_ids={s.pk for s in a.sites.all()},
                         amount_ceiling=a.amount_ceiling)

    @property
    def grants(self) -> dict:
        """{(role, resource, action): RoleGrant}"""
        if self._grants is None:
            roles = {g.role for g in self.grantables}
            self._grants = {(g.role_id, g.resource, g.action): g for g in RoleGrant.objects.filter(role_id__in=roles)}
            # ⭐ designation module limit: grants of modules outside the person's job are dropped (menu and API agree)
            from . import job_profiles as jp
            blocked = jp.blocked_resource_groups(jp.allowed_modules(self.user, roles)) if getattr(self.user, 'is_authenticated', False) and getattr(self.user, 'pk', None) else set()
            if blocked:
                self._grants = {k: v for k, v in self._grants.items() if jp.module_of(k[1]) not in blocked}
        return self._grants

    # ---- checks ---------------------------------------------------------------------------
    def _covers(self, g: Grantable, grant: RoleGrant, entity_id, project_id, site_id, owner_id) -> bool:
        if str(g.entity_id) != str(entity_id):
            return False
        if grant.scope == RoleGrant.Scope.ENTITY:
            return True
        if grant.scope == RoleGrant.Scope.OWN:
            return owner_id is not None and str(owner_id) == str(self.user.pk)
        if grant.scope == RoleGrant.Scope.PROJECT:
            if project_id is None:
                return True  # entity-level record within the entity
            if not (g.all_projects or project_id in g.project_ids or str(project_id) in {str(p) for p in g.project_ids}):
                return False
            if site_id and g.site_ids and str(site_id) not in {str(s) for s in g.site_ids}:
                return False
            return True
        return False  # SELF / PARTY are resolved by the owning module

    def check(self, resource, action, *, entity_id, project_id=None, site_id=None, owner_id=None, amount=None,
              roles=None) -> Decision:
        """Is the user allowed `action` on a record with this scope? `roles` limits to stage roles."""
        best = None
        for g in self.grantables:
            if roles and g.role not in roles:
                continue
            grant = self.grants.get((g.role, resource, action))
            if not grant or not self._covers(g, grant, entity_id, project_id, site_id, owner_id):
                continue
            if amount is not None and g.amount_ceiling is not None and Decimal(amount) > g.amount_ceiling:
                best = best or Decision(False, g.role, "OVER_THRESHOLD")
                continue
            return Decision(True, g.role, delegated_from=g.delegated_from,
                            masked_fields=self.masked_fields(resource))
        return best or Decision(False, reason="NO_GRANT")

    def can(self, resource, action, obj, amount=None, roles=None) -> Decision:
        from .contract_parties import RESOURCES,READ,party_q
        if self.user.party_id and resource in RESOURCES:
            if action not in READ or not obj.pk or not type(obj).objects.filter(pk=obj.pk).filter(party_q(self.user,resource)).exists():
                return Decision(False,reason='NOT_SHARED_WITH_PARTY')
            for g in self.grantables:
                if roles and g.role not in roles:continue
                grant=self.grants.get((g.role,resource,action))
                if not grant or grant.scope!=RoleGrant.Scope.PARTY or str(g.entity_id)!=str(obj.entity_id):continue
                if g.project_ids and not g.all_projects and str(obj.project_id) not in {str(p) for p in g.project_ids}:continue
                if getattr(obj,'site_id',None) and g.site_ids and str(obj.site_id) not in {str(s) for s in g.site_ids}:continue
                return Decision(True,g.role,delegated_from=g.delegated_from,masked_fields=self.masked_fields(resource))
            return Decision(False,reason='NO_GRANT')
        best = None
        for project_field, site_field in record_anchors(resource, action):
            if resource in {'material_transfer', 'transfer_receipt', 'transfer_discrepancy'} and not hasattr(obj, project_field):
                continue
            decision = self.check(resource, action, entity_id=obj.entity_id, project_id=getattr(obj, project_field, None),
                                  site_id=getattr(obj, site_field, None), owner_id=getattr(obj, 'created_by_id', None),
                                  amount=amount, roles=roles)
            if decision.allowed:
                return decision
            if best is None or decision.reason == 'OVER_THRESHOLD':
                best = decision
        return best or Decision(False, reason='NO_GRANT')

    def scope_q(self, resource, action="view", *, entity_field="entity_id", project_field="project_id",
                site_field="site_id", owner_field="created_by_id") -> Q:
        """Queryset filter for list/report/export. Empty Q() never returned for no-grant: returns impossible."""
        q = Q(pk__in=[])
        anchors = record_anchors(resource, action) if (project_field, site_field) == ('project_id', 'site_id') else ((project_field, site_field),)
        for anchor_project, anchor_site in anchors:
            for g in self.grantables:
                grant = self.grants.get((g.role, resource, action))
                if not grant:
                    continue
                from .contract_parties import RESOURCES
                if self.user.party_id and resource in RESOURCES and grant.scope!=RoleGrant.Scope.PARTY:continue
                part = Q(**{entity_field: g.entity_id})
                if grant.scope == RoleGrant.Scope.PARTY:
                    from .contract_parties import RESOURCES,READ,party_q
                    if resource not in RESOURCES or action not in READ or not self.user.party_id:continue
                    part &= party_q(self.user,resource)
                    if g.project_ids and not g.all_projects and anchor_project:part &= Q(**{f'{anchor_project}__in':g.project_ids})
                    if g.site_ids and anchor_site:part &= Q(**{f'{anchor_site}__in':g.site_ids}) | Q(**{f'{anchor_site}__isnull':True})
                elif grant.scope == RoleGrant.Scope.OWN:
                    part &= Q(**{owner_field: self.user.pk})
                elif grant.scope == RoleGrant.Scope.PROJECT and anchor_project:
                    if not g.all_projects:
                        proj = Q(**{f'{anchor_project}__in': g.project_ids}) | Q(**{f'{anchor_project}__isnull': True})
                        part &= proj
                    if g.site_ids and anchor_site:
                        part &= Q(**{f'{anchor_site}__in': g.site_ids}) | Q(**{f'{anchor_site}__isnull': True})
                elif grant.scope not in (RoleGrant.Scope.ENTITY, RoleGrant.Scope.PROJECT):
                    continue
                q |= part
        from .contract_parties import RESOURCES,READ,party_q
        if self.user.party_id and resource in RESOURCES:
            return q & party_q(self.user,resource) if action in READ else Q(pk__in=[])
        return q

    def masked_fields(self, resource) -> set:
        """A field stays masked only if every granting role masks it."""
        sets = [set(gr.masked_fields) for (role, res, act), gr in self.grants.items() if res == resource and act == "view"]
        return set.intersection(*sets) if sets else set()

    def roles(self) -> set:
        return {g.role for g in self.grantables}

    def has_any_role(self, *codes) -> bool:
        return bool(self.roles() & set(codes))

    # ---- contexts (GET /contexts) ---------------------------------------------------------
    def contexts(self):
        entities = {}
        for g in self.grantables:
            entities.setdefault(g.entity_id, {"all": False, "projects": set(), "sites": set()})
            e = entities[g.entity_id]
            e["all"] |= g.all_projects
            e["projects"] |= g.project_ids
            e["sites"] |= g.site_ids
        result = []
        for entity_id, e in entities.items():
            pq = Project.objects.filter(entity_id=entity_id).exclude(status=Project.Status.CLOSED)
            if not e["all"]:
                pq = pq.filter(pk__in=e["projects"])
            projects = []
            for p in pq.select_related("entity").order_by("code"):
                sq = Site.objects.filter(project=p, is_active=True)
                relevant = [g for g in self.grantables if str(g.entity_id)==str(entity_id) and (g.all_projects or p.pk in g.project_ids)]
                if not any(not g.site_ids for g in relevant):
                    sq = sq.filter(pk__in=set().union(*(g.site_ids for g in relevant)))
                projects.append({"id": str(p.pk), "code": p.code, "name": p.name,
                                 "sites": [{"id": str(s.pk), "code": s.code, "name": s.name} for s in sq.order_by("code")]})
            ent = pq.model._meta.get_field("entity").related_model.objects.get(pk=entity_id)
            result.append({"id": str(entity_id), "code": ent.code, "name": ent.name, "projects": projects})
        return result
