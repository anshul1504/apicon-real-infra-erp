"""Candidate's personal page (no login) and HR letter templates.

  GET  public/join/<token>                the candidate's current step: offer letter, joining letter, documents
  POST public/join/<token>/offer          {accept: true, name} or {accept: false, reason}
  POST public/join/<token>/documents      multipart {code, file}
  GET  public/join/<token>/documents/<code>  the candidate's own uploaded copy
  GET/POST  letter-templates              HR: list / add offer and joining letter templates
  PATCH     letter-templates/<id>         HR: change one (expectedVersion)
"""
from django.http import FileResponse, Http404
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from core.services import DomainError, Forbidden, StaleVersion
from . import hiring
from .models import DEPARTMENTS, LetterTemplate


class PortalThrottle(AnonRateThrottle):
    scope = 'careers'


def _ip(request): return (request.META.get('HTTP_X_FORWARDED_FOR') or request.META.get('REMOTE_ADDR') or '').split(',')[0].strip()[:45]


def _cand(token):
    c = hiring.resolve(token)
    if not c: raise DomainError('This link is not valid any more. Please use the latest mail from HR, or contact HR.', code='LINK_INVALID', status=404)
    return c


def state(c):
    hiring.expire(c)
    step = ('offer' if c.stage == 'offer' and c.offer_sent_at else
            'documents' if c.stage == 'offer_accepted' and c.joining_sent_at and c.bgv_status in ('pending', 'submitted') else
            'confirmed' if c.stage == 'offer_accepted' and c.bgv_status == 'cleared' else
            'accepted' if c.stage == 'offer_accepted' else
            'lapsed' if c.stage == 'withdrawn' and 'within' in c.rejected_reason else
            'declined' if c.stage == 'withdrawn' else 'closed')
    out = {'company': hiring.company(c), 'name': c.name, 'firstName': c.first_name, 'role': hiring.role(c), 'step': step, 'ref': c.document_no,
           'location': ' · '.join(x for x in [c.project.name if c.project_id else 'Head office, Indore', c.site.name if c.site_id else ''] if x)}
    if c.offer_sent_at and step in ('offer', 'accepted', 'documents', 'confirmed'):
        out['offer'] = {'letter': c.offer_letter, 'sentAt': c.offer_sent_at, 'expiresAt': c.offer_expires_at, 'answeredAt': c.offer_answered_at,
                        'signedName': c.offer_signed_name, 'open': step == 'offer'}
    if c.joining_sent_at and step in ('documents', 'confirmed', 'accepted'):
        out['joining'] = {'letter': c.joining_letter, 'date': c.joining_date, 'until': c.bgv_until, 'open': hiring.bgv_open(c), 'status': c.bgv_status,
                          'documents': [{'code': i.code, 'label': i.label, 'required': i.required, 'status': i.status, 'note': i.note if i.status == 'rejected' else '',
                                         'fileName': i.file.filename if i.file_id else '', 'uploadedAt': i.uploaded_at}
                                        for i in c.bgv_items.filter(kind='document').select_related('file')]}
    return out


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalThrottle])
def portal(request, token):
    return Response(state(_cand(token)))


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalThrottle])
def portal_offer(request, token):
    c = hiring.answer_offer(_cand(token), request.data.get('accept') in (True, 'true', '1', 1), request.data.get('name') or '', request.data.get('reason') or '', _ip(request))
    return Response(state(c))


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalThrottle])
@parser_classes([MultiPartParser, FormParser])
def portal_documents(request, token):
    c = _cand(token)
    hiring.upload_document(c, str(request.data.get('code') or ''), request.FILES.get('file'), _ip(request))
    c.refresh_from_db()
    return Response(state(c), status=201)


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalThrottle])
def portal_document(request, token, code):
    from django.core.files.storage import default_storage
    c = _cand(token)
    i = c.bgv_items.filter(code=code, kind='document', file__isnull=False).select_related('file').first()
    if not i or not hiring.bgv_open(c): raise Http404
    r = FileResponse(default_storage.open(i.file.storage_key, 'rb'), as_attachment=True, filename=i.file.filename, content_type='application/octet-stream')
    r['X-Content-Type-Options'] = 'nosniff'
    return r


# ---- HR: letter templates ---------------------------------------------------------------------------------------------
def _can_templates(user):
    from iam.authz import Authz
    a = Authz(user)
    if not any(a.grants.get((g.role, 'candidate', 'manage')) for g in a.grantables): raise Forbidden('Only HR can change letter templates')


def _tpl(t):
    return {'id': str(t.pk), 'kind': t.kind, 'name': t.name, 'department': t.department, 'designation': t.designation, 'body': t.body,
            'isActive': t.is_active, 'version': t.version, 'updatedAt': t.updated_at}


def _tpl_clean(d, t):
    for k, f, n in (('name', 'name', 120), ('designation', 'designation', 120)):
        if k in d: setattr(t, f, ' '.join(str(d[k] or '').split())[:n])
    if 'kind' in d:
        if d['kind'] not in LetterTemplate.KINDS: raise DomainError('Choose offer or joining', field_errors={'kind': ['Invalid']})
        t.kind = d['kind']
    if 'department' in d:
        if d['department'] and d['department'] not in DEPARTMENTS: raise DomainError('Choose a department', field_errors={'department': ['Invalid']})
        t.department = d['department'] or ''
    if 'body' in d: t.body = str(d['body'] or '').strip()[:20000]
    if 'isActive' in d: t.is_active = bool(d['isActive'])
    if not t.name: raise DomainError('Give the template a name', field_errors={'name': ['Required']})
    if len(t.body) < 40: raise DomainError('Write the letter text', field_errors={'body': ['Too short']})


@api_view(['GET', 'POST'])
@parser_classes([JSONParser])
def templates(request):
    _can_templates(request.user)
    org = request.user.org
    if request.method == 'POST':
        t = LetterTemplate(org=org, updated_by=request.user)
        _tpl_clean(request.data, t)
        t.save()
        return Response(_tpl(t), status=201)
    hiring.ensure_templates(org, request.user)
    return Response({'results': [_tpl(t) for t in LetterTemplate.objects.filter(org=org)], 'placeholders': hiring.PLACEHOLDERS, 'departments': DEPARTMENTS})


@api_view(['PATCH'])
@parser_classes([JSONParser])
def template(request, pk):
    _can_templates(request.user)
    t = LetterTemplate.objects.filter(pk=pk, org=request.user.org).first()
    if not t: raise Http404
    if int(request.data.get('expectedVersion') or 0) != t.version: raise StaleVersion('Someone changed this template. Reload and try again.')
    _tpl_clean(request.data, t)
    t.version += 1; t.updated_by = request.user; t.updated_at = timezone.now()
    t.save()
    return Response(_tpl(t))
