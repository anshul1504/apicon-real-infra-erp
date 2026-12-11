from django.conf import settings
from django.http import HttpResponseRedirect
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from core.services import DomainError
from iam.authz import Authz

from .models import QrActionRoute, QrAlias, QrScanEvent


def _alias(code):
    return QrAlias.objects.select_related("org", "site", "site__project").filter(code=code).first()


def qr_redirect(request, code):
    """Printed URL /q/{code}: browsers go to the web app; Android App Links intercept the same URL."""
    return HttpResponseRedirect(f"{settings.WEB_APP_URL}/q/{code}")


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([AnonRateThrottle])
def landing(request, code):
    """Anonymous landing: sign-in, app/web entry, generic support. No business data (QR-02)."""
    a = _alias(code)
    ok = bool(a and a.active and not a.revoked_at)
    QrScanEvent.objects.create(alias=a if a else None, outcome="landing" if ok else "unknown",
                               user=request.user if request.user.is_authenticated else None,
                               client=request.headers.get("X-Client", "web"))
    if not ok:
        return Response({"valid": False, "message": "This QR code is not active. Please use the site picker."})
    import hashlib, secrets
    from datetime import timedelta
    from django.utils import timezone
    from .models import QrResume
    token = secrets.token_urlsafe(32)
    QrResume.objects.filter(expires_at__lte=timezone.now()).delete()
    QrResume.objects.create(token_hash=hashlib.sha256(token.encode()).hexdigest(), alias=a, expires_at=timezone.now()+timedelta(minutes=10))
    return Response({"resumeToken":token, "valid": True, "orgName": a.org.name, "siteBound": bool(a.site_id),
                     "support": "Contact your site administrator for access."})


@api_view(["GET"])
def actions(request, code):
    """GET /qr/{code}/actions after login: contexts + role shortcuts filtered by grants (QR-04)."""
    a = _alias(code)
    if not a or not a.active or a.revoked_at or a.org_id != request.user.org_id:
        QrScanEvent.objects.create(alias=a, user=request.user, outcome="revoked" if a else "unknown")
        raise DomainError("QR code is not valid for your organisation", code="QR_INVALID", status=404)
    authz = Authz(request.user)
    ctx = authz.contexts()
    if a.site_id:  # site-bound code narrows the context
        for e in ctx:
            e["projects"] = [dict(p, sites=[s for s in p["sites"] if s["id"] == str(a.site_id)])
                             for p in e["projects"] if any(s["id"] == str(a.site_id) for s in p["sites"])]
        ctx = [e for e in ctx if e["projects"]]
    selected = request.query_params.get('site')
    if selected:
        site_entities = [(e,p,s) for e in ctx for p in e['projects'] for s in p['sites'] if s['id']==selected]
        if not site_entities: raise DomainError('Choose an authorised site.', code='SITE_NOT_ALLOWED', status=404)
    allowed = []
    for r in QrActionRoute.objects.filter(enabled=True).order_by("sort"):
        if selected:
            e,p,site = site_entities[0]
            permitted=authz.check(r.resource,r.action,entity_id=e['id'],project_id=p['id'],site_id=site['id']).allowed
        else:
            permitted=any((g.role,r.resource,r.action) in authz.grants for g in authz.grantables)
        if not permitted:  # self-service actions (e.g. attendance check-in) are re-checked by the owning module
            permitted=any(getattr(authz.grants.get((g.role,r.resource,r.action)),'scope',None)=='self' for g in authz.grantables)
        if permitted:
            if not r.web_route.startswith('/') or r.web_route.startswith('//') or '\\' in r.web_route: continue
            allowed.append({"key": r.key, "label": r.label, "labelHi": r.label_hi, "icon": r.icon,
                            "webRoute": r.web_route, "androidRoute": r.android_route})
    QrScanEvent.objects.create(alias=a, user=request.user, outcome="actions",
                               client=request.headers.get("X-Client", "web"))
    return Response({"contexts": ctx, "actions": allowed,
                     "suggestedSiteId": str(a.site_id) if a.site_id else None})


@api_view(['POST'])
def resume(request):
    """A short-lived opaque navigation pointer, rechecked against the signed-in scope."""
    import hashlib
    from django.utils import timezone
    from .models import QrResume
    pointer = QrResume.objects.select_related('alias').filter(
        token_hash=hashlib.sha256(str(request.data.get('token','')).encode()).hexdigest(),
        expires_at__gt=timezone.now()).first()
    if not pointer or pointer.alias.org_id != request.user.org_id or not pointer.alias.active or pointer.alias.revoked_at:
        raise DomainError('This QR handoff has expired. Scan the code again.', code='QR_RESUME_EXPIRED', status=404)
    return Response({'route':f'/q/{pointer.alias.code}'})
