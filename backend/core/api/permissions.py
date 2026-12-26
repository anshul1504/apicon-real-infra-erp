"""Default API permission: signed in, and external parties (vendor / contractor / client logins) kept out of internal pick-lists.

`choices` endpoints return the people, machines, projects … a form needs. They are safe for staff, but an external login
must not read the company's user or employee directory through them. An external user reaches a `choices` endpoint only
when one of their roles has a grant on that view's resource; otherwise it is reported as not found."""
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated


class SignedInInternalLists(IsAuthenticated):
    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        u = request.user
        if getattr(u, 'party_id', None) and getattr(view, 'action', None) == 'choices':
            from iam.authz import Authz
            resource = getattr(view, 'resource', None)
            if not resource or not any(res == resource for (_r, res, _a) in Authz(u).grants):
                raise NotFound()
        return True
