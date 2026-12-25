"""⭐ SEC-01..08 Security & Guards API (project-scoped; out-of-scope records are concealed as 404; writes carry expectedVersion).

/security/posts       posts & patrol checkpoints (QR)        /security/guards     guards (own staff / agency)
/security/duties      duty roster + on duty / relieved / absent with handover notes
/security/visitors    visitor register (in → out)            /security/vehicles   vehicle register (in → out, load check)
/security/patrols     patrol scans (QR or pick)              /security/incidents  incident book (open → investigating → closed)
/security/dashboard   who / what is inside now, guards on duty vs required, missed checkpoints, open incidents"""
import datetime as dt
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import Project, Site
from core.services import DomainError, audit, bump, business_date, check_version, next_document_no
from sales.api import csv_response
from .models import (CourierEntry, Guard, GuardDuty, GuardPost, Incident, PatrolScan, VehicleEntry, VisitorEntry, DUTY_STATES, ID_TYPES, INCIDENT_TYPES,
                     POST_KINDS, SEVERITIES, COURIER_COMPANIES, COURIER_ITEMS, HOST_RESPONSES, SHIFTS, SHIFT_HOURS, VEHICLE_PURPOSES, VEHICLE_TYPES, VISIT_PURPOSES)

PATROL_GAP_HOURS = 4  # a checkpoint not scanned for this long is "missed"


def who(u): return (u.get_full_name() or u.username) if u else None
def label(v): return (v or '').replace('_', ' ').capitalize()
def opts(xs): return [{'value': x, 'label': label(x)} for x in xs]
def ref(o, attr='name'): return {'id': str(o.pk), 'name': getattr(o, attr)} if o else None
def last4(v): return ''.join(ch for ch in (v or '') if ch.isalnum())[-4:]


class Base(ScopedViewSetMixin, viewsets.ViewSet):
    model = None
    related = ('entity', 'project', 'site', 'created_by')

    def qs(self): return self.model.objects.filter(org=self.request.user.org).select_related(*self.related)
    def _get(self, pk, act='view'):
        o = self.scope_filter(self.qs(), act).filter(pk=pk).first()
        if not o: raise Http404
        return o

    def project(self, pk, act='create'):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
        if not p or not self.authz.check(self.resource, act, entity_id=p.entity_id, project_id=p.pk).allowed:
            raise DomainError('Choose a project you can work on', field_errors={'projectId': ['Not allowed']})
        return p

    def site(self, p, pk):
        if not pk: return None
        s = Site.objects.filter(pk=pk, project=p).first()
        if not s: raise DomainError('Site is not in this project', field_errors={'siteId': ['Invalid']})
        return s

    def post_of(self, p, pk, field='postId', required=False):
        if not pk:
            if required: raise DomainError('Choose the post', field_errors={field: ['Required']})
            return None
        o = GuardPost.objects.filter(pk=pk, project=p).first()
        if not o: raise DomainError('Post is not in this project', field_errors={field: ['Invalid']})
        return o

    def guard(self, p, pk, required=False):
        if not pk:
            if required: raise DomainError('Choose the guard', field_errors={'guardId': ['Required']})
            return None
        o = Guard.objects.filter(pk=pk, org=self.request.user.org).filter(Q(project=p) | Q(project__isnull=True)).first()
        if not o: raise DomainError('Guard is not on this project', field_errors={'guardId': ['Invalid']})
        return o

    def listed(self):
        qs = self.scope_filter(self.qs(), 'list')
        q = self.request.query_params
        if q.get('site'): qs = qs.filter(site_id=q['site'])
        if q.get('entity'): qs = qs.filter(entity_id=q['entity'])
        return qs

    def can(self, o, act): return self.authz.can(o.RESOURCE, act, o).allowed

    def may(self, act, resource=None):
        """Has some role with this grant (any project) — drives the New / Mark buttons; the record check still applies."""
        res = resource or self.resource
        return any(r == res and a == act for (_role, r, a) in self.authz.grants)

    def base_out(self, o):
        return {'id': str(o.pk), 'version': o.version, 'entityId': str(o.entity_id), 'projectId': str(o.project_id) if o.project_id else None,
                'project': o.project.code if o.project_id else None, 'siteId': str(o.site_id) if o.site_id else None,
                'site': o.site.name if o.site_id else None, 'createdBy': who(o.created_by), 'createdAt': o.created_at}

    def stamp(self, o, p, site):
        u = self.request.user
        o.org_id, o.entity_id, o.project, o.site, o.created_by, o.updated_by = u.org_id, p.entity_id, p, site, u, u
        return o


class Versioned(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)


# ---------------------------------------------------------------- posts & guards

class PostIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=POST_KINDS, default='main_gate')
    guardsDay = serializers.IntegerField(min_value=0, max_value=50, default=1)
    guardsNight = serializers.IntegerField(min_value=0, max_value=50, default=1)
    instructions = serializers.CharField(required=False, allow_blank=True, default='', max_length=4000)
    active = serializers.BooleanField(default=True)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


class PostViewSet(Base):
    model, resource = GuardPost, 'security_post'

    def out(self, o):
        return {**self.base_out(o), 'name': o.name, 'kind': o.kind, 'kindLabel': label(o.kind), 'guardsDay': o.guards_day, 'guardsNight': o.guards_night,
                'instructions': o.instructions, 'active': o.active, 'qr': o.qr, 'checkpoint': o.kind == 'checkpoint', 'canEdit': self.can(o, 'edit')}

    def list(self, request):
        qs = self.listed()
        if request.query_params.get('active') == '1': qs = qs.filter(active=True)
        return Response({'items': [self.out(o) for o in qs.order_by('project__code', 'kind', 'name')],
                         'kinds': opts(POST_KINDS), 'canCreate': self.may('create')})

    @idempotent
    def create(self, request):
        d = PostIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        p = self.project(v.get('projectId'))
        if GuardPost.objects.filter(project=p, name__iexact=v['name'].strip()).exists():
            raise DomainError('A post with this name already exists on the project', field_errors={'name': ['Duplicate']})
        o = self.stamp(GuardPost(name=v['name'].strip(), kind=v['kind'], guards_day=v['guardsDay'], guards_night=v['guardsNight'],
                                 instructions=v['instructions'], active=v['active']), p, self.site(p, v.get('siteId')))
        o.save()
        audit('security.post_created', o, actor=request.user, data={'name': o.name, 'kind': o.kind})
        return Response(self.out(o), status=201)

    def partial_update(self, request, pk=None):
        o = self._get(pk, 'edit')
        d = PostIn(data=request.data, partial=True); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, request.data.get('expectedVersion'))
        for k, f in [('name', 'name'), ('kind', 'kind'), ('guardsDay', 'guards_day'), ('guardsNight', 'guards_night'), ('instructions', 'instructions'), ('active', 'active')]:
            if k in v: setattr(o, f, v[k].strip() if isinstance(v[k], str) and k == 'name' else v[k])
        bump(o, request.user, ['name', 'kind', 'guards_day', 'guards_night', 'instructions', 'active'])
        return Response(self.out(o))


class GuardIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=120)
    mobile = serializers.RegexField(r'^[6-9][0-9]{9}$', required=False, allow_blank=True, default='', error_messages={'invalid': '10-digit mobile'})
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    agencyId = serializers.UUIDField(required=False, allow_null=True)
    agencyName = serializers.CharField(required=False, allow_blank=True, default='', max_length=160)
    idType = serializers.ChoiceField(choices=[''] + ID_TYPES, required=False, default='')
    idNumber = serializers.CharField(required=False, allow_blank=True, default='', max_length=30)
    policeVerified = serializers.BooleanField(default=False)
    policeVerifiedOn = serializers.DateField(required=False, allow_null=True)
    licenceNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=40)
    isSupervisor = serializers.BooleanField(default=False)
    active = serializers.BooleanField(default=True)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


class GuardViewSet(Base):
    model, resource = Guard, 'security_guard'
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'agency')

    def out(self, o):
        return {**self.base_out(o), 'name': o.name, 'mobile': o.mobile, 'employee': {'id': str(o.employee_id), 'code': o.employee.code} if o.employee_id else None,
                'agency': ref(o.agency, 'legal_name') if o.agency_id else None, 'agencyName': o.agency.legal_name if o.agency_id else o.agency_name,
                'source': 'Own staff' if o.employee_id else (o.agency.legal_name if o.agency_id else o.agency_name) or 'Agency',
                'idType': o.id_type, 'idLast4': o.id_last4, 'policeVerified': o.police_verified, 'policeVerifiedOn': o.police_verified_on,
                'licenceNo': o.licence_no, 'isSupervisor': o.is_supervisor, 'active': o.active, 'canEdit': self.can(o, 'edit')}

    def list(self, request):
        qs = self.listed()
        if request.query_params.get('active') == '1': qs = qs.filter(active=True)
        return Response({'items': [self.out(o) for o in qs.order_by('-active', 'name')], 'idTypes': opts(ID_TYPES), 'canCreate': self.may('create')})

    def _links(self, v, p):
        from hr.models import Employee
        from vendors.models import Vendor
        emp = Employee.objects.filter(pk=v['employeeId'], org=self.request.user.org).first() if v.get('employeeId') else None
        if v.get('employeeId') and not emp: raise DomainError('Unknown employee', field_errors={'employeeId': ['Invalid']})
        ag = Vendor.objects.filter(pk=v['agencyId'], org=self.request.user.org).first() if v.get('agencyId') else None
        if v.get('agencyId') and not ag: raise DomainError('Unknown agency', field_errors={'agencyId': ['Invalid']})
        return emp, ag

    @idempotent
    def create(self, request):
        d = GuardIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        p = self.project(v.get('projectId'))
        emp, ag = self._links(v, p)
        o = self.stamp(Guard(name=v['name'].strip(), mobile=v['mobile'], employee=emp, agency=ag, agency_name=v['agencyName'], id_type=v['idType'],
                             id_last4=last4(v['idNumber']), police_verified=v['policeVerified'], police_verified_on=v.get('policeVerifiedOn'),
                             licence_no=v['licenceNo'], is_supervisor=v['isSupervisor'], active=v['active']), p, None)
        o.save()
        audit('security.guard_added', o, actor=request.user, data={'name': o.name})
        return Response(self.out(o), status=201)

    def partial_update(self, request, pk=None):
        o = self._get(pk, 'edit')
        d = GuardIn(data=request.data, partial=True); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, request.data.get('expectedVersion'))
        emp, ag = self._links(v, o.project)
        if 'employeeId' in v: o.employee = emp
        if 'agencyId' in v: o.agency = ag
        if v.get('idNumber'): o.id_last4 = last4(v['idNumber'])
        for k, f in [('name', 'name'), ('mobile', 'mobile'), ('agencyName', 'agency_name'), ('idType', 'id_type'), ('policeVerified', 'police_verified'),
                     ('policeVerifiedOn', 'police_verified_on'), ('licenceNo', 'licence_no'), ('isSupervisor', 'is_supervisor'), ('active', 'active')]:
            if k in v: setattr(o, f, v[k])
        bump(o, request.user, ['name', 'mobile', 'employee', 'agency', 'agency_name', 'id_type', 'id_last4', 'police_verified', 'police_verified_on',
                               'licence_no', 'is_supervisor', 'active'])
        return Response(self.out(o))


# ---------------------------------------------------------------- duty roster

class DutyIn(serializers.Serializer):
    projectId = serializers.UUIDField()
    date = serializers.DateField()
    shift = serializers.ChoiceField(choices=SHIFTS, default='day')
    postId = serializers.UUIDField()
    guardIds = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=50)


class MarkIn(Versioned):
    status = serializers.ChoiceField(choices=['on_duty', 'relieved', 'absent'])
    handoverNotes = serializers.CharField(required=False, allow_blank=True, default='', max_length=2000)
    remarks = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)


class CopyIn(serializers.Serializer):
    projectId = serializers.UUIDField()
    fromDate = serializers.DateField()
    toDate = serializers.DateField()


class DutyViewSet(Base):
    model, resource = GuardDuty, 'guard_duty'
    related = ('entity', 'project', 'site', 'created_by', 'post', 'guard')

    def out(self, o):
        start, end = SHIFT_HOURS.get(o.shift, ('', ''))
        return {**self.base_out(o), 'date': o.date, 'shift': o.shift, 'shiftLabel': f"{label(o.shift)} · {start}–{end}", 'post': ref(o.post), 'guard': ref(o.guard),
                'guardMobile': o.guard.mobile, 'status': o.status, 'checkInAt': o.check_in_at, 'checkOutAt': o.check_out_at,
                'handoverNotes': o.handover_notes, 'remarks': o.remarks, 'canMark': self.can(o, 'mark')}

    def list(self, request):
        q = request.query_params
        d0 = dt.date.fromisoformat(q['from']) if q.get('from') else business_date()
        d1 = dt.date.fromisoformat(q['to']) if q.get('to') else d0
        if (d1 - d0).days > 62: raise DomainError('Choose up to two months', field_errors={'to': ['Range too long']})
        qs = self.listed().filter(date__gte=d0, date__lte=d1)
        if q.get('status'): qs = qs.filter(status=q['status'])
        rows = [self.out(o) for o in qs.order_by('date', 'shift', 'post__name', 'guard__name')]
        if q.get('export') == 'csv':
            return csv_response('guard-duty', ['Date', 'Shift', 'Project', 'Post', 'Guard', 'Status', 'In', 'Out', 'Handover', 'Remarks'],
                                [[r['date'], r['shiftLabel'], r['project'], r['post']['name'], r['guard']['name'], label(r['status']), r['checkInAt'], r['checkOutAt'],
                                  r['handoverNotes'], r['remarks']] for r in rows])
        return Response({'items': rows, 'shifts': [{'value': s, 'label': f"{label(s)} · {a}–{b}"} for s, (a, b) in SHIFT_HOURS.items()], 'states': opts(DUTY_STATES),
                         'canCreate': self.may('create')})

    @idempotent
    def create(self, request):
        d = DutyIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        p = self.project(v['projectId'])
        post = self.post_of(p, v['postId'], required=True)
        made, skipped = [], []
        for gid in dict.fromkeys(v['guardIds']):
            g = self.guard(p, gid, required=True)
            if not g.active: raise DomainError(f'{g.name} is inactive', field_errors={'guardIds': ['Inactive guard']})
            try:
                with transaction.atomic():
                    o = self.stamp(GuardDuty(date=v['date'], shift=v['shift'], post=post, guard=g), p, post.site); o.save(); made.append(o)
            except IntegrityError:
                skipped.append(g.name)  # already rostered in that shift
        return Response({'items': [self.out(o) for o in made], 'skipped': skipped}, status=201)

    @action(detail=False, methods=['post'], url_path='copy')
    def copy(self, request):
        """Repeat one day's roster on another day (planned again)."""
        d = CopyIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        p = self.project(v['projectId'])
        made = 0
        for src in GuardDuty.objects.filter(project=p, date=v['fromDate']).select_related('post', 'guard'):
            if not src.guard.active or not src.post.active: continue
            try:
                with transaction.atomic():
                    self.stamp(GuardDuty(date=v['toDate'], shift=src.shift, post=src.post, guard=src.guard), p, src.site).save(); made += 1
            except IntegrityError: pass
        return Response({'created': made})

    @action(detail=True, methods=['post'], url_path='mark')
    def mark(self, request, pk=None):
        o = self._get(pk, 'mark')
        d = MarkIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, v['expectedVersion'])
        now = timezone.now()
        if v['status'] == 'on_duty':
            if o.status not in ('planned', 'absent'): raise DomainError('Already marked', code='INVALID_STATE', status=409)
            o.check_in_at = now
        elif v['status'] == 'relieved':
            if o.status != 'on_duty': raise DomainError('Mark the guard on duty first', code='INVALID_STATE', status=409)
            o.check_out_at, o.handover_notes = now, v['handoverNotes']
        elif o.status != 'planned': raise DomainError('Only a planned duty can be marked absent', code='INVALID_STATE', status=409)
        o.status = v['status']
        if v['remarks']: o.remarks = v['remarks']
        bump(o, request.user, ['status', 'check_in_at', 'check_out_at', 'handover_notes', 'remarks'])
        return Response(self.out(o))

    def destroy(self, request, pk=None):
        o = self._get(pk, 'edit')
        if o.status != 'planned': raise DomainError('Only a planned duty can be removed', code='INVALID_STATE', status=409)
        o.delete()
        return Response(status=204)


# ---------------------------------------------------------------- gate registers

class GateBase(Base):
    doc_type = ''

    def numbered(self, o, p):
        o.document_no = next_document_no(p.entity, self.doc_type)
        o.status, o.in_at = 'in', o.in_at or timezone.now()
        return o

    def gate_list(self, request, search_fields, header, row):
        q = request.query_params
        qs = self.listed()
        if q.get('status'): qs = qs.filter(status=q['status'])
        else: qs = qs.exclude(status__in=['expected', 'cancelled', 'no_show'])
        if q.get('date'):
            day = dt.date.fromisoformat(q['date'])
            qs = qs.filter(Q(in_at__date=day) | Q(status='in', in_at__date__lt=day))
        if q.get('search'):
            t = q['search'].strip(); cond = Q(document_no__icontains=t)
            for f in search_fields: cond |= Q(**{f'{f}__icontains': t})
            qs = qs.filter(cond)
        qs = qs.order_by('-in_at')[:1000]
        if q.get('export') == 'csv': return csv_response(self.resource, header, [row(self.out(o)) for o in qs])
        return None, [self.out(o) for o in qs]

    def checkout(self, request, pk, extra=lambda o, d: None):
        o = self._get(pk, 'checkout')
        check_version(o, request.data.get('expectedVersion'))
        if o.status != 'in': raise DomainError('Already marked out', code='INVALID_STATE', status=409)
        o.status, o.out_at = 'out', timezone.now()
        fields = ['status', 'out_at']
        fields += extra(o, request.data) or []
        bump(o, request.user, fields)
        audit(f'security.{self.resource}_out', o, actor=request.user, data={'no': o.document_no})
        return Response(self.out(o))

    def common(self, o):
        mins = int(((o.out_at or timezone.now()) - o.in_at).total_seconds() // 60) if o.in_at else 0
        return {**self.base_out(o), 'documentNo': o.document_no, 'status': o.status, 'inAt': o.in_at, 'outAt': o.out_at, 'post': ref(o.post),
                'entity': o.entity.code, 'place': o.project.code if o.project_id else 'Office',
                'minutesInside': mins, 'canCheckout': o.status == 'in' and self.can(o, 'checkout')}

    def place(self, v, act='create'):
        """Site gate (projectId) or head-office reception (entityId only)."""
        if v.get('projectId'): p = self.project(v['projectId'], act); return p.entity, p
        from core.models import LegalEntity
        e = LegalEntity.objects.filter(pk=v.get('entityId'), org=self.request.user.org).first() if v.get('entityId') else None
        if not e or not self.authz.check(self.resource, act, entity_id=e.pk).allowed:
            raise DomainError('Choose the office or project', field_errors={'entityId': ['Not allowed']})
        return e, None

    def stamp_at(self, o, entity, project, site=None):
        u = self.request.user
        o.org_id, o.entity, o.project, o.site, o.created_by, o.updated_by = u.org_id, entity, project, site, u, u
        return o


HOST_LABEL = {'coming': 'Coming to reception', 'send_up': 'Send them up', 'wait': 'Please wait 10 minutes', 'not_available': 'Not available now'}


class VisitorIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False, allow_null=True)
    entityId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    postId = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=120)
    mobile = serializers.RegexField(r'^[6-9][0-9]{9}$', required=False, allow_blank=True, default='', error_messages={'invalid': '10-digit mobile'})
    company = serializers.CharField(required=False, allow_blank=True, default='', max_length=160)
    purpose = serializers.ChoiceField(choices=VISIT_PURPOSES, default='meeting')
    hostId = serializers.UUIDField(required=False, allow_null=True)
    hostName = serializers.CharField(required=False, allow_blank=True, default='', max_length=120)
    people = serializers.IntegerField(min_value=1, max_value=200, default=1)
    idType = serializers.ChoiceField(choices=[''] + ID_TYPES, required=False, default='')
    idNumber = serializers.CharField(required=False, allow_blank=True, default='', max_length=30)
    vehicleNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=20)
    badgeNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=20)
    safetyBriefed = serializers.BooleanField(default=False)
    remarks = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)
    expectedAt = serializers.DateTimeField(required=False, allow_null=True)


class CheckinIn(Versioned):
    idType = serializers.ChoiceField(choices=[''] + ID_TYPES, required=False, default='')
    idNumber = serializers.CharField(required=False, allow_blank=True, default='', max_length=30)
    badgeNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=20)
    people = serializers.IntegerField(min_value=1, max_value=200, required=False)
    vehicleNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=20)
    safetyBriefed = serializers.BooleanField(default=False)


class RespondIn(Versioned):
    response = serializers.ChoiceField(choices=HOST_RESPONSES)
    note = serializers.CharField(required=False, allow_blank=True, default='', max_length=200)


class VisitorViewSet(GateBase):
    model, resource, doc_type = VisitorEntry, 'visitor_entry', 'VIS'
    related = ('entity', 'project', 'site', 'created_by', 'host', 'post', 'invited_by')

    def out(self, o):
        u = self.request.user
        return {**self.common(o), 'name': o.name, 'mobile': o.mobile, 'company': o.company, 'purpose': o.purpose, 'purposeLabel': label(o.purpose),
                'host': who(o.host) if o.host_id else o.host_name, 'hostId': str(o.host_id) if o.host_id else None, 'people': o.people, 'idType': o.id_type,
                'idLast4': o.id_last4, 'vehicleNo': o.vehicle_no, 'badgeNo': o.badge_no, 'safetyBriefed': o.safety_briefed, 'remarks': o.remarks,
                'expectedAt': o.expected_at, 'invitedBy': who(o.invited_by), 'hostResponse': o.host_response,
                'hostResponseLabel': HOST_LABEL.get(o.host_response, ''), 'hostNote': o.host_note, 'isHost': o.host_id == u.pk,
                'canCheckin': o.status == 'expected' and self.can(o, 'create'),
                'canCancel': o.status == 'expected' and (o.host_id == u.pk or o.invited_by_id == u.pk or self.can(o, 'edit'))}

    def listed(self):
        qs = super().listed()
        q = self.request.query_params
        if q.get('place') == 'office': qs = qs.filter(project__isnull=True)
        if q.get('status') == 'expected' and q.get('date'):
            qs = qs.filter(expected_at__date__lte=dt.date.fromisoformat(q['date']))  # today's and overdue expected guests
        return qs

    def list(self, request):
        q = request.query_params
        if q.get('status') == 'expected':
            rows = [self.out(o) for o in self.listed().filter(status='expected').order_by('expected_at')[:500]]
            return Response({'items': rows, 'purposes': opts(VISIT_PURPOSES), 'idTypes': opts(ID_TYPES), 'canCreate': self.may('create')})
        r = self.gate_list(request, ['name', 'mobile', 'company', 'vehicle_no', 'host_name'],
                           ['No', 'Place', 'In', 'Out', 'Visitor', 'Mobile', 'Company', 'Purpose', 'To meet', 'People', 'Vehicle', 'Badge', 'Safety briefing'],
                           lambda x: [x['documentNo'], x['place'], x['inAt'], x['outAt'], x['name'], x['mobile'], x['company'], x['purposeLabel'], x['host'],
                                      x['people'], x['vehicleNo'], x['badgeNo'], 'Yes' if x['safetyBriefed'] else 'No'])
        if not isinstance(r, tuple): return r
        return Response({'items': r[1], 'purposes': opts(VISIT_PURPOSES), 'idTypes': opts(ID_TYPES), 'canCreate': self.may('create')})

    def _own(self, pk):
        """Records the caller hosts or invited (no role grant needed)."""
        o = VisitorEntry.objects.filter(org=self.request.user.org, pk=pk).filter(Q(host=self.request.user) | Q(invited_by=self.request.user)).first()
        if o: return o
        return self._get(pk)

    def retrieve(self, request, pk=None): return Response(self.out(self._own(pk)))

    def _host(self, v):
        from iam.models import User
        return User.objects.filter(pk=v['hostId'], org=self.request.user.org, is_active=True).first() if v.get('hostId') else None

    def _tell_host(self, o):
        if not o.host_id or o.host_id == self.request.user.pk: return
        from notify.services import _add
        where = o.project.code if o.project_id else 'reception'
        _add(o.host, f'visitor:{o.pk}', 'alert', f'Your visitor has arrived: {o.name}', f"{o.company or label(o.purpose)} · at {where} — open to answer", '/my-visitors')

    @idempotent
    @transaction.atomic
    def create(self, request):
        """Reception / gate: a walk-in visitor (in now), or an expected guest when expectedAt is given."""
        d = VisitorIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        entity, p = self.place(v)
        expected = bool(v.get('expectedAt'))
        o = VisitorEntry(name=v['name'].strip(), mobile=v['mobile'], company=v['company'], purpose=v['purpose'], host=self._host(v), host_name=v['hostName'],
                         people=v['people'], id_type=v['idType'], id_last4=last4(v['idNumber']), vehicle_no=v['vehicleNo'].upper().replace(' ', ''),
                         badge_no=v['badgeNo'], safety_briefed=v['safetyBriefed'], remarks=v['remarks'],
                         post=self.post_of(p, v.get('postId')) if p else None, expected_at=v.get('expectedAt'))
        o = self.stamp_at(o, entity, p, self.site(p, v.get('siteId')) if p else None)
        o.document_no = next_document_no(entity, 'VIS')
        if expected: o.status = 'expected'
        else: o.status, o.in_at = 'in', timezone.now()
        o.save()
        if not expected: self._tell_host(o)
        audit('security.visitor_expected' if expected else 'security.visitor_in', o, actor=request.user, data={'no': o.document_no})
        return Response(self.out(o), status=201)

    @action(detail=False, methods=['post'], url_path='invite')
    @transaction.atomic
    def invite(self, request):
        """SEC-09 any staff member pre-registers their own guest (office or a project they work on); reception sees it under Expected."""
        from iam.models import RoleAssignment
        d = VisitorIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        if not v.get('expectedAt'): raise DomainError('When is the visitor coming?', field_errors={'expectedAt': ['Required']})
        u = request.user
        if u.party_id: raise DomainError('Only staff can invite visitors', code='FORBIDDEN', status=403)
        from core.models import LegalEntity
        if v.get('projectId'):
            p = Project.objects.filter(pk=v['projectId'], org=u.org).first(); entity = p.entity if p else None
        else:
            p, entity = None, LegalEntity.objects.filter(pk=v.get('entityId'), org=u.org).first()
        mine = RoleAssignment.objects.filter(RoleAssignment.active_q(), user=u, entity=entity)
        if p: mine = mine.filter(Q(all_projects=True) | Q(projects=p))
        if not entity or not mine.exists(): raise DomainError('Choose an office or project you work in', field_errors={'entityId': ['Not allowed']})
        o = VisitorEntry(name=v['name'].strip(), mobile=v['mobile'], company=v['company'], purpose=v['purpose'], host=u, invited_by=u, people=v['people'],
                         vehicle_no=v['vehicleNo'].upper().replace(' ', ''), remarks=v['remarks'], expected_at=v['expectedAt'], status='expected')
        o = self.stamp_at(o, entity, p)
        o.document_no = next_document_no(entity, 'VIS'); o.save()
        audit('security.visitor_invited', o, actor=u, data={'no': o.document_no})
        return Response(self.out(o), status=201)

    @action(detail=False, methods=['get'], url_path='mine')
    def mine(self, request):
        """My visitors: expected, inside and the last 30 days (host or inviter)."""
        u = request.user
        since = timezone.now() - dt.timedelta(days=30)
        qs = VisitorEntry.objects.filter(org=u.org).filter(Q(host=u) | Q(invited_by=u)).filter(
            Q(status__in=['expected', 'in']) | Q(created_at__gte=since)).select_related(*self.related).order_by('-created_at')[:200]
        return Response({'items': [self.out(o) for o in qs], 'purposes': opts(VISIT_PURPOSES), 'idTypes': opts(ID_TYPES), 'responses': [{'value': k, 'label': l} for k, l in HOST_LABEL.items()]})

    @action(detail=True, methods=['post'], url_path='checkin')
    @transaction.atomic
    def checkin(self, request, pk=None):
        o = self._get(pk, 'create')
        d = CheckinIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, v['expectedVersion'])
        if o.status != 'expected': raise DomainError('Already checked in', code='INVALID_STATE', status=409)
        o.status, o.in_at, o.safety_briefed = 'in', timezone.now(), v['safetyBriefed']
        if v['idNumber']: o.id_type, o.id_last4 = v['idType'], last4(v['idNumber'])
        if v['badgeNo']: o.badge_no = v['badgeNo']
        if v['vehicleNo']: o.vehicle_no = v['vehicleNo'].upper().replace(' ', '')
        if v.get('people'): o.people = v['people']
        bump(o, request.user, ['status', 'in_at', 'safety_briefed', 'id_type', 'id_last4', 'badge_no', 'vehicle_no', 'people'])
        self._tell_host(o)
        audit('security.visitor_in', o, actor=request.user, data={'no': o.document_no})
        return Response(self.out(o))

    @action(detail=True, methods=['post'], url_path='respond')
    def respond(self, request, pk=None):
        """The host answers reception from the bell / My visitors."""
        o = VisitorEntry.objects.filter(org=request.user.org, pk=pk, host=request.user).first()
        if not o: raise Http404
        d = RespondIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, v['expectedVersion'])
        if o.status not in ('expected', 'in'): raise DomainError('The visitor has left', code='INVALID_STATE', status=409)
        desk = o.updated_by if o.updated_by_id != request.user.pk else o.created_by
        o.host_response, o.host_note = v['response'], v['note']
        bump(o, request.user, ['host_response', 'host_note'])
        if desk and desk.pk != request.user.pk:
            from notify.services import _add
            _add(desk, f'visitor-reply:{o.pk}:{o.version}', 'alert', f'{who(request.user)}: {HOST_LABEL[v["response"]]}',
                 f'{o.name}{" — " + v["note"] if v["note"] else ""}', '/security/reception')
        return Response(self.out(o))

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        o = self._own(pk)
        check_version(o, request.data.get('expectedVersion'))
        if not self.out(o)['canCancel']: raise DomainError('Only an expected visit can be cancelled', code='INVALID_STATE', status=409)
        o.status = 'cancelled' if request.data.get('noShow') is not True else 'no_show'
        bump(o, request.user, ['status'])
        return Response(self.out(o))

    @action(detail=True, methods=['post'], url_path='out')
    def out_(self, request, pk=None): return self.checkout(request, pk)


class VehicleIn(serializers.Serializer):
    projectId = serializers.UUIDField()
    siteId = serializers.UUIDField(required=False, allow_null=True)
    postId = serializers.UUIDField(required=False, allow_null=True)
    vehicleNo = serializers.CharField(max_length=20)
    vehicleType = serializers.ChoiceField(choices=VEHICLE_TYPES, default='truck')
    purpose = serializers.ChoiceField(choices=VEHICLE_PURPOSES, default='material_in')
    driverName = serializers.CharField(required=False, allow_blank=True, default='', max_length=120)
    driverMobile = serializers.RegexField(r'^[6-9][0-9]{9}$', required=False, allow_blank=True, default='', error_messages={'invalid': '10-digit mobile'})
    transporter = serializers.CharField(required=False, allow_blank=True, default='', max_length=160)
    referenceNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=60)
    material = serializers.CharField(required=False, allow_blank=True, default='', max_length=200)
    sealNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=40)
    inOdometer = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    remarks = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)


class VehicleViewSet(GateBase):
    model, resource, doc_type = VehicleEntry, 'vehicle_entry', 'VEH'
    related = ('entity', 'project', 'site', 'created_by', 'post')

    def out(self, o):
        return {**self.common(o), 'vehicleNo': o.vehicle_no, 'vehicleType': o.vehicle_type, 'vehicleTypeLabel': label(o.vehicle_type), 'purpose': o.purpose,
                'purposeLabel': label(o.purpose), 'driverName': o.driver_name, 'driverMobile': o.driver_mobile, 'transporter': o.transporter,
                'referenceNo': o.reference_no, 'material': o.material, 'sealNo': o.seal_no, 'inOdometer': o.in_odometer, 'outChecked': o.out_checked,
                'outRemarks': o.out_remarks, 'remarks': o.remarks,
                'needsCheck': o.purpose in ('material_out', 'scrap_out') and not o.reference_no}

    def list(self, request):
        r = self.gate_list(request, ['vehicle_no', 'driver_name', 'transporter', 'reference_no', 'material'],
                           ['No', 'In', 'Out', 'Project', 'Vehicle', 'Type', 'Purpose', 'Driver', 'Mobile', 'Transporter', 'Challan / gate pass', 'Material',
                            'Seal', 'Load checked', 'Out remarks'],
                           lambda x: [x['documentNo'], x['inAt'], x['outAt'], x['project'], x['vehicleNo'], x['vehicleTypeLabel'], x['purposeLabel'],
                                      x['driverName'], x['driverMobile'], x['transporter'], x['referenceNo'], x['material'], x['sealNo'],
                                      'Yes' if x['outChecked'] else 'No', x['outRemarks']])
        if not isinstance(r, tuple): return r
        return Response({'items': r[1], 'types': opts(VEHICLE_TYPES), 'purposes': opts(VEHICLE_PURPOSES), 'canCreate': self.may('create')})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk)))

    @idempotent
    @transaction.atomic
    def create(self, request):
        d = VehicleIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        p = self.project(v['projectId'])
        no = v['vehicleNo'].upper().replace(' ', '').replace('-', '')
        if VehicleEntry.objects.filter(project=p, vehicle_no=no, status='in').exists():
            raise DomainError(f'{no} is already inside — mark it out first', field_errors={'vehicleNo': ['Already inside']})
        if v['purpose'] in ('material_out', 'scrap_out') and not v['referenceNo']:
            raise DomainError('Material going out needs the gate pass / challan number', field_errors={'referenceNo': ['Required for material out']})
        o = VehicleEntry(vehicle_no=no, vehicle_type=v['vehicleType'], purpose=v['purpose'], driver_name=v['driverName'], driver_mobile=v['driverMobile'],
                         transporter=v['transporter'], reference_no=v['referenceNo'], material=v['material'], seal_no=v['sealNo'],
                         in_odometer=v.get('inOdometer'), remarks=v['remarks'], post=self.post_of(p, v.get('postId')))
        o = self.numbered(self.stamp(o, p, self.site(p, v.get('siteId'))), p); o.save()
        audit('security.vehicle_in', o, actor=request.user, data={'no': o.document_no, 'vehicle': no})
        return Response(self.out(o), status=201)

    @action(detail=True, methods=['post'], url_path='out')
    def out_(self, request, pk=None):
        def extra(o, data):
            o.out_checked = bool(data.get('loadChecked'))
            o.out_remarks = str(data.get('remarks') or '')[:300]
            if o.purpose in ('material_out', 'scrap_out') and not o.out_checked:
                raise DomainError('Check the load against the gate pass before letting it out', field_errors={'loadChecked': ['Required']})
            return ['out_checked', 'out_remarks']
        return self.checkout(request, pk, extra)


# ---------------------------------------------------------------- courier / dak (SEC-10)

class CourierIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False, allow_null=True)
    entityId = serializers.UUIDField(required=False, allow_null=True)
    direction = serializers.ChoiceField(choices=['in', 'out'])
    item = serializers.ChoiceField(choices=COURIER_ITEMS, default='document')
    party = serializers.CharField(max_length=200)
    partyAddress = serializers.CharField(required=False, allow_blank=True, default='', max_length=500)
    courier = serializers.CharField(required=False, allow_blank=True, default='', max_length=80)
    docketNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=60)
    pieces = serializers.IntegerField(min_value=1, max_value=500, default=1)
    subject = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)
    employeeId = serializers.UUIDField(required=False, allow_null=True)
    department = serializers.CharField(required=False, allow_blank=True, default='', max_length=80)
    cost = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True, min_value=Decimal('0'))
    remarks = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)


class HandIn(Versioned):
    handedTo = serializers.CharField(required=False, allow_blank=True, default='', max_length=120)


class CourierViewSet(GateBase):
    model, resource = CourierEntry, 'courier_entry'
    related = ('entity', 'project', 'site', 'created_by', 'employee')

    def out(self, o):
        inward = o.direction == 'in'
        return {**self.base_out(o), 'documentNo': o.document_no, 'status': o.status, 'statusLabel': label(o.status), 'direction': o.direction,
                'item': o.item, 'itemLabel': label(o.item), 'party': o.party, 'partyAddress': o.party_address, 'courier': o.courier, 'docketNo': o.docket_no,
                'pieces': o.pieces, 'subject': o.subject, 'employee': who(o.employee), 'employeeId': str(o.employee_id) if o.employee_id else None,
                'department': o.department, 'at': o.at, 'handedAt': o.handed_at, 'handedTo': o.handed_to, 'cost': str(o.cost) if o.cost is not None else None,
                'remarks': o.remarks, 'place': o.project.code if o.project_id else 'Office',
                'canHand': o.status in ('received', 'dispatched') and self.can(o, 'handover'), 'handLabel': 'Hand over' if inward else 'Mark delivered'}

    def list(self, request):
        q = request.query_params
        qs = self.listed()
        if q.get('direction'): qs = qs.filter(direction=q['direction'])
        if q.get('pending') == '1': qs = qs.filter(status__in=['received', 'dispatched'])
        if q.get('search'):
            t = q['search'].strip()
            qs = qs.filter(Q(document_no__icontains=t) | Q(party__icontains=t) | Q(docket_no__icontains=t) | Q(subject__icontains=t))
        rows = [self.out(o) for o in qs.order_by('-at')[:1000]]
        if q.get('export') == 'csv':
            return csv_response('courier-register', ['No', 'In / out', 'Date', 'Item', 'From / to', 'Courier', 'Docket', 'Pieces', 'Subject', 'Employee',
                                                     'Department', 'Handed over / delivered', 'To', 'Cost', 'State'],
                                [[r['documentNo'], 'Inward' if r['direction'] == 'in' else 'Outward', r['at'], r['itemLabel'], r['party'], r['courier'], r['docketNo'],
                                  r['pieces'], r['subject'], r['employee'], r['department'], r['handedAt'], r['handedTo'], r['cost'], r['statusLabel']] for r in rows])
        return Response({'items': rows, 'itemTypes': opts(COURIER_ITEMS), 'couriers': COURIER_COMPANIES, 'canCreate': self.may('create')})

    @idempotent
    @transaction.atomic
    def create(self, request):
        d = CourierIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        entity, p = self.place(v)
        from iam.models import User
        emp = User.objects.filter(pk=v['employeeId'], org=request.user.org, is_active=True).first() if v.get('employeeId') else None
        if v['direction'] == 'in' and not emp and not v['department']:
            raise DomainError('Whom is it for? Choose the person or write the department', field_errors={'employeeId': ['Required']})
        o = CourierEntry(direction=v['direction'], item=v['item'], party=v['party'].strip(), party_address=v['partyAddress'], courier=v['courier'],
                         docket_no=v['docketNo'].strip(), pieces=v['pieces'], subject=v['subject'], employee=emp, department=v['department'],
                         cost=v.get('cost'), remarks=v['remarks'], at=timezone.now(), status='received' if v['direction'] == 'in' else 'dispatched')
        o = self.stamp_at(o, entity, p)
        o.document_no = next_document_no(entity, 'DAK'); o.save()
        if o.direction == 'in' and emp and emp.pk != request.user.pk:
            from notify.services import _add
            _add(emp, f'courier:{o.pk}', 'alert', f'Courier for you at reception: {label(o.item)}', f'From {o.party}{" · " + o.courier if o.courier else ""}', '/my-visitors')
        audit('security.courier_' + o.direction, o, actor=request.user, data={'no': o.document_no})
        return Response(self.out(o), status=201)

    @action(detail=True, methods=['post'], url_path='handover')
    def handover(self, request, pk=None):
        o = self._get(pk, 'handover')
        d = HandIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, v['expectedVersion'])
        if o.status not in ('received', 'dispatched'): raise DomainError('Already done', code='INVALID_STATE', status=409)
        o.status = 'handed_over' if o.direction == 'in' else 'delivered'
        o.handed_at, o.handed_to = timezone.now(), v['handedTo'] or (who(o.employee) if o.direction == 'in' else '')
        bump(o, request.user, ['status', 'handed_at', 'handed_to'])
        return Response(self.out(o))

    @action(detail=False, methods=['get'], url_path='mine')
    def mine(self, request):
        u = request.user
        qs = CourierEntry.objects.filter(org=u.org, employee=u).select_related(*self.related).order_by('-at')[:100]
        return Response({'items': [self.out(o) for o in qs]})


# ---------------------------------------------------------------- patrol

class ScanIn(serializers.Serializer):
    postId = serializers.UUIDField(required=False, allow_null=True)
    qr = serializers.CharField(required=False, allow_blank=True, default='', max_length=40)
    guardId = serializers.UUIDField(required=False, allow_null=True)
    allOk = serializers.BooleanField(default=True)
    note = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)


class PatrolViewSet(Base):
    model, resource = PatrolScan, 'patrol_round'
    related = ('entity', 'project', 'site', 'created_by', 'post', 'guard')

    def out(self, o):
        return {**self.base_out(o), 'post': ref(o.post), 'guard': ref(o.guard), 'scannedAt': o.scanned_at, 'byQr': o.by_qr, 'allOk': o.all_ok, 'note': o.note}

    def list(self, request):
        q = request.query_params
        day = dt.date.fromisoformat(q['date']) if q.get('date') else business_date()
        qs = self.listed().filter(scanned_at__date__gte=day - dt.timedelta(days=1), scanned_at__date__lte=day)
        if q.get('issues') == '1': qs = qs.filter(all_ok=False)
        return Response({'items': [self.out(o) for o in qs.order_by('-scanned_at')[:500]], 'canCreate': self.may('create')})

    @idempotent
    def create(self, request):
        d = ScanIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        post = GuardPost.objects.filter(org=request.user.org, active=True).filter(qr=v['qr']).first() if v['qr'] else \
            GuardPost.objects.filter(org=request.user.org, pk=v.get('postId')).first() if v.get('postId') else None
        if not post: raise DomainError('Unknown checkpoint — scan the QR on the wall or choose the point', field_errors={'postId': ['Required']})
        p = self.project(post.project_id)
        o = self.stamp(PatrolScan(post=post, guard=self.guard(p, v.get('guardId')), scanned_at=timezone.now(), by_qr=bool(v['qr']), all_ok=v['allOk'],
                                  note=v['note']), p, post.site)
        o.save()
        if not o.all_ok:
            _alert(p, f'patrol:{o.pk}', f'Patrol issue at {post.name}', o.note or 'Guard reported a problem on the round', '/security/patrol')
        return Response(self.out(o), status=201)


# ---------------------------------------------------------------- incidents

def _alert(project, key, title, body, link):
    """Notify the project's security officers and project managers (bell; mail per their notification settings)."""
    from iam.models import RoleAssignment
    from notify.services import _add
    q = RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=['SECURITY_OFFICER', 'PROJECT_MANAGER'], entity_id=project.entity_id)
    q = q.filter(Q(all_projects=True) | Q(projects=project)).select_related('user').distinct()
    for a in q:
        if a.user.is_active: _add(a.user, f'{key}:{a.user_id}', 'alert', title, body, link, 'danger')


class IncidentIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    postId = serializers.UUIDField(required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=INCIDENT_TYPES, default='other')
    severity = serializers.ChoiceField(choices=SEVERITIES, default='medium')
    occurredAt = serializers.DateTimeField(required=False)
    location = serializers.CharField(required=False, allow_blank=True, default='', max_length=200)
    description = serializers.CharField(max_length=8000)
    peopleInvolved = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)
    lossAmount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True, min_value=Decimal('0'))
    policeInformed = serializers.BooleanField(default=False)
    firNo = serializers.CharField(required=False, allow_blank=True, default='', max_length=60)
    expectedVersion = serializers.IntegerField(required=False, min_value=1)


class IncidentAct(Versioned):
    action = serializers.ChoiceField(choices=['investigate', 'close', 'reopen'])
    actionTaken = serializers.CharField(required=False, allow_blank=True, default='', max_length=8000)


class IncidentViewSet(Base):
    model, resource = Incident, 'security_incident'
    related = ('entity', 'project', 'site', 'created_by', 'post', 'closed_by')

    def out(self, o, full=False):
        acts = []
        if o.status == 'open' and self.can(o, 'investigate'): acts.append('investigate')
        if o.status in ('open', 'investigating') and self.can(o, 'close'): acts.append('close')
        if o.status == 'closed' and self.can(o, 'close'): acts.append('reopen')
        return {**self.base_out(o), 'documentNo': o.document_no, 'status': o.status, 'kind': o.kind, 'kindLabel': label(o.kind), 'severity': o.severity,
                'occurredAt': o.occurred_at, 'location': o.location, 'post': ref(o.post), 'description': o.description, 'peopleInvolved': o.people_involved,
                'lossAmount': str(o.loss_amount) if o.loss_amount is not None else None, 'policeInformed': o.police_informed, 'firNo': o.fir_no,
                'actionTaken': o.action_taken, 'closedAt': o.closed_at, 'closedBy': who(o.closed_by), 'actions': acts,
                'canEdit': o.status != 'closed' and self.can(o, 'edit')}

    def list(self, request):
        q = request.query_params
        qs = self.listed()
        if q.get('status') == 'active': qs = qs.exclude(status='closed')
        elif q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('severity'): qs = qs.filter(severity=q['severity'])
        if q.get('search'):
            t = q['search'].strip(); qs = qs.filter(Q(document_no__icontains=t) | Q(description__icontains=t) | Q(location__icontains=t))
        rows = [self.out(o) for o in qs.order_by('-occurred_at')[:1000]]
        if q.get('export') == 'csv':
            return csv_response('security-incidents', ['No', 'When', 'Project', 'Type', 'Severity', 'Location', 'Description', 'Loss (₹)', 'Police', 'FIR', 'Action taken', 'State'],
                                [[r['documentNo'], r['occurredAt'], r['project'], r['kindLabel'], label(r['severity']), r['location'], r['description'], r['lossAmount'],
                                  'Yes' if r['policeInformed'] else 'No', r['firNo'], r['actionTaken'], label(r['status'])] for r in rows])
        return Response({'items': rows, 'kinds': opts(INCIDENT_TYPES), 'severities': opts(SEVERITIES), 'canCreate': self.may('create')})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @idempotent
    @transaction.atomic
    def create(self, request):
        d = IncidentIn(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        p = self.project(v.get('projectId'))
        when = v.get('occurredAt') or timezone.now()
        if when > timezone.now() + dt.timedelta(minutes=5): raise DomainError('Time cannot be in the future', field_errors={'occurredAt': ['Future time']})
        o = Incident(kind=v['kind'], severity=v['severity'], occurred_at=when, location=v['location'], post=self.post_of(p, v.get('postId')),
                     description=v['description'], people_involved=v['peopleInvolved'], loss_amount=v.get('lossAmount'), police_informed=v['policeInformed'],
                     fir_no=v['firNo'])
        o = self.stamp(o, p, self.site(p, v.get('siteId')))
        o.document_no, o.status = next_document_no(p.entity, 'SIR'), 'open'
        o.save()
        audit('security.incident_reported', o, actor=request.user, data={'no': o.document_no, 'kind': o.kind, 'severity': o.severity})
        _alert(p, f'incident:{o.pk}', f"{label(o.severity)} incident: {label(o.kind)} at {p.code}", o.description[:200], f'/security/incidents/{o.pk}')
        return Response(self.out(o, True), status=201)

    def partial_update(self, request, pk=None):
        o = self._get(pk, 'edit')
        if o.status == 'closed': raise DomainError('A closed incident cannot be edited — reopen it first', code='INVALID_STATE', status=409)
        d = IncidentIn(data=request.data, partial=True); d.is_valid(raise_exception=True); v = d.validated_data
        check_version(o, request.data.get('expectedVersion'))
        for k, f in [('kind', 'kind'), ('severity', 'severity'), ('occurredAt', 'occurred_at'), ('location', 'location'), ('description', 'description'),
                     ('peopleInvolved', 'people_involved'), ('lossAmount', 'loss_amount'), ('policeInformed', 'police_informed'), ('firNo', 'fir_no')]:
            if k in v: setattr(o, f, v[k])
        bump(o, request.user, ['kind', 'severity', 'occurred_at', 'location', 'description', 'people_involved', 'loss_amount', 'police_informed', 'fir_no'])
        return Response(self.out(o, True))

    @action(detail=True, methods=['post'], url_path='transitions')
    def transitions(self, request, pk=None):
        o = self._get(pk)
        d = IncidentAct(data=request.data); d.is_valid(raise_exception=True); v = d.validated_data
        if v['action'] not in self.out(o)['actions']: raise DomainError('Not allowed now', code='FORBIDDEN', status=403)
        check_version(o, v['expectedVersion'])
        if v['action'] == 'close':
            if not (v['actionTaken'] or o.action_taken).strip():
                raise DomainError('Write the action taken before closing', field_errors={'actionTaken': ['Required']})
            o.action_taken = v['actionTaken'] or o.action_taken
            o.status, o.closed_at, o.closed_by = 'closed', timezone.now(), request.user
        elif v['action'] == 'investigate':
            o.status = 'investigating'
            if v['actionTaken']: o.action_taken = v['actionTaken']
        else:
            o.status, o.closed_at, o.closed_by = 'investigating', None, None
        bump(o, request.user, ['status', 'action_taken', 'closed_at', 'closed_by'])
        audit(f"security.incident_{v['action']}", o, actor=request.user, data={'no': o.document_no})
        return Response(self.out(o, True))


# ---------------------------------------------------------------- dashboard

class DashboardViewSet(ScopedViewSetMixin, viewsets.ViewSet):
    resource = 'security_mis'

    def list(self, request):
        org, now, today = request.user.org, timezone.now(), business_date()
        a = self.authz
        scoped = lambda model, res: model.objects.filter(org=org).filter(a.scope_q(res, 'list'))
        pq = request.query_params.get('project')
        f = (lambda qs: qs.filter(project_id=pq)) if pq else (lambda qs: qs)
        visitors = f(scoped(VisitorEntry, 'visitor_entry'))
        vehicles = f(scoped(VehicleEntry, 'vehicle_entry'))
        duties = f(scoped(GuardDuty, 'guard_duty')).filter(date=today)
        posts = f(scoped(GuardPost, 'security_post')).filter(active=True)
        incidents = f(scoped(Incident, 'security_incident'))
        scans = f(scoped(PatrolScan, 'patrol_round'))
        shift = 'day' if 8 <= timezone.localtime(now).hour < 20 else 'night'
        need = sum(p.guards_day if shift == 'day' else p.guards_night for p in posts.exclude(kind='checkpoint'))
        on = duties.filter(shift__in=[shift, 'general'], status='on_duty').count()
        last = {}
        for pid, at in scans.filter(scanned_at__gte=now - dt.timedelta(days=2)).values_list('post_id', 'scanned_at'):
            last[pid] = max(at, last.get(pid, at))
        cps = [{'id': str(p.pk), 'name': p.name, 'project': p.project.code if p.project_id else None, 'lastScan': last.get(p.pk),
                'missed': not last.get(p.pk) or now - last[p.pk] > dt.timedelta(hours=PATROL_GAP_HOURS)}
               for p in posts.filter(kind='checkpoint').select_related('project')]
        open_inc = incidents.exclude(status='closed')
        return Response({
            'expectedToday': visitors.filter(status='expected', expected_at__date__lte=today).count(),
            'couriersPending': f(scoped(CourierEntry, 'courier_entry')).filter(status='received').count(),
            'shift': shift, 'visitorsInside': visitors.filter(status='in').count(), 'visitorsToday': visitors.filter(in_at__date=today).count(),
            'vehiclesInside': vehicles.filter(status='in').count(), 'vehiclesToday': vehicles.filter(in_at__date=today).count(),
            'guardsRequired': need, 'guardsOnDuty': on, 'absentToday': duties.filter(status='absent').count(),
            'plannedNotMarked': duties.filter(status='planned').count(),
            'openIncidents': open_inc.count(), 'seriousOpen': open_inc.filter(severity__in=['high', 'critical']).count(),
            'checkpoints': cps, 'missedCheckpoints': sum(1 for c in cps if c['missed']), 'patrolGapHours': PATROL_GAP_HOURS,
            'recentIncidents': [{'id': str(i.pk), 'documentNo': i.document_no, 'kind': label(i.kind), 'severity': i.severity, 'occurredAt': i.occurred_at,
                                 'status': i.status, 'project': i.project.code if i.project_id else None}
                                for i in incidents.select_related('project').order_by('-occurred_at')[:6]],
            'longStay': [{'id': str(x.pk), 'vehicleNo': x.vehicle_no, 'inAt': x.in_at, 'project': x.project.code if x.project_id else None}
                         for x in vehicles.filter(status='in', in_at__lt=now - dt.timedelta(hours=12)).select_related('project')[:10]],
        })
