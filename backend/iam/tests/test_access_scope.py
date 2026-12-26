"""ORG-09: an admin gives one person the same roles in several companies at once — all projects in one company, picked
projects and sites in another; re-saving updates in place (no duplicates); non-admins and self-changes are refused."""
import pytest

from core.models import LegalEntity, Project, Site
from iam.models import RoleAssignment, User

pytestmark = pytest.mark.django_db


def test_multi_company_project_site_access(seeded, client_for):
    admin = client_for("superadmin")
    u = User.objects.get(username="eng.met")
    org = u.org_id
    ents = list(LegalEntity.objects.filter(org_id=org, is_active=True).order_by("code")[:2])
    assert len(ents) == 2
    p2 = Project.objects.filter(entity=ents[1]).exclude(status="closed").first() or Project.objects.filter(entity=ents[1]).first()
    site = Site.objects.filter(project=p2).first() if p2 else None
    g = admin.get(f"/api/v1/access/users/{u.pk}/scope")
    assert g.status_code == 200 and {e["id"] for e in g.data["entities"]} >= {str(e.pk) for e in ents}
    second = {"entityId": str(ents[1].pk), "allProjects": False, "projectIds": [str(p2.pk)], "siteIds": [str(site.pk)] if site else []} if p2 else {"entityId": str(ents[1].pk), "allProjects": True}
    body = {"roles": ["SITE_ENGINEER", "STORE_KEEPER"], "scopes": [{"entityId": str(ents[0].pk), "allProjects": True}, second]}
    r = admin.post(f"/api/v1/access/users/{u.pk}/scope", body, format="json")
    assert r.status_code == 200, r.data
    assert len(r.data["saved"]) == 4
    a1 = RoleAssignment.objects.get(RoleAssignment.active_q(), user=u, role_id="STORE_KEEPER", entity=ents[0])
    assert a1.all_projects
    if p2:
        a2 = RoleAssignment.objects.get(RoleAssignment.active_q(), user=u, role_id="STORE_KEEPER", entity=ents[1])
        assert not a2.all_projects and list(a2.projects.all()) == [p2]
        if site:
            assert list(a2.sites.all()) == [site]
    # re-save widens company 2 to all projects: same rows updated, no duplicates
    body["scopes"][1] = {"entityId": str(ents[1].pk), "allProjects": True}
    before = RoleAssignment.objects.filter(user=u, is_revoked=False).count()
    assert admin.post(f"/api/v1/access/users/{u.pk}/scope", body, format="json").status_code == 200
    assert RoleAssignment.objects.filter(user=u, is_revoked=False).count() == before
    assert RoleAssignment.objects.get(RoleAssignment.active_q(), user=u, role_id="STORE_KEEPER", entity=ents[1]).all_projects
    # project from another company is refused; picked nothing without All projects is refused
    if p2:
        bad = {"roles": ["SITE_ENGINEER"], "scopes": [{"entityId": str(ents[0].pk), "allProjects": False, "projectIds": [str(p2.pk)]}]}
        assert admin.post(f"/api/v1/access/users/{u.pk}/scope", bad, format="json").status_code == 422
    assert admin.post(f"/api/v1/access/users/{u.pk}/scope", {"roles": ["SITE_ENGINEER"], "scopes": [{"entityId": str(ents[0].pk), "allProjects": False}]}, format="json").status_code == 422
    # only admins; never yourself
    assert client_for("pm.sky").get(f"/api/v1/access/users/{u.pk}/scope").status_code == 403
    me = User.objects.get(username="superadmin")
    assert admin.post(f"/api/v1/access/users/{me.pk}/scope", body, format="json").status_code == 403
