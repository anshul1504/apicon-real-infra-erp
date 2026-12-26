"""PL-01 Project Master API: register, setup workspace, lifecycle, team, calendar and closed-project corrections."""
import csv
from decimal import Decimal
from functools import cached_property

from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import Project, Site
from core.services import DomainError
from iam.authz import Authz
from iam.models import Role, RoleAssignment, User
from masters.models import Warehouse
from workflow import engine

from . import project_master as svc
from .models import CLIENT_AUTHORITIES, CONTRACT_MODES, WORK_TYPES, ClientAgreement, ProjectCalendar, ProjectCorrection, ProjectLifecycleEvent

R = svc.RESOURCE


class ProjectIn(serializers.Serializer):
    code = serializers.CharField(max_length=30)
    name = serializers.CharField(max_length=200)
    clientName = serializers.CharField(source='client_name', max_length=200, allow_blank=True, required=False)
    timezone = serializers.CharField(max_length=50, required=False, default='Asia/Kolkata')
    startDate = serializers.DateField(source='start_date', required=False, allow_null=True)
    endDate = serializers.DateField(source='end_date', required=False, allow_null=True)
    clientAuthority = serializers.ChoiceField(source='client_authority', choices=CLIENT_AUTHORITIES, required=False)
    clientDivision = serializers.CharField(source='client_division', max_length=200, allow_blank=True, required=False)
    contractMode = serializers.ChoiceField(source='contract_mode', choices=CONTRACT_MODES, required=False)
    workType = serializers.ChoiceField(source='work_type', choices=WORK_TYPES, required=False)
    contractValue = serializers.DecimalField(source='contract_value', max_digits=18, decimal_places=2, required=False, allow_null=True)
    state = serializers.CharField(max_length=100, allow_blank=True, required=False)
    district = serializers.CharField(max_length=100, allow_blank=True, required=False)
    location = serializers.CharField(max_length=300, allow_blank=True, required=False)
    chainageFrom = serializers.CharField(source='chainage_from', max_length=30, allow_blank=True, required=False)
    chainageTo = serializers.CharField(source='chainage_to', max_length=30, allow_blank=True, required=False)
    mapLink = serializers.URLField(source='map_link', max_length=500, allow_blank=True, required=False)
    engineer = serializers.CharField(max_length=200, allow_blank=True, required=False)
    description = serializers.CharField(max_length=5000, allow_blank=True, required=False)
    agreementId = serializers.PrimaryKeyRelatedField(source='agreement', queryset=ClientAgreement.objects.all(), required=False, allow_null=True)
    reason = serializers.CharField(max_length=2000, allow_blank=True, required=False, default='')


class Lifecycle(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=2000, allow_blank=True, required=False, default='')
    acknowledgeWarnings = serializers.BooleanField(required=False, default=False)


class Holiday(serializers.Serializer):
    date = serializers.DateField()
    name = serializers.CharField(max_length=120)


class CalendarIn(serializers.Serializer):
    weeklyOff = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=7), max_length=3)
    holidays = Holiday(many=True, required=False, default=list)
    hoursPerDay = serializers.DecimalField(max_digits=4, decimal_places=2, min_value=Decimal('1'), max_value=Decimal('24'))
    effectiveFrom = serializers.DateField()
    note = serializers.CharField(max_length=1000, allow_blank=True, required=False, default='')


class SiteIn(serializers.Serializer):
    code = serializers.CharField(max_length=30)
    name = serializers.CharField(max_length=200)
    address = serializers.CharField(allow_blank=True, required=False, default='')
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=Decimal('-90'), max_value=Decimal('90'), required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=Decimal('-180'), max_value=Decimal('180'), required=False, allow_null=True)
    geofenceM = serializers.IntegerField(min_value=10, max_value=100000, required=False, default=300)


class StoreIn(serializers.Serializer):
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=100)
    siteId = serializers.UUIDField(required=False, allow_null=True)


class MemberIn(serializers.Serializer):
    userId = serializers.UUIDField(required=False, allow_null=True)
    userIds = serializers.ListField(child=serializers.UUIDField(), required=False, default=list, max_length=100)
    role = serializers.CharField(max_length=40, required=False, allow_blank=True, default='')  # blank = each person's current role in the company
    siteIds = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    validFrom = serializers.DateField(required=False, allow_null=True)
    validTo = serializers.DateField(required=False, allow_null=True)


class CorrectionIn(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)
    validFrom = serializers.DateField()
    validUntil = serializers.DateField()


class CorrectionDecision(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel', 'end'])
    note = serializers.CharField(max_length=2000, allow_blank=True, required=False, default='')


def money(v):
    return None if v is None else f'{Decimal(v).normalize():f}'


def name_of(u):
    return (u.get_full_name() or u.username) if u else None


def calendar_out(c):
    return None if not c else {'id': str(c.id), 'version': c.version_no, 'weeklyOff': c.weekly_off, 'holidays': c.holidays,
                               'hoursPerDay': money(c.hours_per_day), 'effectiveFrom': c.effective_from, 'note': c.note,
                               'createdBy': name_of(c.created_by), 'createdAt': c.created_at}


def correction_out(c, authz, user):
    acts = []
    if c.status in svc.EDITABLE and authz.can(c.RESOURCE, 'submit', c).allowed:
        acts += ['submit', 'cancel']
    if c.status == 'in_review' and engine.eligible_task(c, user, authz)[0]:
        acts += ['approve', 'return', 'reject']
    if c.status == 'approved' and (authz.can(c.RESOURCE, 'edit_draft', c).allowed or authz.can(c.RESOURCE, 'approve', c).allowed):
        acts += ['end']
    from core.services import business_date
    today = business_date()
    return {'id': str(c.pk), 'documentNo': c.document_no, 'status': c.status, 'version': c.version, 'projectId': str(c.project_id),
            'project': c.project.code, 'entityId': str(c.entity_id), 'reason': c.reason, 'validFrom': c.valid_from, 'validUntil': c.valid_until,
            'isOpen': c.status == 'approved' and c.valid_from <= today <= c.valid_until, 'approvedAt': c.approved_at,
            'createdBy': name_of(c.created_by), 'createdAt': c.created_at, 'approvals': engine.history(c), 'permittedTransitions': acts}


class Base(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def scoped(self, action='view'):
        qs = Project.objects.filter(org=self.request.user.org).filter(
            self.authz.scope_q(R, action, entity_field='entity_id', project_field='id', site_field=None, owner_field=None))
        return qs.select_related('entity')

    def project(self, pk):
        p = self.scoped().filter(pk=pk).first()
        if not p:
            raise Http404
        return p

    def can(self, p, act):
        ok = self.authz.check(R, act, entity_id=p.entity_id, project_id=p.pk).allowed
        if not ok and act == 'manage_team':  # project creators build teams too
            ok = self.authz.check(R, 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed
        return ok


class ProjectMasterViewSet(Base):
    def row(self, p, counts=None):
        prof = svc.profile_of(p)
        out = {'id': str(p.pk), 'code': p.code, 'name': p.name, 'status': p.status, 'version': p.version, 'entityId': str(p.entity_id),
               'entity': p.entity.code, 'entityName': p.entity.name, 'clientName': p.client_name, 'timezone': p.timezone,
               'startDate': p.start_date, 'endDate': p.end_date, 'clientAuthority': prof.client_authority, 'clientDivision': prof.client_division,
               'contractMode': prof.contract_mode, 'workType': prof.work_type, 'contractValue': money(prof.contract_value), 'state': prof.state,
               'district': prof.district, 'location': prof.location, 'chainageFrom': prof.chainage_from, 'chainageTo': prof.chainage_to, 'mapLink': prof.map_link,
               'engineer': prof.engineer, 'description': prof.description, 'agreementId': str(prof.agreement_id) if prof.agreement_id else None,
               'agreementNo': prof.agreement.agreement_no if prof.agreement_id else None, 'currency': 'INR'}
        if counts is not None:
            out.update(counts)
        if not svc.sees_commercials(self.authz):
            out.update({'contractMode': None, 'contractValue': None, 'commercialHidden': True})
        return out

    def list(self, request):
        qs = self.scoped().annotate(siteCount=Count('sites', filter=Q(sites__is_active=True), distinct=True)).order_by('code')
        p = request.query_params
        if p.get('entity'):
            qs = qs.filter(entity_id=p['entity'])
        if p.get('status'):
            qs = qs.filter(status=p['status'])
        if p.get('q'):
            qs = qs.filter(Q(code__icontains=p['q']) | Q(name__icontains=p['q']) | Q(client_name__icontains=p['q']))
        stores = dict(Warehouse.objects.filter(project__in=qs, status='active').values('project').annotate(n=Count('id')).values_list('project', 'n'))
        items = [self.row(x, {'siteCount': x.siteCount, 'storeCount': stores.get(x.pk, 0)}) for x in qs]
        ents = {str(g.entity_id) for g in self.authz.grantables if (g.role, R, 'create_draft') in self.authz.grants}
        return Response({'items': items, 'nextCursor': None, 'permissions': {'createEntities': sorted(ents)},
                         'choices': {'clientAuthorities': CLIENT_AUTHORITIES, 'workTypes': WORK_TYPES, 'contractModes': CONTRACT_MODES}})

    @transaction.atomic
    def create(self, request):
        response = self._create(request)
        self.project(response.data['id'])  # re-authorise replayed responses
        return response

    @idempotent
    def _create(self, request):
        class In(ProjectIn):
            entityId = serializers.UUIDField()
        s = In(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        reason = d.pop('reason', '')
        p = svc.create(request.user, self.authz, d.pop('entityId'), d, reason)
        return Response(self.detail_out(p), status=201)

    def detail_out(self, p):
        p = Project.objects.select_related('entity').get(pk=p.pk)
        out = self.row(p)
        sites = Site.objects.filter(project=p).order_by('code')
        stores = Warehouse.objects.filter(project=p).select_related('site').order_by('code')
        cal = svc.current_calendar(p)
        corr = svc.active_correction(p.pk)
        edit = self.can(p, 'edit_draft') and p.status != 'closed'
        out.update({
            'sites': [{'id': str(s.pk), 'code': s.code, 'name': s.name, 'address': s.address, 'latitude': money(s.latitude), 'longitude': money(s.longitude),
                       'geofenceM': s.geofence_m, 'isActive': s.is_active} for s in sites],
            'stores': [{'id': str(w.pk), 'code': w.code, 'name': w.name, 'site': w.site.code if w.site_id else None, 'status': w.status} for w in stores],
            'calendar': calendar_out(cal),
            'workingDays': svc.working_days(cal, p.start_date, p.end_date) if p.start_date and p.end_date else None,
            'readiness': svc.readiness(p),
            'agreements': [{'id': str(a.pk), 'agreementNo': a.agreement_no, 'documentNo': a.document_no, 'contractValue': money(a.contract_value) if svc.sees_commercials(self.authz) else None}
                           for a in ClientAgreement.objects.filter(project=p, status='approved')],
            'openCorrection': {'documentNo': corr.document_no, 'validUntil': corr.valid_until} if corr else None,
            'permissions': {'edit': edit, 'editCode': edit and p.status == 'draft', 'activate': p.status == 'draft' and self.can(p, 'activate'),
                            'close': p.status == 'active' and self.can(p, 'close'), 'manageTeam': p.status != 'closed' and self.can(p, 'manage_team'),
                            'requestCorrection': p.status == 'closed' and self.authz.check('project_correction', 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed,
                            'export': self.can(p, 'export')},
        })
        return out

    def retrieve(self, request, pk=None):
        return Response(self.detail_out(self.project(pk)))

    def partial_update(self, request, pk=None):
        class Patch(ProjectIn):
            expectedVersion = serializers.IntegerField(min_value=1)
        s = Patch(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        if 'expectedVersion' not in d:
            raise DomainError('expectedVersion is required', field_errors={'expectedVersion': ['required']})
        p = svc.update(request.user, self.authz, self.project(pk), d.pop('expectedVersion'), d, d.pop('reason', ''))
        return Response(self.detail_out(p))

    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        s = Lifecycle(data=request.data)
        s.is_valid(raise_exception=True)
        p = svc.activate(request.user, self.authz, self.project(pk), s.validated_data['expectedVersion'], s.validated_data['note'])
        return Response(self.detail_out(p))

    @action(detail=True, methods=['get'], url_path='closure-review')
    def closure_review(self, request, pk=None):
        p = self.project(pk)
        if not (self.can(p, 'close') or self.can(p, 'export')):
            raise DomainError('Not permitted to review closure', code='FORBIDDEN', status=403)
        return Response(svc.closure_review(p))

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        s = Lifecycle(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        p = svc.close(request.user, self.authz, self.project(pk), d['expectedVersion'], d['note'], d['acknowledgeWarnings'])
        return Response(self.detail_out(p))

    @action(detail=True, methods=['get', 'post'])
    def calendar(self, request, pk=None):
        p = self.project(pk)
        if request.method == 'GET':
            return Response({'items': [calendar_out(c) for c in ProjectCalendar.objects.filter(project=p).select_related('created_by')]})
        return self._calendar(request, pk)

    @idempotent
    def _calendar(self, request, pk=None):
        s = CalendarIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        c = svc.set_calendar(request.user, self.authz, self.project(pk), d['weeklyOff'], [dict(h) for h in d['holidays']], d['hoursPerDay'], d['effectiveFrom'], d['note'])
        return Response(calendar_out(c), status=201)

    @action(detail=True, methods=['post'])
    def sites(self, request, pk=None):
        return self._site(request, pk)

    @idempotent
    def _site(self, request, pk=None):
        s = SiteIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        site = svc.add_site(request.user, self.authz, self.project(pk), d['code'], d['name'], d['address'], d.get('latitude'), d.get('longitude'), d['geofenceM'])
        return Response({'id': str(site.pk), 'code': site.code}, status=201)

    @action(detail=True, methods=['post'])
    def stores(self, request, pk=None):
        return self._store(request, pk)

    @idempotent
    def _store(self, request, pk=None):
        s = StoreIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        p = self.project(pk)
        site = Site.objects.filter(pk=d['siteId'], project=p).first() if d.get('siteId') else None
        if d.get('siteId') and not site:
            raise DomainError('Choose a site of this project', field_errors={'siteId': ['Other project']})
        wh = svc.add_store(request.user, self.authz, p, d['code'], d['name'], site)
        return Response({'id': str(wh.pk), 'code': wh.code}, status=201)

    @action(detail=True, methods=['get', 'post'])
    def team(self, request, pk=None):
        p = self.project(pk)
        if request.method == 'GET':
            from hr.models import Employee
            desig = dict(Employee.objects.filter(org=request.user.org, user__isnull=False).exclude(status__in=['cancelled', 'rejected']).values_list('user_id', 'designation'))
            rows = svc.team_q(p).select_related('user', 'role').prefetch_related('sites', 'projects').order_by('role_id', 'user__first_name')
            manage = p.status != 'closed' and self.can(p, 'manage_team')
            users, roles = [], []
            if manage:
                cur = {}
                for a in RoleAssignment.objects.filter(RoleAssignment.active_q(), entity_id=p.entity_id, role__is_privileged=False, role__is_external=False).exclude(role_id='EMPLOYEE_SELF').select_related('role'):
                    cur.setdefault(a.user_id, a.role.name)
                on = set(rows.values_list('user_id', flat=True))
                users = [{'id': str(u.pk), 'name': name_of(u), 'username': u.username, 'jobTitle': getattr(u, 'job_title', '') or '', 'designation': desig.get(u.pk) or getattr(u, 'job_title', '') or '', 'hasAccess': u.pk in cur,
                          'onTeam': u.pk in on} for u in
                         User.objects.filter(org=request.user.org, is_active=True, party_id__isnull=True).exclude(pk=request.user.pk).order_by('first_name')]
                roles = [{'code': r.code, 'name': r.name} for r in Role.objects.filter(is_privileged=False, is_external=False).order_by('name')]
            # one row per person: on this project (own assignment), company-wide (all projects) or not on the team
            people = {}
            for a in rows:
                r = people.setdefault(a.user_id, {'userId': str(a.user_id), 'name': name_of(a.user), 'username': a.user.username,
                                                  'designation': desig.get(a.user_id) or a.user.job_title or '', 'onTeam': True, 'companyWide': False,
                                                  'sites': set(), 'allSites': False, 'removable': False, 'since': a.valid_from})
                if a.all_projects: r['companyWide'] = True
                if not a.sites.exists(): r['allSites'] = True
                r['sites'] |= {s.code for s in a.sites.all()}
                if manage and svc.revocable(a, p) and a.user_id != request.user.pk: r['removable'] = True
                r['since'] = min(r['since'], a.valid_from)
            for r in people.values():
                r['removable'] = r['removable'] and not r['companyWide']
                r['sites'] = [] if r['allSites'] else sorted(r['sites'])
            for u in users:
                if u['id'] not in {x['userId'] for x in people.values()}:
                    people[u['id']] = {'userId': u['id'], 'name': u['name'], 'username': u['username'], 'designation': u['designation'], 'onTeam': False,
                                       'companyWide': False, 'sites': [], 'allSites': True, 'removable': False, 'since': None, 'hasAccess': u['hasAccess'], 'hasLogin': True}
            if manage:  # employees of this company without a login: picking them creates the login
                for e in Employee.objects.filter(org=request.user.org, entity_id=p.entity_id, status__in=['active', 'notice'], user__isnull=True).order_by('first_name'):
                    k = f'emp:{e.pk}'
                    people[k] = {'userId': k, 'name': e.name, 'username': e.code, 'designation': e.designation, 'onTeam': False, 'companyWide': False, 'sites': [],
                                 'allSites': True, 'removable': False, 'since': None, 'hasAccess': False, 'hasLogin': False,
                                 'hasEmail': bool(e.official_email or e.personal_email)}
            return Response({'people': sorted(people.values(), key=lambda r: (not r['onTeam'], (r['name'] or '').lower())),
                             'items': [{'id': str(a.pk), 'userId': str(a.user_id), 'user': name_of(a.user), 'username': a.user.username,
                                        'designation': desig.get(a.user_id) or a.user.job_title or '',
                                        'role': a.role_id, 'roleName': a.role.name, 'scope': 'All projects in entity' if a.all_projects else (
                                            'This project' if [x.pk for x in a.projects.all()] == [p.pk] else f'{a.projects.count()} projects'),
                                        'sites': [s.code for s in a.sites.all()], 'validFrom': a.valid_from, 'validTo': a.valid_to,
                                        'revocable': manage and svc.revocable(a, p) and a.user_id != request.user.pk} for a in rows],
                             'manage': manage, 'users': users, 'roles': roles})
        return self._member(request, pk)

    @idempotent
    def _member(self, request, pk=None):
        s = MemberIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        p = self.project(pk)
        ids = list(dict.fromkeys([*d['userIds'], *([d['userId']] if d.get('userId') else [])]))
        if not ids: raise DomainError('Choose at least one person', field_errors={'userIds': ['Required']})
        members = list(User.objects.filter(pk__in=ids, org=request.user.org))
        if len(members) != len(ids): raise DomainError('Choose valid users', field_errors={'userIds': ['Invalid']})
        role = None
        if d.get('role'):
            role = Role.objects.filter(code=d['role']).first()
            if not role: raise DomainError('Choose a valid role', field_errors={'role': ['Invalid']})
        sites = list(Site.objects.filter(pk__in=d['siteIds'], project=p))
        if len(sites) != len(set(d['siteIds'])):
            raise DomainError('Choose sites of this project', field_errors={'siteIds': ['Other project']})
        added, skipped = [], []
        for m in members:
            r = role or svc.current_role(m, p)
            if not r:
                skipped.append({'user': name_of(m), 'reason': 'No access in this company yet — ask the admin to set it'}); continue
            if svc.team_q(p).filter(user=m, role=r).exists():
                skipped.append({'user': name_of(m), 'reason': 'Already on the team'}); continue
            a = svc.add_member(request.user, self.authz, p, m, r, sites, d.get('validFrom'), d.get('validTo'))
            added.append({'id': str(a.pk), 'user': name_of(m), 'role': r.name})
        if not added and len(members) == 1 and skipped:
            raise DomainError(skipped[0]['reason'], code='TEAM_DUPLICATE' if skipped[0]['reason'].startswith('Already') else 'VALIDATION', status=409 if skipped[0]['reason'].startswith('Already') else 422,
                              field_errors={'role': [skipped[0]['reason']]} if not skipped[0]['reason'].startswith('Already') else {})
        return Response({'id': added[0]['id'] if added else None, 'added': added, 'skipped': skipped}, status=201)

    @action(detail=True, methods=['post'], url_path='team/save')
    def team_save(self, request, pk=None):
        """{add: [userIds], remove: [userIds]} — tick / untick people in the team list and save once."""
        p = self.project(pk)
        add = [x for x in (request.data.get('add') or []) if x][:200]
        remove = [x for x in (request.data.get('remove') or []) if x][:200]
        site_users = [x for x in (request.data.get('setSites') or []) if x][:200]
        site_ids = [x for x in (request.data.get('siteIds') or []) if x]
        sites = list(Site.objects.filter(pk__in=site_ids, project=p))
        if len(sites) != len(set(site_ids)): raise DomainError('Choose sites of this project', field_errors={'siteIds': ['Other project']})
        out = {'added': [], 'removed': [], 'skipped': [], 'sitesSet': []}
        if site_users:  # bulk: limit the chosen members to these sites (none = all sites)
            svc.require(self.authz, p, 'manage_team')
            for a in svc.team_q(p).filter(user_id__in=site_users).select_related('user').prefetch_related('projects'):
                if not svc.revocable(a, p):
                    out['skipped'].append({'user': name_of(a.user), 'reason': 'Management · all projects — sites set in Settings'}); continue
                a.sites.set(sites)
                svc.log(p, request.user, 'team_added', 'Sites changed', {'user': a.user.username, 'role': a.role_id, 'sites': [x.code for x in sites]})
                if name_of(a.user) not in out['sitesSet']: out['sitesSet'].append(name_of(a.user))
        if add:
            from hr.models import Employee
            svc.require(self.authz, p, 'manage_team')
            emp_ids = [x[4:] for x in add if str(x).startswith('emp:')]
            members = list(User.objects.filter(pk__in=[x for x in add if not str(x).startswith('emp:')], org=request.user.org, is_active=True))
            desig = dict(Employee.objects.filter(org=request.user.org, user__isnull=False).exclude(status__in=['cancelled', 'rejected']).values_list('user_id', 'designation'))
            from hr import services as hr_svc
            for e in Employee.objects.filter(pk__in=emp_ids, org=request.user.org, entity_id=p.entity_id, user__isnull=True):
                try:
                    e = hr_svc.employee_create_login(request.user, self.authz, e, e.version, _for_project=True)
                except DomainError as x:
                    out['skipped'].append({'user': e.name, 'reason': str(getattr(x, 'message', x))}); continue
                desig[e.user_id] = e.designation
                members.append(e.user)
                out.setdefault('loginsCreated', []).append(e.name)
            for m in members:
                r = svc.current_role(m, p) or svc.role_by_designation(desig.get(m.pk) or m.job_title, request.user.org_id)
                if not r:
                    out['skipped'].append({'user': name_of(m), 'reason': 'No role found for this designation'}); continue
                if svc.team_q(p).filter(user=m, role=r).exists(): continue
                svc.add_member(request.user, self.authz, p, m, r, sites)
                out['added'].append(name_of(m))
        if remove:
            for a in svc.team_q(p).filter(user_id__in=remove).select_related('user', 'role').prefetch_related('projects'):
                if not svc.revocable(a, p) or a.user_id == request.user.pk:
                    out['skipped'].append({'user': name_of(a.user), 'reason': 'Has access to all projects — change it in Settings'}); continue
                svc.revoke_member(request.user, self.authz, p, a, request.data.get('reason') or 'Removed from the project team')
                if name_of(a.user) not in out['removed']: out['removed'].append(name_of(a.user))
        return Response(out)

    @action(detail=True, methods=['post'], url_path=r'team/(?P<aid>[0-9a-f-]+)/revoke')
    def revoke(self, request, pk=None, aid=None):
        p = self.project(pk)
        a = svc.team_q(p).filter(pk=aid).first()
        if not a:
            raise Http404
        svc.revoke_member(request.user, self.authz, p, a, request.data.get('reason', ''))
        return Response({'id': str(a.pk), 'revoked': True})

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        p = self.project(pk)
        return Response({'items': [{'id': str(e.pk), 'kind': e.kind, 'reason': e.reason, 'snapshot': e.snapshot, 'actor': name_of(e.actor), 'at': e.at}
                                   for e in ProjectLifecycleEvent.objects.filter(project=p).select_related('actor')]})

    @action(detail=True, methods=['get', 'post'])
    def corrections(self, request, pk=None):
        p = self.project(pk)
        if request.method == 'GET':
            qs = ProjectCorrection.objects.filter(project=p).filter(self.authz.scope_q('project_correction', 'view')).select_related('project', 'created_by').order_by('-created_at')
            return Response({'items': [correction_out(c, self.authz, request.user) for c in qs]})
        return self._correction(request, pk)

    @idempotent
    def _correction(self, request, pk=None):
        s = CorrectionIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        c = svc.correction_create(request.user, self.authz, self.project(pk), d['reason'], d['validFrom'], d['validUntil'])
        return Response(correction_out(c, self.authz, request.user), status=201)

    @action(detail=False, methods=['get'])
    def export(self, request):
        qs = [p for p in self.scoped().order_by('code') if self.can(p, 'export')]
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="project-master.csv"'
        w = csv.writer(resp)
        w.writerow(['Code', 'Name', 'Entity', 'Status', 'Client authority', 'Client', 'Work type', 'Contract mode', 'Contract value (INR)',
                    'Start', 'Completion', 'State', 'District', 'Chainage from', 'Chainage to', 'Engineer'])
        for p in qs:
            r = self.row(p)
            w.writerow([r['code'], r['name'], r['entity'], r['status'], r['clientAuthority'], r['clientName'], r['workType'], r['contractMode'],
                        r['contractValue'] or '', r['startDate'] or '', r['endDate'] or '', r['state'], r['district'], r['chainageFrom'], r['chainageTo'], r['engineer']])
        return resp


class CorrectionViewSet(viewsets.ViewSet):
    @cached_property
    def authz(self):
        return Authz(self.request.user)

    def fetch(self, pk):
        c = ProjectCorrection.objects.filter(pk=pk, org=self.request.user.org).filter(self.authz.scope_q('project_correction', 'view')).select_related('project').first()
        if not c:
            raise Http404
        return c

    def retrieve(self, request, pk=None):
        return Response(correction_out(self.fetch(pk), self.authz, request.user))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        s = CorrectionDecision(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        c = svc.correction_transition(request.user, self.authz, self.fetch(pk), d['action'], d['expectedVersion'], d['note'])
        c = ProjectCorrection.objects.select_related('project', 'created_by').get(pk=c.pk)
        return Response(correction_out(c, self.authz, request.user))
