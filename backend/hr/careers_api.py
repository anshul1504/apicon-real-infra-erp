"""HR-02 link with the company website's careers page.

The website server (not the visitor's browser) calls these two endpoints with a shared key:
  GET  public/careers/vacancies     open vacancies that HR switched on for the website (no budget, no internal notes)
  POST public/careers/applications  one application with a resume -> a candidate at stage "applied"
"""
import hashlib
import hmac
import re
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from core.models import LegalEntity
from core.services import DomainError, business_date, next_document_no
from iam.models import User
from . import hiring
from . import services as svc
from .models import Candidate, Vacancy

DEPT = {'qa_qc': 'Quality', 'hr_admin': 'HR and administration', 'it': 'IT', 'execution': 'Site execution', 'plant': 'Plant and machinery'}
LIVE = ['applied', 'screening', 'interview']


class CareersThrottle(AnonRateThrottle):
    scope = 'careers'


class WebsiteKey(BasePermission):
    message = 'Not allowed'

    def has_permission(self, request, view):
        want = settings.CAREERS_API_KEY
        return bool(want) and hmac.compare_digest(want.encode(), request.headers.get('X-Careers-Key', '').encode())


def website_user(org):
    """Actor for the audit trail. Inactive and without a password, so nobody can sign in with it."""
    u, new = User.objects.get_or_create(username='website.careers', defaults={'org': org, 'first_name': 'Company', 'last_name': 'website', 'is_active': False})
    if new: u.set_unusable_password(); u.save()
    return u


def place(v):
    return v.project.name if v.project_id else 'Head office, Indore'


def listed():
    return Vacancy.objects.filter(status='open', on_website=True).select_related('project', 'entity')


@api_view(['GET'])
@authentication_classes([])
@permission_classes([WebsiteKey])
@throttle_classes([CareersThrottle])
def vacancies(request):
    return Response({'results': [{
        'id': str(v.pk), 'title': v.title, 'designation': v.designation, 'department': DEPT.get(v.department, v.department.replace('_', ' ').capitalize()),
        'location': place(v), 'employmentType': v.employment_type.replace('_', ' ').capitalize(), 'positions': max(v.positions - svc.filled(v), 1),
        'minExperience': v.min_experience, 'qualification': v.qualification, 'about': v.website_text,
        'postedOn': v.approved_at.date().isoformat() if v.approved_at else None} for v in listed().order_by('-approved_at')[:50]]})


class ApplicationIn(serializers.Serializer):
    ref = serializers.UUIDField()
    vacancyId = serializers.UUIDField(required=False, allow_null=True)
    appliedFor = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(required=False, allow_blank=True, default='')
    mobile = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    experienceYears = serializers.DecimalField(max_digits=4, decimal_places=1, min_value=svc.Z, max_value=svc.Decimal(60), required=False, default=svc.Z)
    message = serializers.CharField(required=False, allow_blank=True, default='')


def _attach(c, user, up, ref):
    """Store the resume on the candidate. Returns a note for HR when the file cannot be accepted."""
    from files.api import event, scan, validate_file
    from files.models import FileObject
    try:
        mime, ext = validate_file(up)
        engine = scan(up)
    except DomainError as e:
        return f'Resume file was not accepted ({e}). Ask the candidate to send it again.'
    digest = hashlib.sha256()
    for chunk in up.chunks(): digest.update(chunk)
    up.seek(0)
    checksum = digest.hexdigest()
    if FileObject.objects.filter(owner_type='hr.candidate', owner_id=c.pk, checksum_sha256=checksum, is_removed=False).exists(): return ''
    key = default_storage.save(f'evidence/{c.org_id}/{uuid.uuid4()}{ext}', up)
    try:
        with transaction.atomic():
            f = FileObject.objects.create(org=c.org, entity=c.entity, filename=Path(up.name).name[:255], content_type=mime, size=up.size, checksum_sha256=checksum,
                                          storage_key=key, uploaded_by=user, operation_id=ref, owner_type='hr.candidate', owner_id=c.pk, doc_type='other',
                                          owner_revision=c.version, scan_engine=engine, status='complete')
            event(f, user, 'upload')
    except Exception:
        default_storage.delete(key)
        raise
    return ''


def _tell_hr(c, title):
    from iam.authz import Authz
    from notify.services import _add
    for u in User.objects.filter(org=c.org, is_active=True, party_id__isnull=True, assignments__entity=c.entity, assignments__role__code='HR_ADMIN').distinct():
        if Authz(u).can('candidate', 'manage', c).allowed:
            _add(u, f'webapp:{c.pk}:{c.version}', 'alert', title, f'{c.vacancy.title if c.vacancy_id else c.applied_for} · {c.experience_years} yrs · {c.document_no}', f'/hr/candidates/{c.pk}')


@transaction.atomic
def receive(d, up):
    v = listed().filter(pk=d['vacancyId']).first() if d.get('vacancyId') else None
    applied_for = '' if v else (d['appliedFor'].strip() or 'Any suitable role')[:160]  # a vacancy closed meanwhile keeps its title here
    ents = LegalEntity.objects.filter(is_active=True).order_by('code')
    entity = v.entity if v else (ents.filter(code=settings.CAREERS_ENTITY_CODE).first() if settings.CAREERS_ENTITY_CODE else ents.first())
    if not entity: raise DomainError('No company is set up for website applications', status=409)
    user = website_user(entity.org)
    d['email'] = d['email'].strip().lower()
    digits = re.sub(r'\D', '', d['mobile'])
    mobile = digits[-10:] if svc.MOBILE_RE.match(digits[-10:]) else ''
    notes = ' '.join(d['message'].split())
    if digits and not mobile: notes = f'Phone given: {d["mobile"]}. {notes}'
    # The same person applying again for the same role while it is still being processed: keep one record, add the new resume.
    same = Q(vacancy=v) if v else Q(vacancy__isnull=True, applied_for__iexact=applied_for)
    old = Candidate.objects.select_for_update().filter(same, org=entity.org, source='website', email__iexact=d['email'], stage__in=LIVE).first() if d['email'] else None
    if old:
        note = _attach(old, user, up, d['ref']) if up else ''
        svc.stamp(old, user, 'website_repeat', note or 'Applied again on the website')
        if up and not note: hiring.rematch(old)
        _tell_hr(old, f'{old.name} applied again on the website')
        return old, False
    first, _, last = ' '.join(d['name'].split()).partition(' ')
    dup, emp = svc.find_duplicate(entity.org_id, d['email'], mobile)
    if emp: notes = f'Matches existing employee {emp.code}. {notes}'
    c = Candidate(org=entity.org, entity=entity, created_by=user, updated_by=user, effective_date=business_date(), vacancy=v, applied_for=applied_for,
                  project=v.project if v else None, site=v.site if v else None, first_name=first[:80], last_name=last[:80], email=d['email'], mobile=mobile,
                  experience_years=d['experienceYears'], source='website', website_ref=d['ref'], duplicate_of=dup, notes=notes[:1000].strip())
    c.dedupe_key = svc.dedupe_key(c.email, c.mobile)
    c.document_no = next_document_no(entity, c.DOC_TYPE)
    c.save()
    note = _attach(c, user, up, d['ref']) if up else 'No resume received.'
    if note: c.notes = f'{note} {c.notes}'[:1000].strip()
    svc.stamp(c, user, 'create', data={'vacancy': str(c.vacancy_id or ''), 'source': 'website'})
    hiring.rematch(c)
    decided = hiring.auto_screen(c, user)
    pct = f' · {c.match_score}% match' if c.match_score is not None else ''
    if decided != 'rejected': _tell_hr(c, f'New website application: {c.name}{pct}' + (' · shortlisted' if decided else ''))
    return c, True


@api_view(['POST'])
@authentication_classes([])
@permission_classes([WebsiteKey])
@throttle_classes([CareersThrottle])
@parser_classes([MultiPartParser, FormParser])
def applications(request):
    from files.models import FileObject
    ser = ApplicationIn(data=request.data)
    ser.is_valid(raise_exception=True)
    d = ser.validated_data

    def already():
        f = FileObject.objects.filter(operation_id=d['ref'], owner_type='hr.candidate').first()
        return Candidate.objects.filter(Q(website_ref=d['ref']) | Q(pk=f.owner_id if f else None)).first()
    c, new = already(), False
    if not c:
        try: c, new = receive(d, request.FILES.get('resume'))
        except IntegrityError:  # the same application arrived twice at once
            c = already()
            if not c: raise
    return Response({'documentNo': c.document_no, 'created': new}, status=201 if new else 200)
