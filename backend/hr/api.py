"""HR scoped API (HR-01 / 02 / 04 / 14). Out-of-scope records are concealed (404); every write carries expectedVersion.

Employee payloads carry only the field sections the caller may read (roster · personal · pay); Aadhaar is always masked.
"""
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
import io

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import LegalEntity, Project, Site
from core.services import DomainError, business_date
from iam.models import User
from sales.api import csv_response, files as file_list
from workflow import engine
from . import access as acc
from . import services as svc
from .models import (Employee, EmployeeChange, Separation, EmployeeDocument, Transfer, Vacancy, Candidate, EMPLOYMENT_TYPES, DEPARTMENTS, GRADES,
                     GENDERS, EXIT_TYPES, CHANGE_KINDS, CHANGE_FIELDS, DOC_TYPES, STAGES, SOURCES, ROUND_RESULTS, ROUND_MODES)

s = svc.s
M = dict(max_digits=12, decimal_places=2)
DEPT_LABEL = {'qa_qc': 'QA / QC', 'hr_admin': 'HR & Admin', 'it': 'IT'}


def user_ref(u): return {'id': str(u.pk), 'name': svc.who(u)} if u else None
def emp_ref(e):
    return {'id': str(e.pk), 'code': e.code, 'name': e.name, 'designation': e.designation, 'department': e.department, 'status': e.status} if e else None
def doc_ref(o): return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status} if o else None
def doc_rows(docs):
    """Employee page document list: scanned-copy count and any Google Form / Drive link from the notes, so HR sees what still needs a file."""
    import re
    from files.models import FileObject
    docs = list(docs)
    lists = {}
    for oid, fid, name, ctype in FileObject.objects.filter(owner_type='hr.employeedocument', owner_id__in=[d.pk for d in docs], is_current=True,
                                                         is_removed=False, status='complete').order_by('created_at').values_list('owner_id', 'pk', 'filename', 'content_type'):
        lists.setdefault(oid, []).append({'id': str(fid), 'filename': name, 'contentType': ctype})
    return [{**doc_ref(x), 'docType': x.doc_type, 'title': x.title or DOC_TYPES.get(x.doc_type, ('',))[0], 'docNumber': x.doc_number, 'validTo': x.valid_to,
             'revision': x.revision, 'state': svc.doc_state(x), 'version': x.version, 'files': len(lists.get(x.pk, [])), 'fileList': lists.get(x.pk, []),
             'links': re.findall(r'https?://[^\s,]+', x.notes or '')[:4], 'editable': x.status in ('draft', 'returned', 'rejected', 'in_review')} for x in docs]


def proj_ref(p): return {'id': str(p.pk), 'code': p.code, 'name': p.name} if p else None
def site_ref(x): return {'id': str(x.pk), 'code': x.code, 'name': x.name} if x else None


class Act(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.CharField(max_length=20)
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')


class Base(ScopedViewSetMixin, viewsets.ViewSet):
    model = None
    related = ('entity', 'project', 'site', 'created_by')
    serializer = None
    create_fn = update_fn = transition_fn = None

    def qs(self): return self.model.objects.filter(org=self.request.user.org).select_related(*self.related)

    def scope_filter(self, qs, action='view'):
        qs = qs.filter(acc.visible_q(self.authz, self.resource, action)).distinct()
        p = self.request.query_params
        if p.get('entity'): qs = qs.filter(entity_id=p['entity'])
        if p.get('project'): qs = qs.filter(project_id=p['project'])
        return qs

    def _get(self, pk):
        try: obj = self.scope_filter(self.qs()).filter(pk=pk).first()
        except (ValueError, TypeError, DjangoValidationError): raise Http404
        if not obj: raise Http404
        return obj

    def filtered(self, act='view'):
        qs = self.scope_filter(self.qs(), act)
        q = self.request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('employee') and hasattr(self.model, 'employee'): qs = qs.filter(employee_id=q['employee'])
        if q.get('open'): qs = qs.filter(status__in=['draft', 'returned', 'in_review', 'approved'])
        term = q.get('search', '').strip()
        if term: qs = qs.filter(self.search_q(term))
        return qs.order_by('-created_at', 'pk')

    def search_q(self, term):
        return Q(document_no__icontains=term) | Q(employee__code__icontains=term) | Q(employee__first_name__icontains=term) | Q(employee__last_name__icontains=term)

    def common(self, o):
        return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status, 'version': o.version, 'entityId': str(o.entity_id), 'entity': o.entity.name,
                'projectId': str(o.project_id) if o.project_id else None, 'project': o.project.name if o.project_id else None,
                'projectCode': o.project.code if o.project_id else None, 'siteId': str(o.site_id) if o.site_id else None,
                'site': o.site.code if o.site_id else None, 'createdBy': svc.who(o.created_by), 'createdAt': o.created_at,
                'effectiveDate': o.effective_date, 'permittedTransitions': svc.transitions(o, self.authz, self.request.user),
                'canEdit': svc.can_edit(o, self.authz, self.request.user), 'canDelete': self.can_delete(o)}

    DELETABLE = svc.EDITABLE + ('cancelled',)

    def can_delete(self, o):
        # ⭐ a draft / returned / rejected / cancelled record can be deleted by its maker or by HR admin (employee delete right)
        return o.status in self.DELETABLE and (o.created_by_id == self.request.user.pk or self.authz.check('employee', 'delete', entity_id=o.entity_id).allowed)

    @transaction.atomic
    def destroy(self, request, pk=None):
        from django.db.models import ProtectedError
        from core.services import audit
        o = self._get(pk)
        if not self.can_delete(o):
            raise DomainError('Only a draft, returned, rejected or cancelled record can be deleted — by its maker or HR' if o.status not in self.DELETABLE else 'Not permitted', code='NOT_DELETABLE', status=409)
        try: engine.cancel(o)
        except Exception: pass  # no open workflow
        label = o.document_no
        try: o.delete()
        except ProtectedError: raise DomainError('Other records depend on this one — cancel it instead', code='LINKED', status=409)
        audit(f'{self.resource}.deleted', actor=request.user, org_id=o.org_id, object_type=o._meta.label_lower, object_id=str(pk), reason=str(request.data.get('reason') or ''), data={'documentNo': label})
        return Response(status=204)

    def row(self, o): return {**self.common(o), 'employee': emp_ref(o.employee)}

    def detail_extra(self, o): return {'approvals': engine.history(o), 'files': file_list(o)}

    def out(self, o, detail=False):
        d = self.row(o)
        if detail: d.update(self.detail_extra(o))
        return d

    def place(self, d):
        org = self.request.user.org
        for key, field in (('projectId', 'project'), ('toProjectId', 'to_project')):
            if key in d:
                pk = d.pop(key)
                d[field] = Project.objects.filter(pk=pk, org=org).first() if pk else None
                if pk and not d[field]: raise DomainError('Unknown project', field_errors={key: ['Invalid']})
        for key, field in (('siteId', 'site'), ('toSiteId', 'to_site')):
            if key in d:
                pk = d.pop(key)
                d[field] = Site.objects.filter(pk=pk, project__org=org).first() if pk else None
                if pk and not d[field]: raise DomainError('Unknown site', field_errors={key: ['Invalid']})
        return d

    def employee(self, pk, act='view'):
        e = Employee.objects.filter(pk=pk, org=self.request.user.org).select_related('entity', 'project', 'site', 'user').first() if pk else None
        if not e or not acc.can(self.authz, 'employee', act, e): raise DomainError('Unknown employee', field_errors={'employeeId': ['Invalid']})
        return e

    def entity(self, pk, act='create_draft'):
        e = LegalEntity.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
        if not e: raise DomainError('Choose the company', field_errors={'entityId': ['Required']})
        return e

    def resolve(self, d): return self.place(d)

    def list(self, request):
        qs = self.filtered()
        if not request.query_params.get('status') and not request.query_params.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(x) for x in qs[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None):
        svc.apply_due()
        return Response(self.out(self._get(pk), True))

    @transaction.atomic
    def create(self, request):
        r = self._create(request)
        self._get(r.data['id'])
        return r

    @idempotent
    def _create(self, request):
        ser = self.serializer(data=request.data); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data))
        return Response(self.out(self.do_create(request, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = self.serializer(data=request.data, partial=True); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data))
        version = d.pop('expectedVersion', None)
        o = type(self).update_fn(request.user, self.authz, self._get(pk), version, d)
        return Response(self.out(self._get(o.pk), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        o = type(self).transition_fn(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(o.pk), True))

    export_head = ['Document', 'Employee ID', 'Employee', 'Status', 'Effective']

    def export_row(self, o):
        e = getattr(o, 'employee', None)
        return [o.document_no, e.code if e else '', e.name if e else '', o.status, o.effective_date or '']

    @action(detail=False, methods=['get'])
    def export(self, request):
        return csv_response(self.resource.replace('_', '-'), self.export_head, [self.export_row(o) for o in self.filtered('export').exclude(status='cancelled')[:5000]])

    def entities(self, act='create_draft'):
        out = []
        for e in LegalEntity.objects.filter(org=self.request.user.org, is_active=True):
            if self.authz.check(self.resource, act, entity_id=e.pk).allowed: out.append({'id': str(e.pk), 'name': e.name})
        return out

    def projects(self):
        eids = [g.entity_id for g in self.authz.grantables]
        return [{'id': str(p.pk), 'code': p.code, 'name': p.name, 'entityId': str(p.entity_id),
                 'sites': [site_ref(x) for x in p.sites.filter(is_active=True)]}
                for p in Project.objects.filter(org=self.request.user.org, entity_id__in=eids).exclude(status='closed').order_by('code')]

    def employees(self, statuses=('active', 'notice')):
        qs = Employee.objects.filter(org=self.request.user.org, status__in=statuses).filter(acc.visible_q(self.authz, 'employee')).distinct().order_by('code')
        return [{**emp_ref(e), 'entityId': str(e.entity_id), 'projectId': str(e.project_id) if e.project_id else None,
                 'siteId': str(e.site_id) if e.site_id else None, 'supervisorId': str(e.supervisor_id) if e.supervisor_id else None}
                for e in qs.select_related('project')[:2000]]


def plain_fn(fn): return staticmethod(fn)


# ---- HR-01 employees -----------------------------------------------------------------------------------------------------
class EmployeeIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    supervisorId = serializers.UUIDField(required=False, allow_null=True)
    userId = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=30, required=False, allow_blank=True)
    firstName = serializers.CharField(max_length=80, source='first_name', required=False)
    lastName = serializers.CharField(max_length=80, source='last_name', required=False, allow_blank=True)
    designation = serializers.CharField(max_length=120, required=False)
    department = serializers.ChoiceField(choices=DEPARTMENTS, required=False)
    grade = serializers.ChoiceField(choices=[''] + GRADES, required=False, allow_blank=True)
    employmentType = serializers.ChoiceField(choices=EMPLOYMENT_TYPES, source='employment_type', required=False)
    dateOfJoining = serializers.DateField(source='date_of_joining', required=False)
    probationEnd = serializers.DateField(source='probation_end', required=False, allow_null=True)
    contractEnd = serializers.DateField(source='contract_end', required=False, allow_null=True)
    workLocation = serializers.CharField(max_length=160, source='work_location', required=False, allow_blank=True)
    mobile = serializers.CharField(max_length=15, required=False, allow_blank=True)
    officialEmail = serializers.EmailField(source='official_email', required=False, allow_blank=True)
    personalEmail = serializers.EmailField(source='personal_email', required=False, allow_blank=True)
    dateOfBirth = serializers.DateField(source='date_of_birth', required=False, allow_null=True)
    gender = serializers.ChoiceField(choices=[''] + GENDERS, required=False, allow_blank=True)
    maritalStatus = serializers.CharField(max_length=10, source='marital_status', required=False, allow_blank=True)
    bloodGroup = serializers.CharField(max_length=5, source='blood_group', required=False, allow_blank=True)
    fatherName = serializers.CharField(max_length=120, source='father_name', required=False, allow_blank=True)
    address = serializers.CharField(max_length=500, required=False, allow_blank=True)
    emergencyName = serializers.CharField(max_length=120, source='emergency_name', required=False, allow_blank=True)
    emergencyPhone = serializers.CharField(max_length=15, source='emergency_phone', required=False, allow_blank=True)
    emergencyRelation = serializers.CharField(max_length=40, source='emergency_relation', required=False, allow_blank=True)
    qualification = serializers.CharField(max_length=200, required=False, allow_blank=True)
    qualificationYear = serializers.IntegerField(source='qualification_year', required=False, allow_null=True)
    pan = serializers.CharField(max_length=10, required=False, allow_blank=True)
    aadhaar = serializers.CharField(max_length=14, required=False, allow_blank=True)
    uan = serializers.CharField(max_length=12, required=False, allow_blank=True)
    esicNo = serializers.CharField(max_length=17, source='esic_no', required=False, allow_blank=True)
    bankName = serializers.CharField(max_length=80, source='bank_name', required=False, allow_blank=True)
    bankAccount = serializers.CharField(max_length=20, source='bank_account', required=False, allow_blank=True)
    ifsc = serializers.CharField(max_length=11, required=False, allow_blank=True)
    ctcAnnual = serializers.DecimalField(**M, source='ctc_annual', required=False)
    basicMonthly = serializers.DecimalField(**M, source='basic_monthly', required=False)
    hraMonthly = serializers.DecimalField(**M, source='hra_monthly', required=False)
    conveyanceMonthly = serializers.DecimalField(**M, source='conveyance_monthly', required=False)
    specialMonthly = serializers.DecimalField(**M, source='special_monthly', required=False)
    otherMonthly = serializers.DecimalField(**M, source='other_monthly', required=False)
    pfApplicable = serializers.BooleanField(source='pf_applicable', required=False)
    pfWageCeiling = serializers.BooleanField(source='pf_wage_ceiling', required=False)
    esiApplicable = serializers.BooleanField(source='esi_applicable', required=False)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class EmployeeViewSet(Base):
    resource = 'employee'
    model = Employee
    related = ('entity', 'project', 'site', 'created_by', 'supervisor', 'user')
    serializer = EmployeeIn
    update_fn = plain_fn(svc.employee_update)
    transition_fn = plain_fn(svc.employee_transition)

    def search_q(self, term):
        return Q(code__icontains=term) | Q(first_name__icontains=term) | Q(last_name__icontains=term) | Q(designation__icontains=term) | Q(mobile__icontains=term)

    def scope_filter(self, qs, action='view'):
        qs = super().scope_filter(qs, action)
        return qs.filter(acc.employee_q(self.authz)).distinct() if action == 'view' else qs

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('department'): qs = qs.filter(department=q['department'])
        if q.get('supervisor'): qs = qs.filter(supervisor_id=q['supervisor'])
        if q.get('type'): qs = qs.filter(employment_type=q['type'])
        if q.get('current'): qs = qs.filter(status__in=['active', 'notice'])
        # ERP login: has one / none yet / no email to create one with
        if q.get('login') == 'yes': qs = qs.filter(user__isnull=False)
        elif q.get('login') == 'no': qs = qs.filter(user__isnull=True)
        elif q.get('login') == 'noemail': qs = qs.filter(user__isnull=True, official_email='', personal_email='')
        return qs.order_by('code')

    def resolve(self, d):
        d = self.place(d)
        org = self.request.user.org
        if 'supervisorId' in d:
            pk = d.pop('supervisorId')
            d['supervisor'] = Employee.objects.filter(pk=pk, org=org).first() if pk else None
            if pk and not d['supervisor']: raise DomainError('Unknown supervisor', field_errors={'supervisorId': ['Invalid']})
        if 'userId' in d:
            pk = d.pop('userId')
            d['user'] = User.objects.filter(pk=pk, org=org, is_active=True, party_id__isnull=True).first() if pk else None
            if pk and not d['user']: raise DomainError('Choose an active internal login', field_errors={'userId': ['Invalid']})
        return d

    def do_create(self, request, d):
        return svc.employee_create(request.user, self.authz, self.entity(d.pop('entityId', None)), d)

    def out(self, e, detail=False):
        sec = acc.sections(self.authz, e)
        d = {**self.common(e), 'code': e.code, 'name': e.name, 'firstName': e.first_name, 'lastName': e.last_name, 'designation': e.designation,
             'department': e.department, 'grade': e.grade, 'employmentType': e.employment_type, 'dateOfJoining': e.date_of_joining,
             'probationEnd': e.probation_end, 'contractEnd': e.contract_end, 'supervisor': emp_ref(e.supervisor), 'workLocation': e.work_location,
             'mobile': e.mobile, 'officialEmail': e.official_email, 'user': user_ref(e.user), 'hasEmail': bool(e.official_email or e.personal_email), 'exitDate': e.exit_date, 'exitType': e.exit_type,
             'isSelf': acc.is_self(self.authz, e), 'sections': [k for k, v in sec.items() if v],
             'canLinkUser': e.status in ('active', 'notice') and acc.can(self.authz, 'employee', 'link_user', e),
             'canDelete': acc.can(self.authz, 'employee', 'delete', e) and e.user_id != self.request.user.pk,
             'canCorrect': svc.can_correct(self.authz, e), 'suggestedProfile': __import__('iam.job_profiles', fromlist=['suggest']).suggest(e.designation, e.org_id)}
        if not (sec['personal'] or sec['pay'] or d['isSelf'] or acc.is_hr_for(self.authz, e)):
            # team view for a manager: who, role, where, contact — no employment terms
            for k in ('grade', 'employmentType', 'dateOfJoining', 'probationEnd', 'contractEnd', 'exitDate', 'exitType', 'suggestedProfile', 'canCorrect'): d.pop(k, None)
        if sec['personal']:
            d.update({'personalEmail': e.personal_email, 'dateOfBirth': e.date_of_birth, 'gender': e.gender, 'maritalStatus': e.marital_status,
                      'bloodGroup': e.blood_group, 'fatherName': e.father_name, 'address': e.address, 'emergencyName': e.emergency_name,
                      'emergencyPhone': e.emergency_phone, 'emergencyRelation': e.emergency_relation, 'qualification': e.qualification,
                      'qualificationYear': e.qualification_year, 'pan': e.pan, 'aadhaar': svc.mask_aadhaar(e.aadhaar_last4)})
        if sec['pay']:
            d.update({'uan': e.uan, 'esicNo': e.esic_no, 'bankName': e.bank_name, 'bankAccount': e.bank_account if detail else svc.mask_tail(e.bank_account),
                      'ifsc': e.ifsc, 'ctcAnnual': s(e.ctc_annual), 'basicMonthly': s(e.basic_monthly), 'hraMonthly': s(e.hra_monthly),
                      'conveyanceMonthly': s(e.conveyance_monthly), 'specialMonthly': s(e.special_monthly), 'otherMonthly': s(e.other_monthly),
                      'grossMonthly': s(e.gross_monthly), 'pfApplicable': e.pf_applicable, 'pfWageCeiling': e.pf_wage_ceiling, 'esiApplicable': e.esi_applicable})
        if detail:
            a = self.authz
            vis = lambda res, qs: qs.filter(acc.visible_q(a, res)).distinct()
            d.update({
                'notes': e.notes if sec['personal'] else '', 'approvals': engine.history(e), 'files': file_list(e), 'separatedAt': e.separated_at, 'exitReason': e.exit_reason,
                'sourceCandidate': doc_ref(e.source_candidate) if e.source_candidate_id else None,
                'assignments': [{'project': proj_ref(x.project), 'site': site_ref(x.site), 'department': x.department, 'supervisor': emp_ref(x.supervisor),
                                 'validFrom': x.valid_from, 'validTo': x.valid_to, 'source': x.source}
                                for x in e.assignments.select_related('project', 'site', 'supervisor').order_by('-valid_from')],
                'reportees': [emp_ref(r) for r in vis('employee', e.reportees.filter(status__in=['active', 'notice']))],
                'changes': [{**doc_ref(c), 'kind': c.kind, 'effectiveDate': c.effective_date, 'appliedAt': c.applied_at,
                             'fields': list(c.changes)} for c in vis('employee_change', e.changes.exclude(status='cancelled'))],
                'documents': doc_rows(vis('employee_document', e.documents.exclude(status__in=['cancelled']))),
                'transfers': [{**doc_ref(t), 'effectiveDate': t.effective_date, 'toProject': proj_ref(t.to_project), 'toDepartment': t.to_department}
                              for t in vis('employee_transfer', e.transfers.exclude(status='cancelled').select_related('to_project'))],
                'separations': [{**doc_ref(x), 'exitType': x.exit_type, 'effectiveDate': x.effective_date}
                                for x in vis('employee_separation', e.separations.exclude(status='cancelled'))],
                'can': {k: acc.can(a, r, 'create_draft', m) for k, r, m in (
                    ('change', 'employee_change', EmployeeChange(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e)),
                    ('document', 'employee_document', EmployeeDocument(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e)),
                    ('transfer', 'employee_transfer', Transfer(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e)),
                    ('exit', 'employee_separation', Separation(org=e.org, entity=e.entity, project=e.project, site=e.site, employee=e)))}
                if e.status in ('active', 'notice') else {}})
            if sec['personal']: d['aadhaarOnFile'] = bool(e.aadhaar_last4)
        return d

    def list(self, request):
        svc.apply_due()
        qs = self.filtered()
        if not request.query_params.get('status') and not request.query_params.get('all'): qs = qs.exclude(status__in=['cancelled', 'rejected'])
        return Response({'items': [self.out(x) for x in qs[:2000]], 'nextCursor': None})

    @action(detail=True, methods=['post'])
    def correct(self, request, pk=None):
        ser = self.serializer(data=request.data, partial=True); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data))
        version = d.pop('expectedVersion', None) or request.data.get('expectedVersion')
        e = svc.employee_correct(request.user, self.authz, self._get(pk), version, d, request.data.get('reason', ''))
        return Response(self.out(self._get(e.pk), True))

    @action(detail=False, methods=['get'])
    def me(self, request):
        e = Employee.objects.filter(user=request.user, org=request.user.org).exclude(status__in=['cancelled', 'rejected']).order_by('-created_at').first()
        if not e: return Response({'employee': None})
        return Response({'employee': self.out(e, True)})

    @action(detail=False, methods=['get'], url_path='salary-split')
    def salary_split(self, request):
        """HR-01f: Basic / HRA / conveyance / special + PF / ESI from the annual CTC (company payroll rules when approved)."""
        from .salary import split, from_gross
        try: ctc = Decimal(str(request.query_params.get('ctc') or '0')); gross = Decimal(str(request.query_params.get('gross') or '0'))
        except InvalidOperation: raise DomainError("Enter the annual CTC", code="VALIDATION", status=422)
        ent = request.query_params.get('entityId')
        if ent and not LegalEntity.objects.filter(pk=ent, org=request.user.org).exists(): ent = None
        pf = request.query_params.get('pf', '1') != '0'
        out = from_gross(gross, ent, pf) if gross > 0 else split(ctc, ent, pf)
        if not out: raise DomainError('Enter the annual CTC or monthly gross', code='VALIDATION', status=422)
        return Response(out)

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'entities': self.entities(), 'projects': self.projects(), 'supervisors': self.employees(),
                         'users': [user_ref(u) for u in User.objects.filter(org=request.user.org, is_active=True, party_id__isnull=True).order_by('first_name', 'username')[:1000]],
                         'departments': DEPARTMENTS, 'departmentLabels': DEPT_LABEL, 'grades': GRADES, 'employmentTypes': EMPLOYMENT_TYPES, 'genders': GENDERS,
                         'exitTypes': EXIT_TYPES, 'changeKinds': CHANGE_KINDS, 'changeFields': CHANGE_FIELDS,
                         'docTypes': [{'value': k, 'label': v[0], 'confidential': v[1], 'validity': v[2], 'siteLicence': v[3]} for k, v in DOC_TYPES.items()]})

    @action(detail=True, methods=['get', 'put'], url_path='income-tax')
    def income_tax(self, request, pk=None):
        """⭐ TDS on salary: regime + investment declaration for a FY (employee self or HR) and this month's projection."""
        from decimal import Decimal, InvalidOperation
        from . import income_tax as it
        e = self._get(pk)
        if not (e.user_id == request.user.pk or acc.can(self.authz, 'employee', 'view_pay', e) or acc.can(self.authz, 'payroll_run', 'view', e)): raise Http404
        on = business_date().replace(day=1)
        fy = it.fy_start(date.fromisoformat(request.query_params['fy']) if request.query_params.get('fy') else on)
        if request.method == 'PUT':
            if not (e.user_id == request.user.pk or acc.can(self.authz, 'employee', 'edit_draft', e)): raise Http404
            d = it.declaration(e, fy)
            for k in it.DECL_FIELDS:
                key = ''.join(w.capitalize() if i else w for i, w in enumerate(k.split('_')))
                if key not in request.data: continue
                v = request.data[key]
                if k == 'regime':
                    if v not in ('new', 'old'): raise DomainError('Regime must be new or old', field_errors={'regime': ['Invalid']})
                elif k == 'metro': v = bool(v)
                else:
                    try: v = Decimal(str(v or 0))
                    except InvalidOperation: raise DomainError('Enter amounts in rupees', field_errors={key: ['Invalid']})
                    if v < 0: raise DomainError('Amounts cannot be negative', field_errors={key: ['Negative']})
                setattr(d, k, v)
            d.updated_by = request.user
            d.save()
        d = it.declaration(e, fy)
        month = on if it.fy_start(on) == fy else fy
        work = it.compute(e, month, e.gross_monthly or 0)
        decl = {''.join(w.capitalize() if i else w for i, w in enumerate(k.split('_'))): (getattr(d, k) if k in ('regime', 'metro') else str(getattr(d, k))) for k in it.DECL_FIELDS}
        return Response({'employee': {'id': str(e.pk), 'code': e.code, 'name': f'{e.first_name} {e.last_name}'.strip()}, 'fy': work['fy'], 'fyStart': fy,
                         'declaration': decl, 'updatedAt': d.updated_at if d.pk else None, 'projection': work,
                         'compare': {rg: it.compute(e, month, e.gross_monthly or 0, regime=rg)['annualTax'] for rg in ('new', 'old')},
                         'canEdit': e.user_id == request.user.pk or acc.can(self.authz, 'employee', 'edit_draft', e)})

    @action(detail=True, methods=['post'], url_path='link-user')
    def link_user(self, request, pk=None):
        e = svc.employee_link_user(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'), request.data.get('userId'))
        return Response(self.out(self._get(e.pk), True))

    @action(detail=True, methods=['post'], url_path='create-login')
    def create_login(self, request, pk=None):
        e = svc.employee_create_login(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'), request.data.get('email', ''), request.data.get('profile', ''))
        return Response({**self.out(self._get(e.pk), True), **getattr(e, '_temp_password', {}), 'access': getattr(e, '_access', None)})

    def destroy(self, request, pk=None):
        # ⭐ HR deletes a wrong / duplicate / test employee record completely (blocked after salary is paid)
        from . import delete as dl
        return Response({'deleted': dl.delete(request.user, self.authz, self._get(pk), request.data.get('reason') or request.query_params.get('reason', ''))})

    @action(detail=False, methods=['post'], url_path='bulk-delete')
    def bulk_delete(self, request):
        from . import delete as dl
        ids, reason = request.data.get('ids') or [], request.data.get('reason', '')
        if not isinstance(ids, list) or not ids or len(ids) > 1000: raise DomainError('Select the employees to delete', field_errors={'ids': ['Required']})
        if not str(reason).strip(): raise DomainError('Give a reason for deleting', field_errors={'reason': ['Required']})
        done, failed = [], []
        for i in ids:
            try:
                done.append(dl.delete(request.user, self.authz, self._get(i), reason))
            except Exception as x:  # noqa: BLE001 — report per row, keep going
                failed.append({'id': str(i), 'error': str(getattr(x, 'detail', x))[:200]})
        return Response({'deleted': len(done), 'failed': failed})

    @action(detail=True, methods=['post'], url_path='temporary-password')
    def temporary_password(self, request, pk=None):
        # ⭐ HR re-issues a one-time password for the employee's login (forgot / never received mail)
        from iam import temp_password as tp
        e = self._get(pk)
        acc.need(self.authz, e, 'link_user')
        if not e.user_id or not e.user.is_active: raise DomainError('This employee has no active login', code='NO_LOGIN', status=409)
        if e.user_id == request.user.pk: raise DomainError('Use My profile → Change password for your own account.')
        if e.user.assignments.filter(role_id__in=['SUPER_ADMIN', 'ORG_ADMIN'], is_revoked=False).exists():
            raise DomainError('Administrator accounts are reset from Settings → Users', code='FORBIDDEN', status=403)
        return Response(tp.issue(e.user, request.user, 'reset by HR'))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows, pay_cols = [], False
        items = list(self.filtered('export').exclude(status__in=['cancelled', 'rejected'])[:5000])
        pay = {e.pk: acc.sections(self.authz, e)['pay'] for e in items}
        pay_cols = bool(items) and all(pay.values())
        for e in items:
            r = [e.code, e.name, e.designation, e.department, e.grade, e.employment_type, e.date_of_joining, e.project.code if e.project_id else 'HO',
                 e.supervisor.name if e.supervisor_id else '', e.mobile, e.status, e.exit_date or '']
            if pay_cols: r += [s(e.ctc_annual), s(e.basic_monthly), s(e.gross_monthly), 'Y' if e.pf_applicable else 'N', 'Y' if e.esi_applicable else 'N']
            rows.append(r)
        head = ['Employee ID', 'Name', 'Designation', 'Department', 'Grade', 'Type', 'Joined', 'Project', 'Reports to', 'Mobile', 'Status', 'Exit date']
        if pay_cols: head += ['CTC (annual)', 'Basic (monthly)', 'Gross (monthly)', 'PF', 'ESI']
        return csv_response('employees', head, rows)


# ---- effective-dated changes ---------------------------------------------------------------------------------------------
class ChangeIn(serializers.Serializer):
    employeeId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=CHANGE_KINDS, required=False)
    changes = serializers.DictField(required=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)
    effectiveDate = serializers.DateField(source='effective_date', required=False)


class ChangeViewSet(Base):
    resource = 'employee_change'
    model = EmployeeChange
    related = ('entity', 'project', 'site', 'created_by', 'employee')
    serializer = ChangeIn
    update_fn = plain_fn(svc.change_update)
    transition_fn = plain_fn(svc.change_transition)

    def do_create(self, request, d): return svc.change_create(request.user, self.authz, self.employee(d.pop('employeeId', None)), d)

    def row(self, c):
        d = {**super().row(c), 'kind': c.kind, 'changes': c.changes, 'reason': c.reason, 'appliedAt': c.applied_at, 'approvedAt': c.approved_at}
        if c.kind in ('pay', 'bank') and not acc.sections(self.authz, c.employee)['pay']: d['changes'] = {k: '•••' for k in c.changes}
        if c.applied_at:
            d['previous'] = c.previous if not (c.kind in ('pay', 'bank') and not acc.sections(self.authz, c.employee)['pay']) else {k: '•••' for k in c.previous}
        return d


# ---- HR-01 exits ------------------------------------------------------------------------------------------------------------
class SeparationIn(serializers.Serializer):
    employeeId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    exitType = serializers.ChoiceField(choices=EXIT_TYPES, source='exit_type', required=False)
    resignationDate = serializers.DateField(source='resignation_date', required=False, allow_null=True)
    effectiveDate = serializers.DateField(source='effective_date', required=False)
    noticeDaysRequired = serializers.IntegerField(source='notice_days_required', min_value=0, max_value=180, required=False)
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    rehireEligible = serializers.BooleanField(source='rehire_eligible', required=False)
    clearance = serializers.DictField(required=False)


class SeparationViewSet(Base):
    resource = 'employee_separation'
    model = Separation
    related = ('entity', 'project', 'site', 'created_by', 'employee')
    serializer = SeparationIn
    update_fn = plain_fn(svc.separation_update)
    transition_fn = plain_fn(svc.separation_transition)

    def do_create(self, request, d): return svc.separation_create(request.user, self.authz, self.employee(d.pop('employeeId', None)), d)

    def row(self, x):
        return {**super().row(x), 'exitType': x.exit_type, 'resignationDate': x.resignation_date, 'noticeDaysRequired': x.notice_days_required,
                'noticeShortfallDays': x.notice_shortfall_days, 'reason': x.reason, 'rehireEligible': x.rehire_eligible, 'clearance': x.clearance,
                'approvedAt': x.approved_at, 'appliedAt': x.applied_at}

    def detail_extra(self, x):
        return {**super().detail_extra(x), 'openCustody': [{'tag': i.asset.tag, 'name': i.asset.name, 'documentNo': i.document_no} for i in svc.open_custody(x.employee)]}

    @action(detail=True, methods=['get'])
    def settlement(self, request, pk=None):
        """⭐ Full & final working: gratuity, leave encashment, notice recovery, open loans and approved claims (pay-section access)."""
        from .settlement import statement
        x = self._get(pk)
        if not acc.can(self.authz, 'employee', 'view_pay', x.employee): raise Http404
        return Response(statement(x))


# ---- HR-14 documents -------------------------------------------------------------------------------------------------------
class DocumentIn(serializers.Serializer):
    employeeId = serializers.UUIDField(required=False)
    supersedesId = serializers.UUIDField(required=False, allow_null=True)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    docType = serializers.ChoiceField(choices=list(DOC_TYPES), source='doc_type', required=False)
    title = serializers.CharField(max_length=160, required=False, allow_blank=True)
    docNumber = serializers.CharField(max_length=60, source='doc_number', required=False, allow_blank=True)
    issuedBy = serializers.CharField(max_length=160, source='issued_by', required=False, allow_blank=True)
    issuedOn = serializers.DateField(source='issued_on', required=False, allow_null=True)
    validTo = serializers.DateField(source='valid_to', required=False, allow_null=True)
    confidential = serializers.BooleanField(required=False)
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)


class DocumentViewSet(Base):
    resource = 'employee_document'
    model = EmployeeDocument
    related = ('entity', 'project', 'site', 'created_by', 'employee')
    serializer = DocumentIn
    update_fn = plain_fn(svc.document_update)
    transition_fn = plain_fn(svc.document_transition)

    def do_create(self, request, d):
        prior = None
        sid = d.pop('supersedesId', None)
        if sid:
            prior = self.scope_filter(self.qs()).filter(pk=sid).first()
            if not prior: raise DomainError('Unknown document', field_errors={'supersedesId': ['Invalid']})
        e = self.employee(d.pop('employeeId', None) or (prior.employee_id if prior else None))
        return svc.document_create(request.user, self.authz, e, d, supersedes=prior)

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('docType'): qs = qs.filter(doc_type=q['docType'])
        if q.get('expiring'): qs = svc.expiring_documents(qs)
        if q.get('licences'): qs = qs.filter(doc_type__in=[k for k, v in DOC_TYPES.items() if v[3]])
        if not q.get('history'): qs = qs.exclude(status='superseded')
        return qs

    def row(self, x):
        d = {**super().row(x), 'docType': x.doc_type, 'docTypeLabel': DOC_TYPES.get(x.doc_type, (x.doc_type,))[0], 'title': x.title, 'issuedBy': x.issued_by,
             'issuedOn': x.issued_on, 'validTo': x.valid_to, 'confidential': x.confidential, 'revision': x.revision, 'state': svc.doc_state(x),
             'siteLicence': DOC_TYPES.get(x.doc_type, (0, 0, 0, False))[3], 'notes': x.notes, 'approvedAt': x.approved_at,
             'supersedes': doc_ref(x.supersedes) if x.supersedes_id else None,
             'docNumber': x.doc_number if not x.confidential or acc.is_self(self.authz, x.employee) or acc.sections(self.authz, x.employee)['personal']
             else svc.mask_tail(x.doc_number),
             'canRevise': x.status == 'verified' and acc.can(self.authz, 'employee_document', 'create_draft', x)}
        return d

    def detail_extra(self, x):
        return {**super().detail_extra(x), 'history': [{**doc_ref(h), 'revision': h.revision, 'validTo': h.valid_to}
                                                       for h in EmployeeDocument.objects.filter(employee=x.employee, doc_type=x.doc_type).exclude(pk=x.pk)
                                                       .exclude(status='cancelled').filter(acc.visible_q(self.authz, 'employee_document')).order_by('-revision')]}

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[x.document_no, x.employee.code, x.employee.name, DOC_TYPES.get(x.doc_type, (x.doc_type,))[0], x.revision, x.issued_on or '', x.valid_to or '',
                 svc.doc_state(x), x.status] for x in self.filtered('export').exclude(status='cancelled')]
        return csv_response('hr-documents', ['Document', 'Employee ID', 'Employee', 'Type', 'Revision', 'Issued', 'Valid to', 'Validity', 'Status'], rows)


# ---- HR-04 transfers --------------------------------------------------------------------------------------------------------
class TransferIn(serializers.Serializer):
    employeeId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=['transfer', 'deputation'], required=False)
    toProjectId = serializers.UUIDField(required=False, allow_null=True)
    toSiteId = serializers.UUIDField(required=False, allow_null=True)
    toDepartment = serializers.ChoiceField(choices=DEPARTMENTS, source='to_department', required=False)
    toSupervisorId = serializers.UUIDField(required=False, allow_null=True)
    retainOldAccess = serializers.BooleanField(source='retain_old_access', required=False)
    retainUntil = serializers.DateField(source='retain_until', required=False, allow_null=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)
    effectiveDate = serializers.DateField(source='effective_date', required=False)


class TransferViewSet(Base):
    resource = 'employee_transfer'
    model = Transfer
    related = ('entity', 'project', 'site', 'created_by', 'employee', 'to_project', 'to_site', 'from_supervisor', 'to_supervisor')
    serializer = TransferIn
    update_fn = plain_fn(svc.transfer_update)
    transition_fn = plain_fn(svc.transfer_transition)

    def scope_filter(self, qs, action='view'):
        qs = qs.filter(acc.visible_q(self.authz, self.resource, action)).distinct()
        p = self.request.query_params
        if p.get('project'): qs = qs.filter(Q(project_id=p['project']) | Q(to_project_id=p['project']))
        return qs

    def resolve(self, d):
        d = self.place(d)
        if 'toSupervisorId' in d:
            pk = d.pop('toSupervisorId')
            d['to_supervisor'] = Employee.objects.filter(pk=pk, org=self.request.user.org, status__in=['active', 'notice']).first() if pk else None
            if pk and not d['to_supervisor']: raise DomainError('Choose an active supervisor', field_errors={'toSupervisorId': ['Invalid']})
        return d

    def do_create(self, request, d): return svc.transfer_create(request.user, self.authz, self.employee(d.pop('employeeId', None)), d)

    def row(self, t):
        return {**super().row(t), 'kind': t.kind, 'fromProject': proj_ref(t.project), 'fromSite': site_ref(t.site), 'toProject': proj_ref(t.to_project),
                'toSite': site_ref(t.to_site), 'fromDepartment': t.from_department, 'toDepartment': t.to_department, 'fromSupervisor': emp_ref(t.from_supervisor),
                'toSupervisor': emp_ref(t.to_supervisor), 'retainOldAccess': t.retain_old_access, 'retainUntil': t.retain_until, 'reason': t.reason,
                'approvedAt': t.approved_at, 'appliedAt': t.applied_at}


# ---- HR-02 vacancies ----------------------------------------------------------------------------------------------------------
class VacancyIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    title = serializers.CharField(max_length=160, required=False)
    designation = serializers.CharField(max_length=120, required=False)
    department = serializers.ChoiceField(choices=DEPARTMENTS, required=False)
    grade = serializers.ChoiceField(choices=[''] + GRADES, required=False, allow_blank=True)
    employmentType = serializers.ChoiceField(choices=EMPLOYMENT_TYPES, source='employment_type', required=False)
    positions = serializers.IntegerField(min_value=1, max_value=500, required=False)
    minExperience = serializers.IntegerField(source='min_experience', min_value=0, max_value=50, required=False)
    qualification = serializers.CharField(max_length=300, required=False, allow_blank=True)
    budgetCtc = serializers.DecimalField(**M, source='budget_ctc', required=False, allow_null=True)
    requiredBy = serializers.DateField(source='required_by', required=False, allow_null=True)
    justification = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    websiteText = serializers.CharField(max_length=3000, source='website_text', required=False, allow_blank=True)
    skills = serializers.CharField(max_length=500, required=False, allow_blank=True)
    matchMin = serializers.IntegerField(source='match_min', min_value=0, max_value=100, required=False)
    roundPlan = serializers.ListField(child=serializers.CharField(max_length=80), source='round_plan', max_length=8, required=False)


class ScreeningIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    skills = serializers.CharField(max_length=500, required=False, allow_blank=True)
    matchMin = serializers.IntegerField(source='match_min', min_value=0, max_value=100, required=False)
    roundPlan = serializers.ListField(child=serializers.CharField(max_length=80), source='round_plan', max_length=8, required=False)


class VacancyViewSet(Base):
    resource = 'vacancy'
    model = Vacancy
    serializer = VacancyIn
    update_fn = plain_fn(svc.vacancy_update)
    transition_fn = plain_fn(svc.vacancy_transition)

    def search_q(self, term): return Q(document_no__icontains=term) | Q(title__icontains=term) | Q(designation__icontains=term)
    export_head = ['Vacancy', 'Title', 'Designation', 'Department', 'Project', 'Positions', 'Filled', 'Needed by', 'Status']
    def export_row(self, v): return [v.document_no, v.title, v.designation, v.department, v.project.code if v.project_id else 'HO', v.positions, svc.filled(v), v.required_by or '', v.status]
    def do_create(self, request, d): return svc.vacancy_create(request.user, self.authz, self.entity(d.pop('entityId', None)), d)

    def row(self, v):
        d = {**self.common(v), 'title': v.title, 'designation': v.designation, 'department': v.department, 'grade': v.grade, 'employmentType': v.employment_type,
             'positions': v.positions, 'filled': svc.filled(v), 'minExperience': v.min_experience, 'qualification': v.qualification, 'requiredBy': v.required_by,
             'budgetCtc': s(v.budget_ctc), 'justification': v.justification, 'onWebsite': v.on_website, 'websiteText': v.website_text, 'approvedAt': v.approved_at, 'closedAt': v.closed_at,
             'skills': v.skills, 'matchMin': v.match_min, 'roundPlan': v.round_plan,
             'pipeline': {st: n for st, n in [(st, v.candidates.filter(stage=st).count()) for st in STAGES] if n}}
        d['permittedTransitions'] = svc.vacancy_transitions(v, self.authz, self.request.user)
        return d

    def detail_extra(self, v):
        return {**super().detail_extra(v), 'candidates': [{**doc_ref(c), 'name': c.name, 'stage': c.stage, 'experienceYears': str(c.experience_years), 'matchScore': c.match_score}
                                                          for c in v.candidates.filter(acc.visible_q(self.authz, 'candidate')).distinct().order_by('-created_at')],
                'canAddCandidate': v.status == 'open' and acc.can(self.authz, 'candidate', 'create_draft', Candidate(org=v.org, entity=v.entity, project=v.project, site=v.site)),
                'canTuneScreening': v.status in ('draft', 'returned', 'in_review', 'open', 'on_hold') and acc.can(self.authz, 'vacancy', 'manage', v)}

    @action(detail=True, methods=['post'])
    def screening(self, request, pk=None):
        ser = ScreeningIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        svc.vacancy_screening(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d)
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'])
    def rescore(self, request, pk=None):
        """Re-check every waiting candidate of this vacancy against the current skills (after HR changes them)."""
        from . import hiring
        v = self._get(pk); acc.need(self.authz, v, 'manage')
        n = 0
        for c in v.candidates.filter(stage__in=['applied', 'screening', 'interview']):
            hiring.rematch(c); n += 1
        return Response({'rescored': n})

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'entities': self.entities(), 'projects': self.projects(), 'departments': DEPARTMENTS, 'departmentLabels': DEPT_LABEL,
                         'grades': GRADES, 'employmentTypes': EMPLOYMENT_TYPES})


# ---- HR-02 candidates ----------------------------------------------------------------------------------------------------------
class CandidateIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    vacancyId = serializers.UUIDField(required=False, allow_null=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    allowDuplicate = serializers.BooleanField(required=False, default=False)
    firstName = serializers.CharField(max_length=80, source='first_name', required=False)
    lastName = serializers.CharField(max_length=80, source='last_name', required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    mobile = serializers.CharField(max_length=15, required=False, allow_blank=True)
    source = serializers.ChoiceField(choices=SOURCES, required=False)
    currentCompany = serializers.CharField(max_length=160, source='current_company', required=False, allow_blank=True)
    currentDesignation = serializers.CharField(max_length=120, source='current_designation', required=False, allow_blank=True)
    experienceYears = serializers.DecimalField(max_digits=4, decimal_places=1, source='experience_years', required=False)
    currentCtc = serializers.DecimalField(**M, source='current_ctc', required=False, allow_null=True)
    expectedCtc = serializers.DecimalField(**M, source='expected_ctc', required=False, allow_null=True)
    noticeDays = serializers.IntegerField(source='notice_days', min_value=0, max_value=365, required=False, allow_null=True)
    qualification = serializers.CharField(max_length=300, required=False, allow_blank=True)
    skills = serializers.CharField(max_length=500, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    offerDesignation = serializers.CharField(max_length=120, source='offer_designation', required=False, allow_blank=True)
    offerGrade = serializers.ChoiceField(choices=[''] + GRADES, source='offer_grade', required=False, allow_blank=True)
    offerCtc = serializers.DecimalField(**M, source='offer_ctc', required=False, allow_null=True)
    offerBasic = serializers.DecimalField(**M, source='offer_basic', required=False, allow_null=True)
    joiningDate = serializers.DateField(source='joining_date', required=False, allow_null=True)


class CandidateViewSet(Base):
    resource = 'candidate'
    model = Candidate
    related = ('entity', 'project', 'site', 'created_by', 'vacancy', 'duplicate_of')
    serializer = CandidateIn
    update_fn = plain_fn(svc.candidate_update)
    transition_fn = plain_fn(svc.candidate_transition)

    def search_q(self, term):
        return Q(document_no__icontains=term) | Q(first_name__icontains=term) | Q(last_name__icontains=term) | Q(email__icontains=term) | Q(mobile__icontains=term) | Q(skills__icontains=term)

    export_head = ['Candidate', 'Name', 'Email', 'Mobile', 'Experience', 'Vacancy', 'Source', 'Stage']
    def export_row(self, c): return [c.document_no, c.name, c.email, c.mobile, c.experience_years, c.vacancy.title if c.vacancy_id else c.applied_for, c.source, c.stage]

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('stage'): qs = qs.filter(stage=q['stage'])
        if q.get('vacancy'): qs = qs.filter(vacancy_id=q['vacancy'])
        if q.get('source'): qs = qs.filter(source=q['source'])
        if q.get('mine'): qs = qs.filter(rounds__interviewer=self.request.user).distinct()
        return qs

    def resolve(self, d):
        d = self.place(d)
        if 'vacancyId' in d:
            pk = d.pop('vacancyId')
            d['vacancy'] = Vacancy.objects.filter(pk=pk, org=self.request.user.org).filter(acc.visible_q(self.authz, 'vacancy')).first() if pk else None
            if pk and not d['vacancy']: raise DomainError('Unknown vacancy', field_errors={'vacancyId': ['Invalid']})
        return d

    def do_create(self, request, d):
        allow = d.pop('allowDuplicate', False)
        ent = d.pop('entityId', None) or (d['vacancy'].entity_id if d.get('vacancy') else None)
        return svc.candidate_create(request.user, self.authz, self.entity(ent), d, allow_duplicate=allow)

    def row(self, c):
        manage = acc.can(self.authz, 'candidate', 'manage', c)
        d = {**self.common(c), 'name': c.name, 'firstName': c.first_name, 'lastName': c.last_name, 'email': c.email, 'mobile': c.mobile, 'source': c.source,
             'stage': c.stage, 'vacancy': {**doc_ref(c.vacancy), 'title': c.vacancy.title} if c.vacancy_id else None, 'appliedFor': c.applied_for,
             'currentCompany': c.current_company, 'currentDesignation': c.current_designation, 'experienceYears': str(c.experience_years),
             'noticeDays': c.notice_days, 'qualification': c.qualification, 'skills': c.skills, 'notes': c.notes,
             'duplicateOf': {**doc_ref(c.duplicate_of), 'name': c.duplicate_of.name} if c.duplicate_of_id else None,
             'canManage': manage, 'nextStages': svc.NEXT_STAGE.get(c.stage, []) if manage else [], 'rejectedReason': c.rejected_reason,
             'joiningDate': c.joining_date, 'approvedAt': c.approved_at, 'matchScore': c.match_score,
             'matchMin': c.vacancy.match_min if c.vacancy_id else 0, 'bgvStatus': c.bgv_status}
        d['permittedTransitions'] = svc.candidate_transitions(c, self.authz, self.request.user)
        d['canEdit'] = manage and c.status in svc.EDITABLE and c.stage not in ('joined', 'rejected', 'withdrawn')
        if manage:  # compensation is for HR only — interviewers see the profile, not pay
            d.update({'currentCtc': s(c.current_ctc), 'expectedCtc': s(c.expected_ctc), 'offerDesignation': c.offer_designation, 'offerGrade': c.offer_grade,
                      'offerCtc': s(c.offer_ctc), 'offerBasic': s(c.offer_basic)})
        return d

    def detail_extra(self, c):
        manage = acc.can(self.authz, 'candidate', 'manage', c)
        me = self.request.user.pk
        emp = Employee.objects.filter(source_candidate=c).first()
        from . import hiring
        if c.stage == 'offer' and hiring.expire(c): c.refresh_from_db()
        hire = {'matchDetail': c.match_detail, 'resumeRead': bool(c.resume_text.strip()), 'roundsDone': hiring.rounds_done(c), 'roundPresets': hiring.ROUND_PRESETS,
                'roundPlan': (c.vacancy.round_plan if c.vacancy_id else []) or hiring.ROUND_PRESETS[:3]}
        if manage:
            hire.update({'offerSentAt': c.offer_sent_at, 'offerExpiresAt': c.offer_expires_at, 'offerAnsweredAt': c.offer_answered_at,
                         'offerSignedName': c.offer_signed_name, 'offerLetter': c.offer_letter, 'joiningLetter': c.joining_letter, 'joiningSentAt': c.joining_sent_at,
                         'bgvUntil': c.bgv_until, 'confirmedAt': c.confirmed_at,
                         'portalLink': hiring.link(c) if c.portal_nonce and c.stage in ('offer', 'offer_accepted') else '',
                         'bgvItems': [{'id': i.pk, 'code': i.code, 'label': i.label, 'kind': i.kind, 'required': i.required, 'status': i.status, 'note': i.note,
                                       'uploadedAt': i.uploaded_at, 'reviewedAt': i.reviewed_at, 'reviewedBy': user_ref(i.reviewed_by),
                                       'file': {'id': str(i.file_id), 'name': i.file.filename, 'type': i.file.content_type} if i.file_id else None}
                                      for i in c.bgv_items.select_related('file', 'reviewed_by')],
                         'bgvChoices': [{'code': k, 'label': l, 'kind': kd, 'required': rq} for k, l, kd, rq in hiring.BGV_DEFAULT],
                         'canSendOffer': c.stage == 'offer' and c.status == 'approved' and not c.offer_answered_at,
                         'canSendJoining': c.stage == 'offer_accepted' and c.bgv_status not in ('cleared', 'failed'),
                         'canDecideBgv': c.stage == 'offer_accepted' and c.bgv_status in ('pending', 'submitted')})
        return {**super().detail_extra(c), **hire,
                'rounds': [{'id': r.pk, 'sequence': r.sequence, 'name': r.name, 'mode': r.mode, 'scheduledAt': r.scheduled_at, 'interviewer': user_ref(r.interviewer),
                            'location': r.location, 'joinUrl': _join(r, self.request.user), 'shareUrl': _join(r, None), 'eventId': str(r.event_id) if r.event_id else None,
                            'result': r.result if manage or r.interviewer_id == me else ('done' if r.result != 'pending' else 'pending'),
                            'score': r.score if manage or r.interviewer_id == me else None,
                            'feedback': r.feedback if manage or r.interviewer_id == me else '', 'decidedAt': r.decided_at,
                            'canRecord': c.stage == 'interview' and bool(r.scheduled_at) and (r.interviewer_id == me and r.result == 'pending' or manage),
                            'canSchedule': manage and c.stage in ('screening', 'interview') and r.result == 'pending'}
                           for r in c.rounds.select_related('interviewer')],
                'employee': emp_ref(emp) if emp else None,
                'canConvert': c.stage == 'joined' and not emp and acc.can(self.authz, 'candidate', 'convert', c)}

    @action(detail=True, methods=['post'])
    def stage(self, request, pk=None):
        c = svc.candidate_stage(request.user, self.authz, self._get(pk), request.data.get('expectedVersion'), str(request.data.get('stage') or ''),
                                str(request.data.get('note') or ''), email=request.data.get('email', True) not in (False, 'false', '0', 0))
        return Response(self.out(self._get(c.pk), True))

    @action(detail=True, methods=['post'])
    def rounds(self, request, pk=None):
        ser = RoundIn(data=request.data); ser.is_valid(raise_exception=True)
        svc.round_schedule(request.user, self.authz, self._get(pk), dict(ser.validated_data))
        return Response(self.out(self._get(pk), True), status=201)

    @action(detail=True, methods=['post'], url_path='round-result')
    def round_result(self, request, pk=None):
        ser = ResultIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        svc.round_result(request.user, self.authz, self._get(pk), d.pop('roundId'), d)
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'])
    def rematch(self, request, pk=None):
        from . import hiring
        c = self._get(pk); acc.need(self.authz, c, 'manage')
        hiring.rematch(c)
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'], url_path='plan-rounds')
    def plan_rounds(self, request, pk=None):
        from . import hiring
        names = request.data.get('names')
        if not isinstance(names, list): raise DomainError('Choose the rounds', field_errors={'names': ['List']})
        hiring.plan_rounds(request.user, self.authz, self._get(pk), names)
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'], url_path='schedule-round')
    def schedule_round(self, request, pk=None):
        from . import hiring
        ser = ScheduleIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        r = hiring.schedule_round(request.user, self.authz, self._get(pk), d.pop('roundId'), d)
        return Response({**self.out(self._get(pk), True), 'mail': {'sent': r.mailed}})

    @action(detail=True, methods=['post'], url_path='letter-preview')
    def letter_preview(self, request, pk=None):
        from . import hiring
        c = self._get(pk); acc.need(self.authz, c, 'manage')
        kind = 'joining' if request.data.get('kind') == 'joining' else 'offer'
        if kind == 'joining' and request.data.get('joiningDate'):
            try: c.joining_date = date.fromisoformat(str(request.data['joiningDate']))
            except ValueError: pass
        return Response(hiring.preview(c, kind, request.data.get('templateId')))

    @action(detail=True, methods=['post'], url_path='send-offer')
    def send_offer(self, request, pk=None):
        from . import hiring
        c = self._get(pk); svc.check_version(c, request.data.get('expectedVersion'))
        res = hiring.send_offer(request.user, self.authz, c, request.data.get('templateId'), request.data.get('text'))
        return Response({**self.out(self._get(pk), True), 'mail': res})

    @action(detail=True, methods=['post'], url_path='send-joining')
    def send_joining(self, request, pk=None):
        from . import hiring
        c = self._get(pk); svc.check_version(c, request.data.get('expectedVersion'))
        try: jd = date.fromisoformat(str(request.data.get('joiningDate') or ''))
        except ValueError: raise DomainError('Choose the joining date', field_errors={'joiningDate': ['Required']})
        items = request.data.get('items')
        res = hiring.send_joining(request.user, self.authz, c, jd, request.data.get('templateId'), items if isinstance(items, list) else None, request.data.get('text'))
        return Response({**self.out(self._get(pk), True), 'mail': res})

    @action(detail=True, methods=['post'], url_path='bgv-review')
    def bgv_review(self, request, pk=None):
        from . import hiring
        hiring.review_item(request.user, self.authz, self._get(pk), request.data.get('itemId'), str(request.data.get('status') or ''), request.data.get('note') or '')
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'], url_path='bgv-decision')
    def bgv_decision(self, request, pk=None):
        from . import hiring
        hiring.decide_bgv(request.user, self.authz, self._get(pk), str(request.data.get('result') or ''), request.data.get('note') or '')
        return Response(self.out(self._get(pk), True))

    @action(detail=True, methods=['post'])
    def convert(self, request, pk=None):
        e, created = svc.candidate_convert(request.user, self.authz, self._get(pk))
        return Response({'employee': emp_ref(e), 'created': created}, status=201 if created else 200)

    @action(detail=False, methods=['post'], url_path='import')
    def import_csv(self, request):
        text = request.data.get('csv') or ''
        if not text.strip(): raise DomainError('Paste or upload the CSV', field_errors={'csv': ['Required']})
        vac = None
        if request.data.get('vacancyId'):
            vac = Vacancy.objects.filter(pk=request.data['vacancyId'], org=request.user.org).filter(acc.visible_q(self.authz, 'vacancy')).first()
            if not vac: raise DomainError('Unknown vacancy', field_errors={'vacancyId': ['Invalid']})
        ent = self.entity(request.data.get('entityId') or (vac.entity_id if vac else None))
        cols = {'first name': 'first_name', 'last name': 'last_name', 'email': 'email', 'mobile': 'mobile', 'current company': 'current_company',
                'current designation': 'current_designation', 'experience (years)': 'experience_years', 'qualification': 'qualification', 'skills': 'skills',
                'notice (days)': 'notice_days', 'source': 'source'}
        reader = csv.DictReader(io.StringIO(text.lstrip('﻿')))
        rows = []
        for r in list(reader)[:500]:
            row = {cols[k.strip().lower()]: (v or '').strip() for k, v in r.items() if k and k.strip().lower() in cols}
            if row.get('experience_years'):
                try: row['experience_years'] = svc.Decimal(row['experience_years'])
                except Exception: row['experience_years'] = svc.Z
            else: row.pop('experience_years', None)
            if row.get('notice_days'):
                row['notice_days'] = int(row['notice_days']) if row['notice_days'].isdigit() else None
            else: row.pop('notice_days', None)
            if row.get('source') not in SOURCES: row.pop('source', None)
            rows.append(row)
        return Response(svc.import_candidates(request.user, self.authz, ent, rows, vacancy=vac))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        vac = Vacancy.objects.filter(org=request.user.org, status='open').filter(acc.visible_q(self.authz, 'vacancy')).distinct().order_by('-created_at')[:500]
        return Response({'entities': self.entities(), 'projects': self.projects(), 'stages': STAGES, 'sources': SOURCES, 'grades': GRADES, 'modes': ROUND_MODES,
                         'results': ROUND_RESULTS, 'vacancies': [{**doc_ref(v), 'title': v.title, 'entityId': str(v.entity_id)} for v in vac],
                         'users': [user_ref(u) for u in User.objects.filter(org=request.user.org, is_active=True, party_id__isnull=True).order_by('first_name', 'username')[:1000]]})


class RoundIn(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    mode = serializers.ChoiceField(choices=ROUND_MODES, required=False, default='in_person')
    location = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    scheduledAt = serializers.DateTimeField(source='scheduled_at')
    interviewerId = serializers.UUIDField(source='interviewer_id')


class ScheduleIn(serializers.Serializer):
    roundId = serializers.IntegerField()
    scheduledAt = serializers.DateTimeField(source='scheduled_at')
    interviewerId = serializers.UUIDField(source='interviewer_id')
    mode = serializers.ChoiceField(choices=ROUND_MODES, required=False, default='in_person')
    location = serializers.CharField(max_length=200, required=False, allow_blank=True, default='')
    minutes = serializers.IntegerField(min_value=10, max_value=240, required=False, default=45)


def _join(r, user):
    if not r.event_id or not r.event.online or r.event.cancelled_at: return ''
    from meetings.services import join_url
    return join_url(r.event, user)


class ResultIn(serializers.Serializer):
    roundId = serializers.IntegerField()
    result = serializers.ChoiceField(choices=ROUND_RESULTS)
    score = serializers.IntegerField(min_value=0, max_value=10, required=False, allow_null=True)
    feedback = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')
