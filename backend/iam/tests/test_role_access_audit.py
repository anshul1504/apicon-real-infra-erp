"""Role access audit: for every role template, the menu shows each module the role has register grants in, and every
register the role can see opens (no 403/500) while registers without a view grant stay hidden (404)."""
import pytest
from django.apps import apps

from core.models import LegalEntity, Project
from core.search_api import MODELS
from iam import catalogue, modules
from iam.models import Role, RoleAssignment, User

pytestmark = pytest.mark.django_db
APP = {"snags": "quality", "accounting": "accounts"}


def _module(resource):
    label = apps.get_model(MODELS[resource])._meta.app_label
    return APP.get(label, label)


def test_every_role_sees_the_modules_of_its_register_grants():
    gaps = {}
    for code, row in catalogue.ROLES.items():
        if code == "SUPER_ADMIN":
            continue
        visible = set(modules.for_roles([code]))
        for resource, (_scope, actions) in row[4].items():
            if "view" in actions and resource in MODELS and _module(resource) in modules.MODULES and _module(resource) not in visible:
                gaps.setdefault(code, set()).add(_module(resource))
    assert not gaps, gaps


def test_every_role_opens_its_registers_and_nothing_else(seeded, client_for):
    from rest_framework.test import APIClient
    entity = Project.objects.get(code="SKY").entity
    failures = []
    for code, row in catalogue.ROLES.items():
        if row[2]:  # external parties use their own portal / bound scope
            continue
        u = User.objects.create(username=f"audit.{code.lower()}", email=f"audit.{code.lower()}@example.test", org=entity.org)
        RoleAssignment.objects.create(user=u, role=Role.objects.get(code=code), org=entity.org, entity=entity, all_projects=True)
        c = APIClient(); c.force_authenticate(u)
        views = {r for r, (_s, a) in row[4].items() if "view" in a} if code != "SUPER_ADMIN" else set(MODELS)
        for resource in MODELS:
            status = c.get(f"/api/v1/mobile/registers/{resource}?limit=1").status_code
            allowed = resource in views or resource == "it_ticket"
            if (allowed and status != 200) or (not allowed and status != 404):
                failures.append((code, resource, status))
        me = c.get("/api/v1/me")
        if me.status_code != 200:
            failures.append((code, "/me", me.status_code))
    assert not failures, failures[:40]
