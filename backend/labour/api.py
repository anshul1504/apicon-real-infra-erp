"""LB-01–07 scoped labour API. Out-of-scope records are concealed (404); every write carries expectedVersion."""
from datetime import date
from decimal import Decimal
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
from sales.api import csv_response, files as file_list
from vendors.models import Vendor
from workflow import engine
from . import services as svc
from .models import (LabourTrade, LabourWorker, LabourRate, AttendanceSheet, AttendanceLine, WageRun, WageLine, PaymentBatch,
                     CATEGORIES, WAGE_UNITS, ID_TYPES, GENDERS, PAY_MODES, SHIFTS, RESPONSIBILITY)

s = svc.s
M = dict(max_digits=12, decimal_places=2)


def ref(o, name='name'): return {'id': str(o.pk), 'name': getattr(o, name)} if o else None
def vendor_ref(v): return {'id': str(v.pk), 'name': v.legal_name} if v else None


class Base(ScopedViewSetMixin, viewsets.ViewSet):
    model = None
    related = ('entity', 'project', 'created_by')

    def qs(self): return self.model.objects.filter(org=self.request.user.org).select_related(*self.related)
    def _get(self, pk): return self.get_object_or_404(self.qs(), pk)

    def project(self, pk, act='view'):
        p = Project.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
        if not p or not self.authz.check(self.resource, act, entity_id=p.entity_id, project_id=p.pk).allowed: raise Http404
        return p

    def entity(self, pk, act='view'):
        e = LegalEntity.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
        if not e or not self.authz.check(self.resource, act, entity_id=e.pk).allowed: raise Http404
        return e

    def site(self, pk):
        return Site.objects.filter(pk=pk, project__org=self.request.user.org).first() if pk else None

    def vendor(self, pk):
        if not pk: return None
        v = Vendor.objects.filter(pk=pk, org=self.request.user.org).first()
        if not v: raise DomainError('Unknown contractor', field_errors={'contractorId': ['Invalid']})
        return v

    def trade(self, pk):
        return LabourTrade.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None

    def filtered(self, act='view'):
        qs = self.scope_filter(self.qs(), act)
        q = self.request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('contractor') and hasattr(self.model, 'contractor'):
            qs = qs.filter(contractor__isnull=True) if q['contractor'] == 'departmental' else qs.filter(contractor_id=q['contractor'])
        term = q.get('search', '').strip()
        if term: qs = qs.filter(self.search_q(term))
        return qs.order_by('-created_at', 'pk')

    def search_q(self, term): return Q(document_no__icontains=term)

    def common(self, o):
        return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status, 'version': o.version, 'entityId': str(o.entity_id),
                'entity': o.entity.name, 'projectId': str(o.project_id) if o.project_id else None,
                'project': o.project.name if o.project_id else None, 'projectCode': o.project.code if o.project_id else None,
                'createdBy': svc.who(o.created_by), 'createdAt': o.created_at,
                'permittedTransitions': svc.transitions(o, self.authz, self.request.user),
                'canEdit': o.status in svc.EDITABLE and o.created_by_id == self.request.user.pk and self.authz.can(o.RESOURCE, 'edit_draft', o).allowed}

    def can(self, o, act): return self.authz.can(o.RESOURCE, act, o).allowed

    def act(self, request, fn, pk):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(fn(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))


class Act(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')


class Versioned(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)


# ---- LB-02 trades -----------------------------------------------------------------------------------------------------
class TradeIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    code = serializers.CharField(max_length=20, required=False)
    name = serializers.CharField(max_length=120, required=False)
    category = serializers.ChoiceField(choices=CATEGORIES, required=False)
    skillGrade = serializers.CharField(max_length=20, source='skill_grade', required=False, allow_blank=True)
    wageUnit = serializers.ChoiceField(choices=WAGE_UNITS, source='wage_unit', required=False)
    dlrTrade = serializers.CharField(max_length=20, source='dlr_trade', required=False, allow_blank=True)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)


class TradeViewSet(Base):
    resource = 'labour_trade'
    model = LabourTrade

    def search_q(self, term): return Q(code__icontains=term) | Q(name__icontains=term) | Q(document_no__icontains=term)

    def out(self, t, detail=False):
        d = {**self.common(t), 'code': t.code, 'name': t.name, 'category': t.category, 'skillGrade': t.skill_grade, 'wageUnit': t.wage_unit,
             'dlrTrade': t.dlr_trade, 'description': t.description, 'approvedAt': t.approved_at, 'archivedAt': t.archived_at,
             'archiveReason': t.archive_reason, 'canArchive': t.status == 'approved' and self.can(t, 'archive')}
        if detail:
            d.update({'activeWorkers': t.workers.filter(status='active').count(), 'approvals': engine.history(t),
                      'rates': [{'id': str(r.pk), 'documentNo': r.document_no, 'rate': s(r.rate), 'unit': r.unit, 'validFrom': r.valid_from, 'validTo': r.valid_to,
                                 'status': r.status, 'scope': svc.PRECEDENCE_LABEL[r.precedence]} for r in t.rates.exclude(status='cancelled').order_by('-valid_from')[:30]]})
        return d

    def list(self, request):
        qs = self.filtered()
        if request.query_params.get('usable'): qs = qs.filter(status='approved')
        return Response({'items': [self.out(t) for t in qs.order_by('code')], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = [e for e in LegalEntity.objects.filter(org=request.user.org) if self.authz.check(self.resource, 'create_draft', entity_id=e.pk).allowed]
        return Response({'categories': CATEGORIES, 'units': WAGE_UNITS, 'dlrTrades': svc.DLR_TRADES,
                         'entities': [{'id': str(e.pk), 'name': e.name} for e in ents], 'canCreate': bool(ents)})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = TradeIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        return Response(self.out(svc.trade_create(request.user, self.authz, e, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = TradeIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('entityId', None)
        return Response(self.out(svc.trade_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.trade_transition, pk)

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        return Response(self.out(svc.trade_archive(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'], str(request.data.get('reason', ''))), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[t.document_no, t.code, t.name, t.category, t.skill_grade, t.wage_unit, t.dlr_trade, t.status, t.archive_reason] for t in self.filtered('export')]
        return csv_response('labour-trades', ['Doc no', 'Code', 'Trade', 'Category', 'Grade', 'Unit', 'DLR trade', 'Status', 'Archive reason'], rows)


# ---- LB-01 workers ----------------------------------------------------------------------------------------------------
class WorkerIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    contractorId = serializers.UUIDField(required=False, allow_null=True)
    tradeId = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=120, required=False)
    fatherName = serializers.CharField(max_length=120, source='father_name', required=False, allow_blank=True)
    gender = serializers.ChoiceField(choices=GENDERS, required=False, allow_blank=True)
    birthYear = serializers.IntegerField(source='birth_year', required=False, allow_null=True)
    mobile = serializers.CharField(max_length=15, required=False, allow_blank=True)
    idType = serializers.ChoiceField(choices=ID_TYPES, source='id_type', required=False)
    idNumber = serializers.CharField(max_length=30, source='id_number', required=False, write_only=True)
    bocwRegNo = serializers.CharField(max_length=40, source='bocw_reg_no', required=False, allow_blank=True)
    bocwValidTo = serializers.DateField(source='bocw_valid_to', required=False, allow_null=True)
    inductionOn = serializers.DateField(source='induction_on', required=False, allow_null=True)
    inductionValidTo = serializers.DateField(source='induction_valid_to', required=False, allow_null=True)
    payMode = serializers.ChoiceField(choices=PAY_MODES, source='pay_mode', required=False)
    bankLast4 = serializers.CharField(max_length=4, source='bank_last4', required=False, allow_blank=True)
    ifsc = serializers.CharField(max_length=11, required=False, allow_blank=True)
    upiId = serializers.CharField(max_length=80, source='upi_id', required=False, allow_blank=True)
    pfApplicable = serializers.BooleanField(source='pf_applicable', required=False)
    uan = serializers.CharField(max_length=12, required=False, allow_blank=True)
    esiApplicable = serializers.BooleanField(source='esi_applicable', required=False)
    activeFrom = serializers.DateField(source='active_from', required=False, allow_null=True)


class MoveIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    effectiveFrom = serializers.DateField(source='effective_from')
    reason = serializers.CharField(max_length=500)
    projectId = serializers.UUIDField(required=False)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    tradeId = serializers.UUIDField(required=False)
    contractorId = serializers.UUIDField(required=False, allow_null=True)


class WorkerViewSet(Base):
    resource = 'labour_worker'
    model = LabourWorker
    related = ('entity', 'project', 'site', 'created_by', 'trade', 'contractor')

    def search_q(self, term): return Q(name__icontains=term) | Q(document_no__icontains=term) | Q(id_last4=term) | Q(mobile__icontains=term) | Q(bocw_reg_no__icontains=term)

    def resolve(self, d):
        if 'siteId' in d: d['site'] = self.site(d.pop('siteId'))
        if 'contractorId' in d: d['contractor'] = self.vendor(d.pop('contractorId'))
        if 'tradeId' in d: d['trade'] = self.trade(d.pop('tradeId'))
        return d

    def out(self, w, detail=False):
        d = {**self.common(w), 'name': w.name, 'fatherName': w.father_name, 'gender': w.gender, 'birthYear': w.birth_year, 'mobile': w.mobile,
             'idType': w.id_type, 'idMasked': f'XXXX-XXXX-{w.id_last4}', 'siteId': str(w.site_id) if w.site_id else None, 'site': w.site.code if w.site_id else None,
             'contractor': vendor_ref(w.contractor), 'trade': {'id': str(w.trade_id), 'code': w.trade.code, 'name': w.trade.name, 'category': w.trade.category},
             'bocwRegNo': w.bocw_reg_no, 'bocwValidTo': w.bocw_valid_to, 'inductionOn': w.induction_on, 'inductionValidTo': w.induction_valid_to,
             'payMode': w.pay_mode, 'bankLast4': w.bank_last4, 'ifsc': w.ifsc, 'upiId': w.upi_id, 'pfApplicable': w.pf_applicable, 'uan': w.uan,
             'esiApplicable': w.esi_applicable, 'activeFrom': w.active_from, 'deactivatedOn': w.deactivated_on, 'deactivationReason': w.deactivation_reason,
             'flags': svc.compliance_flags(w)}
        if detail:
            d.update({'assignments': [{'id': str(a.pk), 'kind': a.kind, 'project': a.project.code, 'site': a.site.code if a.site_id else None, 'trade': a.trade.code,
                                       'contractor': a.contractor.legal_name if a.contractor_id else 'Departmental', 'from': a.effective_from, 'to': a.effective_to,
                                       'reason': a.reason, 'by': svc.who(a.by), 'at': a.at}
                                      for a in w.assignments.select_related('project', 'site', 'trade', 'contractor', 'by')],
                      'attendance': [{'sheetId': str(l.sheet_id), 'documentNo': l.sheet.document_no, 'date': l.sheet.work_date, 'shift': l.sheet.shift,
                                      'status': l.sheet.status, 'present': l.present, 'hours': s(l.hours), 'otHours': s(l.ot_hours)}
                                     for l in w.attendance.select_related('sheet').order_by('-sheet__work_date')[:30]],
                      'duplicates': [{'id': str(x.pk), 'documentNo': x.document_no, 'name': x.name, 'mobile': x.mobile, 'project': x.project.code if x.project_id else None,
                                      'status': x.status} for x in svc.duplicates(w.org_id, w.name, w.mobile, exclude=w.pk)],
                      'canTransfer': w.status == 'active' and self.can(w, 'transfer'), 'canDeactivate': w.status == 'active' and self.can(w, 'deactivate'),
                      'canReactivate': w.status == 'inactive' and self.can(w, 'reactivate'),
                      'canRenew': w.status in ('active', 'inactive') and self.can(w, 'transfer'),
                      'approvals': engine.history(w), 'files': file_list(w)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('trade'): qs = qs.filter(trade_id=q['trade'])
        if q.get('site'): qs = qs.filter(site_id=q['site'])
        items = [self.out(w) for w in qs.order_by('name')[:1000]]
        if q.get('flag'): items = [i for i in items if any(f.startswith(q['flag']) for f in i['flags'])]
        return Response({'items': items, 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        p = self.project(request.query_params.get('project'))
        dummy = LabourWorker(org=p.org, entity=p.entity, project=p, created_by=request.user, updated_by=request.user)
        return Response({'sites': [{'id': str(x.pk), 'code': x.code, 'name': x.name} for x in p.sites.filter(is_active=True)],
                         'contractors': [vendor_ref(v) for v in Vendor.objects.filter(entity=p.entity, vendor_type='contractor', status='active').order_by('legal_name')],
                         'trades': [{'id': str(t.pk), 'code': t.code, 'name': t.name, 'category': t.category, 'unit': t.wage_unit}
                                    for t in LabourTrade.objects.filter(entity=p.entity, status='approved').order_by('code')],
                         'idTypes': ID_TYPES, 'payModes': PAY_MODES, 'genders': GENDERS,
                         'canCreate': p.status != 'closed' and self.authz.can(self.resource, 'create_draft', dummy).allowed})

    @action(detail=False, methods=['get'])
    def duplicates(self, request):
        q = request.query_params
        p = self.project(q.get('project'))
        exact = None
        if q.get('idType') and q.get('idNumber'):
            h, _ = svc.id_hash(p.org_id, q['idType'], q['idNumber'])
            x = LabourWorker.objects.filter(org_id=p.org_id, id_hash=h).exclude(status__in=['cancelled', 'rejected']).select_related('project').first()
            exact = {'id': str(x.pk), 'documentNo': x.document_no, 'name': x.name, 'project': x.project.code if x.project_id else None, 'status': x.status} if x else None
        cands = svc.duplicates(p.org_id, q.get('name', ''), ''.join(ch for ch in q.get('mobile', '') if ch.isdigit()))
        return Response({'exact': exact, 'candidates': [{'id': str(x.pk), 'documentNo': x.document_no, 'name': x.name, 'mobile': x.mobile,
                                                         'project': x.project.code if x.project_id else None, 'status': x.status} for x in cands]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = WorkerIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        p = self.project(d.pop('projectId', None), 'create_draft')
        return Response(self.out(svc.worker_create(request.user, self.authz, p, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = WorkerIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        for k in ('projectId', 'id_type', 'id_number'): d.pop(k, None)
        return Response(self.out(svc.worker_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.worker_transition, pk)

    def _move(self, request, pk, fn):
        ser = MoveIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        if 'projectId' in d:
            p = Project.objects.filter(pk=d.pop('projectId'), org=request.user.org).first()
            if not p: raise Http404
            d['project'] = p
        return Response(self.out(fn(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d), True))

    @action(detail=True, methods=['post'])
    def transfer(self, request, pk=None): return self._move(request, pk, svc.worker_transfer)

    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None): return self._move(request, pk, svc.worker_deactivate)

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None): return self._move(request, pk, svc.worker_reactivate)

    @action(detail=True, methods=['post'])
    def compliance(self, request, pk=None):
        ser = WorkerIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        return Response(self.out(svc.worker_compliance(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[w.document_no, w.name, w.gender, w.birth_year, w.mobile, w.id_type, f'XXXX{w.id_last4}', w.project.code if w.project_id else '', w.site.code if w.site_id else '',
                 w.contractor.legal_name if w.contractor_id else 'Departmental', w.trade.code, w.trade.category, w.bocw_reg_no, w.bocw_valid_to, w.induction_on,
                 w.induction_valid_to, w.status, ' '.join(svc.compliance_flags(w))] for w in self.filtered('export').order_by('name')]
        return csv_response('labour-register', ['Worker no', 'Name', 'Gender', 'Birth year', 'Mobile', 'ID type', 'ID', 'Project', 'Site', 'Contractor', 'Trade',
                                                'Category', 'BOCW reg no', 'BOCW valid to', 'Induction', 'Induction valid to', 'Status', 'Flags'], rows)


# ---- LB-03 rates ------------------------------------------------------------------------------------------------------
class RateIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    tradeId = serializers.UUIDField(required=False)
    contractorId = serializers.UUIDField(required=False, allow_null=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    rate = serializers.DecimalField(required=False, **M)
    unit = serializers.ChoiceField(choices=WAGE_UNITS, required=False)
    normalHours = serializers.DecimalField(max_digits=4, decimal_places=2, source='normal_hours', required=False)
    otMultiplier = serializers.DecimalField(max_digits=4, decimal_places=2, source='ot_multiplier', required=False)
    validFrom = serializers.DateField(source='valid_from', required=False)
    validTo = serializers.DateField(source='valid_to', required=False, allow_null=True)
    basis = serializers.CharField(max_length=300, required=False, allow_blank=True)


class RateViewSet(Base):
    resource = 'labour_rate'
    model = LabourRate
    related = ('entity', 'project', 'site', 'created_by', 'trade', 'contractor')

    def search_q(self, term): return Q(document_no__icontains=term) | Q(trade__code__icontains=term) | Q(trade__name__icontains=term) | Q(contractor__legal_name__icontains=term)

    @action(detail=False, methods=['get', 'post', 'delete'], url_path='minimum-wages')
    def minimum_wages(self, request):
        """⭐ Notified minimum wages per skill category (company-wide or per project); rate cards below them are refused."""
        from decimal import Decimal, InvalidOperation
        from .models import MinimumWage
        if request.method == 'GET':
            ents = [e for e in LegalEntity.objects.filter(org=request.user.org, is_active=True) if self.authz.check(self.resource, 'view', entity_id=e.pk).allowed]
            rows = MinimumWage.objects.filter(entity__in=ents).select_related('entity', 'project').order_by('category', '-valid_from')
            return Response({'items': [{'id': str(m.pk), 'entityId': str(m.entity_id), 'entity': m.entity.code, 'project': m.project.code if m.project_id else None,
                                        'projectId': str(m.project_id) if m.project_id else None, 'category': m.category, 'perDay': str(m.per_day),
                                        'validFrom': m.valid_from, 'reference': m.reference} for m in rows],
                             'canEdit': any(self.authz.check(self.resource, 'create_draft', entity_id=e.pk).allowed for e in ents)})
        if request.method == 'DELETE':
            m = MinimumWage.objects.filter(pk=request.query_params.get('id'), org=request.user.org).first()
            if not m: raise Http404
            self.entity(m.entity_id, 'create_draft'); m.delete()
            return Response(status=204)
        d = request.data
        e = self.entity(d.get('entityId') or (LegalEntity.objects.filter(org=request.user.org, is_active=True).order_by('code').values_list('pk', flat=True).first()), 'create_draft')
        if d.get('category') not in CATEGORIES: raise DomainError('Choose the skill category', field_errors={'category': ['Invalid']})
        try: amt = Decimal(str(d.get('perDay')))
        except (InvalidOperation, TypeError): raise DomainError('Enter the daily minimum wage', field_errors={'perDay': ['Invalid']})
        if amt <= 0: raise DomainError('Enter the daily minimum wage', field_errors={'perDay': ['Must be positive']})
        try: vf = date.fromisoformat(str(d.get('validFrom'))[:10])
        except ValueError: raise DomainError('Enter the effective date', field_errors={'validFrom': ['Invalid']})
        p = Project.objects.filter(pk=d['projectId'], org=request.user.org).first() if d.get('projectId') else None
        m = MinimumWage.objects.create(org=request.user.org, entity=e, project=p, category=d['category'], per_day=amt, valid_from=vf,
                                       reference=str(d.get('reference') or '')[:200], created_by=request.user)
        return Response({'id': str(m.pk)}, status=201)

    def resolve(self, d):
        if 'tradeId' in d: d['trade'] = self.trade(d.pop('tradeId'))
        if 'contractorId' in d: d['contractor'] = self.vendor(d.pop('contractorId'))
        if 'projectId' in d:
            pid = d.pop('projectId')
            d['project'] = Project.objects.filter(pk=pid, org=self.request.user.org).first() if pid else None
            if pid and not d['project']: raise Http404
        if 'siteId' in d: d['site'] = self.site(d.pop('siteId'))
        return d

    def out(self, r, detail=False):
        d = {**self.common(r), 'trade': {'id': str(r.trade_id), 'code': r.trade.code, 'name': r.trade.name}, 'contractor': vendor_ref(r.contractor),
             'siteId': str(r.site_id) if r.site_id else None, 'site': r.site.code if r.site_id else None, 'precedence': r.precedence,
             'scope': svc.PRECEDENCE_LABEL[r.precedence], 'rate': s(r.rate), 'unit': r.unit, 'normalHours': s(r.normal_hours), 'otMultiplier': s(r.ot_multiplier),
             'validFrom': r.valid_from, 'validTo': r.valid_to, 'basis': r.basis, 'rateVersion': r.rate_version, 'approvedAt': r.approved_at,
             'supersedesId': str(r.supersedes_id) if r.supersedes_id else None,
             'canRevise': r.status == 'approved' and self.can(r, 'create_draft')}
        if detail:
            d.update({'consumedLines': r.consumed_by.exclude(run__status__in=['cancelled', 'rejected']).count(), 'approvals': engine.history(r), 'files': file_list(r),
                      'versions': [{'id': str(x.pk), 'documentNo': x.document_no, 'rateVersion': x.rate_version, 'rate': s(x.rate), 'validFrom': x.valid_from,
                                    'validTo': x.valid_to, 'status': x.status}
                                   for x in LabourRate.objects.filter(entity_id=r.entity_id, trade_id=r.trade_id, contractor_id=r.contractor_id, project_id=r.project_id,
                                                                      site_id=r.site_id).exclude(status='cancelled').order_by('valid_from')]})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('trade'): qs = qs.filter(trade_id=q['trade'])
        if q.get('current'):
            on = business_date()
            qs = qs.filter(status='approved', valid_from__lte=on).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=on))
        return Response({'items': [self.out(r) for r in qs], 'nextCursor': None})

    def scope_filter(self, qs, action='view'):
        # Company-default / contractor rates carry no project; project-scoped readers still see them for their entity.
        base = super().scope_filter(qs, action)
        extra = qs.filter(project__isnull=True, entity_id__in=[e for e in self._readable_entities(action)])
        p = self.request.query_params.get('project')
        if p: extra = extra.none()
        return (base | extra).distinct()

    def _readable_entities(self, action):
        return [e.pk for e in LegalEntity.objects.filter(org=self.request.user.org) if self.authz.check(self.resource, action, entity_id=e.pk, project_id=None).allowed
                or any(self.authz.check(self.resource, action, entity_id=e.pk, project_id=p).allowed for p in Project.objects.filter(entity=e).values_list('pk', flat=True))]

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = [e for e in LegalEntity.objects.filter(org=request.user.org) if self.authz.check(self.resource, 'create_draft', entity_id=e.pk).allowed]
        e = ents[0] if ents else None
        eid = request.query_params.get('entity') or (str(e.pk) if e else None)
        return Response({'entities': [{'id': str(x.pk), 'name': x.name} for x in ents], 'units': WAGE_UNITS, 'canCreate': bool(ents),
                         'trades': [{'id': str(t.pk), 'code': t.code, 'name': t.name, 'unit': t.wage_unit} for t in LabourTrade.objects.filter(entity_id=eid, status='approved').order_by('code')] if eid else [],
                         'contractors': [vendor_ref(v) for v in Vendor.objects.filter(entity_id=eid, vendor_type='contractor', status='active').order_by('legal_name')] if eid else [],
                         'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name, 'sites': [{'id': str(x.pk), 'code': x.code} for x in p.sites.all()]}
                                      for p in Project.objects.filter(entity_id=eid).exclude(status='closed').order_by('code')] if eid else [],
                         'precedence': [{'level': k, 'label': v} for k, v in sorted(svc.PRECEDENCE_LABEL.items(), reverse=True)]})

    @action(detail=False, methods=['get'])
    def preview(self, request):
        q = request.query_params
        t = self.trade(q.get('trade'))
        if not t: raise Http404
        p = Project.objects.filter(pk=q.get('project'), org=request.user.org).first() if q.get('project') else None
        on = serializers.DateField().to_internal_value(q.get('on')) if q.get('on') else business_date()
        r = svc.resolve_rate(t.pk, q.get('contractor') or None, p.pk if p else None, q.get('site') or None, on, t.entity_id)
        if r and not self.can(r, 'view'): r = None
        return Response({'on': on, 'rate': self.out(r) if r else None})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = RateIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        e = self.entity(d.pop('entityId', None), 'create_draft')
        if not d.get('trade'): raise DomainError('Choose the trade', field_errors={'tradeId': ['Required']})
        return Response(self.out(svc.rate_create(request.user, self.authz, e, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = RateIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('entityId', None)
        return Response(self.out(svc.rate_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.rate_transition, pk)

    @action(detail=True, methods=['post'])
    def revise(self, request, pk=None):
        old = self._get(pk)
        if old.status != 'approved': raise DomainError('Only an approved rate can be revised', code='INVALID_TRANSITION', status=409)
        if LabourRate.objects.filter(supersedes=old).exclude(status__in=['cancelled', 'rejected']).exists():
            raise DomainError('A newer version of this rate already exists', code='REVISION_EXISTS', status=409)
        ser = RateIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        return Response(self.out(svc.rate_create(request.user, self.authz, old.entity, d, supersedes=old), True), status=201)

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[r.document_no, r.rate_version, r.trade.code, r.contractor.legal_name if r.contractor_id else '', r.project.code if r.project_id else '',
                 r.site.code if r.site_id else '', svc.PRECEDENCE_LABEL[r.precedence], s(r.rate), r.unit, s(r.ot_multiplier), r.valid_from, r.valid_to or '', r.status, r.basis]
                for r in self.filtered('export')]
        return csv_response('labour-rates', ['Doc no', 'Version', 'Trade', 'Contractor', 'Project', 'Site', 'Precedence', 'Rate', 'Unit', 'OT ×', 'From', 'To', 'Status', 'Basis'], rows)


# ---- LB-04 attendance -------------------------------------------------------------------------------------------------
class LineIn(serializers.Serializer):
    basis = serializers.ChoiceField(choices=['roster', 'aggregate'], default='roster')
    workerId = serializers.UUIDField(required=False, allow_null=True)
    tradeId = serializers.UUIDField(required=False, allow_null=True)
    present = serializers.BooleanField(default=True)
    timeIn = serializers.TimeField(source='time_in', required=False, allow_null=True)
    timeOut = serializers.TimeField(source='time_out', required=False, allow_null=True)
    otHours = serializers.DecimalField(max_digits=5, decimal_places=2, source='ot_hours', required=False, allow_null=True, min_value=Decimal('0'), max_value=Decimal('8'))
    headcount = serializers.IntegerField(required=False, min_value=1, max_value=500)
    capture = serializers.ChoiceField(choices=['qr', 'manual'], default='manual')
    correctionReason = serializers.CharField(max_length=500, source='correction_reason', required=False, allow_blank=True)


class SheetIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    siteId = serializers.UUIDField(required=False)
    contractorId = serializers.UUIDField(required=False, allow_null=True)
    workDate = serializers.DateField(source='work_date', required=False)
    shift = serializers.ChoiceField(choices=SHIFTS, required=False)
    shiftStart = serializers.TimeField(source='shift_start', required=False)
    shiftEnd = serializers.TimeField(source='shift_end', required=False)
    source = serializers.ChoiceField(choices=['qr_roster', 'manual'], required=False)
    workArea = serializers.CharField(max_length=200, source='work_area', required=False, allow_blank=True)
    remarks = serializers.CharField(required=False, allow_blank=True)
    prefill = serializers.BooleanField(required=False, default=True)
    lines = LineIn(many=True, required=False)


class AttendanceViewSet(Base):
    resource = 'labour_attendance'
    model = AttendanceSheet
    related = ('entity', 'project', 'site', 'created_by', 'contractor')

    def out(self, sh, detail=False):
        d = {**self.common(sh), 'siteId': str(sh.site_id), 'site': sh.site.code, 'siteName': sh.site.name, 'contractor': vendor_ref(sh.contractor),
             'workDate': sh.work_date, 'shift': sh.shift, 'shiftStart': sh.shift_start, 'shiftEnd': sh.shift_end, 'source': sh.source, 'workArea': sh.work_area,
             'remarks': sh.remarks, 'approvedAt': sh.approved_at, 'totals': svc.sheet_totals(sh),
             'markedLocation': sh.marked_location, 'markedDistanceM': sh.marked_distance_m, 'markedLat': sh.marked_lat, 'markedLng': sh.marked_lng}
        if detail:
            lines = list(sh.lines.select_related('worker', 'wage_line__run').order_by('basis', 'trade_code', 'worker__name'))
            d.update({'lines': [{'id': str(l.pk), 'basis': l.basis, 'workerId': str(l.worker_id) if l.worker_id else None, 'worker': l.worker.name if l.worker_id else None,
                                 'workerNo': l.worker.document_no if l.worker_id else None, 'tradeId': str(l.trade_id), 'trade': l.trade_code, 'tradeName': l.trade_name,
                                 'category': l.category, 'present': l.present, 'timeIn': l.time_in, 'timeOut': l.time_out, 'hours': s(l.hours), 'otHours': s(l.ot_hours),
                                 'headcount': l.headcount, 'capture': l.capture, 'correctionReason': l.correction_reason,
                                 'location': l.location, 'distanceM': l.distance_m, 'lat': l.lat, 'lng': l.lng,
                                 'wageRun': l.wage_line.run.document_no if l.wage_line_id else None,
                                 'block': svc.worker_block(l.worker, sh) if l.worker_id and sh.status in svc.EDITABLE and l.present else None} for l in lines],
                      'overlaps': svc.overlap_clashes(sh, ('in_review', 'approved')) if sh.status in svc.EDITABLE + ('in_review',) else [],
                      'candidates': [{'id': str(w.pk), 'documentNo': w.document_no, 'name': w.name, 'trade': w.trade.code} for w in svc.roster_candidates(sh)
                                     if w.pk not in {l.worker_id for l in lines}] if sh.status in svc.EDITABLE else [],
                      'trades': [{'id': str(t.pk), 'code': t.code, 'name': t.name} for t in LabourTrade.objects.filter(entity_id=sh.entity_id, status='approved').order_by('code')],
                      'approvals': engine.history(sh), 'files': file_list(sh)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('site'): qs = qs.filter(site_id=q['site'])
        if q.get('from'): qs = qs.filter(work_date__gte=q['from'])
        if q.get('to'): qs = qs.filter(work_date__lte=q['to'])
        return Response({'items': [self.out(x) for x in qs.order_by('-work_date', '-created_at')[:500]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        p = self.project(request.query_params.get('project'))
        dummy = AttendanceSheet(org=p.org, entity=p.entity, project=p, created_by=request.user, updated_by=request.user)
        return Response({'sites': [{'id': str(x.pk), 'code': x.code, 'name': x.name} for x in p.sites.filter(is_active=True)],
                         'contractors': [vendor_ref(v) for v in Vendor.objects.filter(entity=p.entity, vendor_type='contractor', status='active').order_by('legal_name')],
                         'shifts': [{'code': k, 'start': a, 'end': b} for k, (a, b) in svc.SHIFT_TIMES.items()],
                         'canCreate': p.status != 'closed' and self.authz.can(self.resource, 'create_draft', dummy).allowed})

    def resolve_lines(self, rows):
        out = []
        for r in rows:
            r = dict(r)
            wid, tid = r.pop('workerId', None), r.pop('tradeId', None)
            r['worker'] = LabourWorker.objects.filter(pk=wid, org=self.request.user.org).select_related('trade').first() if wid else None
            r['trade'] = self.trade(tid)
            out.append(r)
        return out

    def resolve(self, d):
        if 'siteId' in d: d['site'] = self.site(d.pop('siteId'))
        if 'contractorId' in d: d['contractor'] = self.vendor(d.pop('contractorId'))
        return d

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = SheetIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        p = self.project(d.pop('projectId', None), 'create_draft')
        rows = d.pop('lines', None)
        sh = svc.sheet_create(request.user, self.authz, p, d)
        if rows is not None: sh = svc.sheet_update(request.user, self.authz, sh, sh.version, {}, self.resolve_lines(rows))
        svc.mark_location(sh, request.data.get('lat'), request.data.get('lng'))
        return Response(self.out(sh, True), status=201)

    def partial_update(self, request, pk=None):
        ser = SheetIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        rows = self.resolve_lines(d.pop('lines')) if 'lines' in d else None
        for k in ('projectId', 'prefill'): d.pop(k, None)
        sh = svc.sheet_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d, rows)
        if 'lat' in request.data: svc.mark_location(sh, request.data.get('lat'), request.data.get('lng'))
        return Response(self.out(sh, True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.sheet_transition, pk)

    @action(detail=True, methods=['post'])
    def scan(self, request, pk=None):
        sh = self._get(pk)
        code = str(request.data.get('worker', '')).strip()
        w = LabourWorker.objects.filter(org=request.user.org).filter(Q(document_no__iexact=code) | Q(pk=code if len(code) == 36 else None)).select_related('trade').first()
        if not w: raise DomainError('Worker QR / number not found', code='UNKNOWN_WORKER', status=404)
        at = serializers.TimeField().to_internal_value(request.data['at']) if request.data.get('at') else svc.timezone.localtime().time().replace(second=0, microsecond=0)
        sh, line = svc.sheet_scan(request.user, self.authz, sh, w, at, request.data.get('lat'), request.data.get('lng'))
        return Response({**self.out(sh, True), 'scanned': {'worker': w.name, 'timeIn': line.time_in, 'timeOut': line.time_out}})

    @action(detail=True, methods=['post'])
    def prefill(self, request, pk=None):
        sh = self._get(pk)
        with transaction.atomic():
            ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
            sh = AttendanceSheet.objects.select_for_update().get(pk=sh.pk)
            svc.editable(request.user, self.authz, sh, ser.validated_data['expectedVersion'])
            svc._prefill(sh)
            svc.stamp(sh, request.user, 'prefill')
        return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = []
        for sh in self.filtered('export').order_by('work_date'):
            for l in sh.lines.select_related('worker'):
                rows.append([sh.document_no, sh.work_date, sh.shift, sh.site.code, sh.contractor.legal_name if sh.contractor_id else 'Departmental', sh.status,
                             l.worker.document_no if l.worker_id else '', l.worker.name if l.worker_id else f'Crew ({l.headcount})', l.trade_code, l.basis,
                             'P' if l.present else 'A', l.time_in or '', l.time_out or '', s(l.hours), s(l.ot_hours), l.headcount, l.capture, l.correction_reason])
        return csv_response('labour-attendance', ['Roster', 'Date', 'Shift', 'Site', 'Contractor', 'Status', 'Worker no', 'Worker', 'Trade', 'Basis', 'P/A',
                                                  'In', 'Out', 'Hours', 'OT', 'Headcount', 'Capture', 'Correction'], rows)


# ---- LB-05 wages ------------------------------------------------------------------------------------------------------
class RunIn(serializers.Serializer):
    projectId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    contractorId = serializers.UUIDField(required=False, allow_null=True)
    periodFrom = serializers.DateField(source='period_from', required=False)
    periodTo = serializers.DateField(source='period_to', required=False)
    responsibility = serializers.ChoiceField(choices=RESPONSIBILITY, required=False)
    pfPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='pf_pct', required=False)
    esiPct = serializers.DecimalField(max_digits=5, decimal_places=2, source='esi_pct', required=False)
    remarks = serializers.CharField(required=False, allow_blank=True)


class AdjIn(serializers.Serializer):
    lineId = serializers.UUIDField(source='line_id')
    advance = serializers.DecimalField(required=False, **M)
    otherDeduction = serializers.DecimalField(source='other_deduction', required=False, **M)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


def wage_line_out(l):
    return {'id': str(l.pk), 'workerId': str(l.worker_id) if l.worker_id else None, 'worker': l.worker.name if l.worker_id else f'Crew ({l.headcount})',
            'workerNo': l.worker.document_no if l.worker_id else None, 'trade': l.trade_code, 'tradeName': l.trade_name, 'category': l.category, 'headcount': l.headcount,
            'days': s(l.days), 'hours': s(l.hours), 'otHours': s(l.ot_hours), 'rateCard': l.rate_card.document_no if l.rate_card_id else None, 'rate': s(l.rate),
            'unit': l.unit, 'otMultiplier': s(l.ot_multiplier), 'basic': s(l.basic), 'otAmount': s(l.ot_amount), 'gross': s(l.gross), 'pf': s(l.pf), 'esi': s(l.esi),
            'advance': s(l.advance), 'otherDeduction': s(l.other_deduction), 'deductionNote': l.deduction_note, 'net': s(l.net), 'exception': l.exception,
            'exceptionNote': l.exception_note, 'payable': l.payable, 'paid': s(l.paid), 'outstanding': s(l.net - l.paid) if l.payable else '0',
            'payMode': l.worker.pay_mode if l.worker_id else None, 'bankLast4': l.worker.bank_last4 if l.worker_id else None,
            'uan': l.worker.uan if l.worker_id else None}


class WageRunViewSet(Base):
    resource = 'labour_wage'
    model = WageRun
    related = ('entity', 'project', 'created_by', 'contractor')

    def out(self, r, detail=False):
        d = {**self.common(r), 'contractor': vendor_ref(r.contractor), 'periodFrom': r.period_from, 'periodTo': r.period_to, 'responsibility': r.responsibility,
             'pfPct': s(r.pf_pct), 'esiPct': s(r.esi_pct), 'gross': s(r.gross), 'deductions': s(r.deductions), 'net': s(r.net), 'blockedLines': r.blocked_lines,
             'frozenAt': r.frozen_at, 'approvedAt': r.approved_at, 'remarks': r.remarks,
             'canPay': r.status == 'approved' and r.responsibility == 'direct' and self.authz.check('labour_payment', 'create_draft', entity_id=r.entity_id, project_id=r.project_id).allowed}
        if detail:
            lines = list(r.lines.select_related('worker', 'rate_card'))
            d.update({'lines': [wage_line_out(l) for l in lines], 'paid': s(sum((l.paid for l in lines), svc.Z)),
                      'batches': [{'id': str(b.pk), 'documentNo': b.document_no, 'status': b.status, 'total': s(b.total), 'paidTotal': s(b.paid_total)} for b in r.batches.all()],
                      'approvals': engine.history(r), 'files': file_list(r)})
        return d

    def list(self, request): return Response({'items': [self.out(r) for r in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        p = self.project(request.query_params.get('project'))
        dummy = WageRun(org=p.org, entity=p.entity, project=p, created_by=request.user, updated_by=request.user)
        return Response({'contractors': [vendor_ref(v) for v in Vendor.objects.filter(entity=p.entity, vendor_type='contractor', status='active').order_by('legal_name')],
                         'canCreate': p.status != 'closed' and self.authz.can(self.resource, 'create_draft', dummy).allowed})

    @action(detail=False, methods=['get'])
    def exceptions(self, request):
        lines = svc.exception_queue(self.filtered())
        return Response({'items': [{**wage_line_out(l), 'runId': str(l.run_id), 'runNo': l.run.document_no, 'project': l.run.project.code,
                                    'period': f'{l.run.period_from} → {l.run.period_to}'} for l in lines]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = RunIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        p = self.project(d.pop('projectId', None), 'create_draft')
        if 'contractorId' in d: d['contractor'] = self.vendor(d.pop('contractorId'))
        return Response(self.out(svc.run_create(request.user, self.authz, p, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = RunIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('projectId', None)
        if 'contractorId' in d: d['contractor'] = self.vendor(d.pop('contractorId'))
        return Response(self.out(svc.run_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.run_transition, pk)

    @action(detail=True, methods=['post'])
    def recompute(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        return Response(self.out(svc.run_recompute(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion']), True))

    @action(detail=True, methods=['post'])
    def adjust(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        rows = AdjIn(data=request.data.get('lines', []), many=True); rows.is_valid(raise_exception=True)
        return Response(self.out(svc.run_adjust(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'], [dict(x) for x in rows.validated_data]), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = []
        for r in self.filtered('export'):
            for l in r.lines.select_related('worker'):
                o = wage_line_out(l)
                rows.append([r.document_no, r.period_from, r.period_to, r.status, r.responsibility, o['workerNo'] or '', o['worker'], o['trade'], o['days'], o['otHours'],
                             o['rate'], o['unit'], o['basic'], o['otAmount'], o['gross'], o['pf'], o['esi'], o['advance'], o['otherDeduction'], o['net'], o['paid'], l.exception])
        return csv_response('wage-register', ['Run', 'From', 'To', 'Status', 'Responsibility', 'Worker no', 'Worker', 'Trade', 'Days', 'OT hrs', 'Rate', 'Unit',
                                              'Basic', 'OT', 'Gross', 'PF', 'ESI', 'Advance', 'Other', 'Net', 'Paid', 'Exception'], rows)


# ---- LB-06 payments ---------------------------------------------------------------------------------------------------
class PayLineIn(serializers.Serializer):
    wageLineId = serializers.UUIDField(source='wage_line_id')
    amount = serializers.DecimalField(required=False, allow_null=True, **M)


class BatchIn(serializers.Serializer):
    runId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    mode = serializers.ChoiceField(choices=PAY_MODES, required=False)
    payDate = serializers.DateField(source='pay_date', required=False)
    bankAccount = serializers.CharField(max_length=120, source='bank_account', required=False, allow_blank=True)
    remarks = serializers.CharField(required=False, allow_blank=True)
    lines = PayLineIn(many=True, required=False)


class OutcomeIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    lineId = serializers.UUIDField()
    outcome = serializers.ChoiceField(choices=['success', 'failed'])
    reference = serializers.CharField(max_length=60, required=False, allow_blank=True, default='')
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class PaymentBatchViewSet(Base):
    resource = 'labour_payment'
    model = PaymentBatch
    related = ('entity', 'project', 'created_by', 'run')

    def out(self, b, detail=False):
        d = {**self.common(b), 'runId': str(b.run_id), 'runNo': b.run.document_no, 'period': f'{b.run.period_from} → {b.run.period_to}', 'mode': b.mode,
             'bankAccount': b.bank_account, 'payDate': b.pay_date, 'total': s(b.total), 'paidTotal': s(b.paid_total), 'approvedAt': b.approved_at, 'remarks': b.remarks,
             'canReconcile': b.status in ('approved', 'part_disbursed') and self.can(b, 'reconcile')}
        if detail:
            d.update({'lines': [{'id': str(pl.pk), 'wageLineId': str(pl.wage_line_id), 'worker': pl.wage_line.worker.name if pl.wage_line.worker_id else pl.wage_line.trade_name,
                                 'workerNo': pl.wage_line.worker.document_no if pl.wage_line.worker_id else None, 'trade': pl.wage_line.trade_code,
                                 'payMode': pl.wage_line.worker.pay_mode if pl.wage_line.worker_id else None,
                                 'account': (f'XXXX{pl.wage_line.worker.bank_last4} · {pl.wage_line.worker.ifsc}' if pl.wage_line.worker.pay_mode == 'bank' else pl.wage_line.worker.upi_id) if pl.wage_line.worker_id else '',
                                 'net': s(pl.wage_line.net), 'amount': s(pl.amount), 'state': pl.state,
                                 'attempts': [{'no': a.attempt_no, 'outcome': a.outcome, 'reference': a.reference, 'reason': a.reason, 'by': svc.who(a.by), 'at': a.at}
                                              for a in pl.attempts.select_related('by')]}
                                for pl in b.lines.select_related('wage_line__worker').order_by('wage_line__worker__name')],
                      'approvals': engine.history(b), 'files': file_list(b)})
        return d

    def list(self, request): return Response({'items': [self.out(b) for b in self.filtered()], 'nextCursor': None})
    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        runs = self.scope_filter(WageRun.objects.filter(org=request.user.org, status='approved', responsibility='direct').select_related('project'), 'create_draft')
        if request.query_params.get('project'): runs = runs.filter(project_id=request.query_params['project'])
        out = []
        for r in runs:
            due = [l for l in r.lines.filter(payable=True).select_related('worker') if svc.outstanding(l) > 0]
            if due: out.append({'id': str(r.pk), 'documentNo': r.document_no, 'project': r.project.code, 'period': f'{r.period_from} → {r.period_to}',
                                'lines': [{'id': str(l.pk), 'worker': l.worker.name if l.worker_id else l.trade_name, 'payMode': l.worker.pay_mode if l.worker_id else None,
                                           'outstanding': s(svc.outstanding(l))} for l in due]})
        can = any(self.authz.check(self.resource, 'create_draft', entity_id=e).allowed for e in LegalEntity.objects.filter(org=request.user.org).values_list('pk', flat=True))
        return Response({'runs': out, 'modes': PAY_MODES, 'canCreate': can})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = BatchIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        run = WageRun.objects.filter(pk=d.pop('runId', None), org=request.user.org).first()
        if not run or not self.authz.check(self.resource, 'create_draft', entity_id=run.entity_id, project_id=run.project_id).allowed: raise Http404
        rows = [dict(x) for x in d.pop('lines', [])]
        return Response(self.out(svc.batch_create(request.user, self.authz, run, d, rows), True), status=201)

    def partial_update(self, request, pk=None):
        ser = BatchIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('runId', None)
        rows = [dict(x) for x in d.pop('lines')] if 'lines' in d else None
        return Response(self.out(svc.batch_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d, rows), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.batch_transition, pk)

    @action(detail=True, methods=['post'])
    def outcome(self, request, pk=None):
        ser = OutcomeIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(svc.batch_outcome(request.user, self.authz, self._get(pk), d['expectedVersion'], d['lineId'], d['outcome'], d['reference'], d['reason']), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = []
        for b in self.filtered('export'):
            for pl in b.lines.select_related('wage_line__worker'):
                last = pl.attempts.order_by('-attempt_no').first()
                w = pl.wage_line.worker
                rows.append([b.document_no, b.run.document_no, b.pay_date, b.mode, b.status, w.document_no if w else '', w.name if w else pl.wage_line.trade_name,
                             f'XXXX{w.bank_last4}' if w and w.bank_last4 else '', w.ifsc if w else '', s(pl.amount), pl.state, last.reference if last else '', pl.attempts.count()])
        return csv_response('wage-payments', ['Batch', 'Run', 'Pay date', 'Mode', 'Status', 'Worker no', 'Payee', 'Account', 'IFSC', 'Amount', 'State', 'Reference', 'Attempts'], rows)


# ---- LB-07 count ------------------------------------------------------------------------------------------------------
class LabourCountViewSet(Base):
    resource = 'labour_count'

    def _report(self, request):
        q = request.query_params
        p = self.project(q.get('project'), 'view')
        site = self.site(q.get('site'))
        if site and site.project_id != p.pk: raise Http404
        df = serializers.DateField()
        to = df.to_internal_value(q['to']) if q.get('to') else business_date()
        fr = df.to_internal_value(q['from']) if q.get('from') else to
        if (to - fr).days > 92: raise DomainError('Choose at most a quarter', field_errors={'from': ['Range too long']})
        c = q.get('contractor') or '*'
        if c == 'departmental': c = None
        return p, svc.labour_count(p, site, c, fr, to)

    def list(self, request):
        p, data = self._report(request)
        return Response({**data, 'project': {'id': str(p.pk), 'code': p.code, 'name': p.name},
                         'sites': [{'id': str(x.pk), 'code': x.code} for x in p.sites.all()],
                         'contractors': [vendor_ref(v) for v in Vendor.objects.filter(entity=p.entity, vendor_type='contractor', status='active').order_by('legal_name')]})

    @action(detail=False, methods=['get'])
    def export(self, request):
        p, data = self._report(request)
        rows = [[r['date'], r['shift'], r['site'], r['contractor'], r['trade'], r['tradeName'], r['confirmed'], r['aggregate'], r['hours']] for r in data['rows']]
        rows += [[], ['Reconciliation'], ['Date', 'Shift', 'Site', 'Confirmed', 'Aggregate', 'Total', 'DPR manpower', 'Variance']]
        rows += [[r['date'], r['shift'], r['site'], r['confirmed'], r['aggregate'], r['total'], r['dprManpower'], r['variance']] for r in data['reconciliation']]
        return csv_response(f'labour-count-{p.code}', ['Date', 'Shift', 'Site', 'Contractor', 'Trade', 'Trade name', 'Confirmed (unique)', 'Aggregate (manual)', 'Hours'], rows)

    @action(detail=False, methods=['get'], url_path='contractors-register')
    def contractors_register(self, request):
        """⭐ CLRA Form XII — register of contractors for a project: nature of work, licence (Form VI) and the highest daily
        workmen count in the last 30 days; flags contractors at 20+ workmen without a valid licence."""
        from datetime import timedelta
        from django.db.models import Max, Sum
        from .models import AttendanceLine
        p = self.project(request.query_params.get('project'), 'view')
        today = business_date()
        since = today - timedelta(days=30)
        daily = (AttendanceLine.objects.filter(sheet__project=p, sheet__contractor__isnull=False, sheet__status='approved', present=True, sheet__work_date__gte=since)
                 .values('sheet__contractor_id', 'sheet__work_date').annotate(n=Sum('headcount')))
        peak = {}
        for r in daily: peak[r['sheet__contractor_id']] = max(peak.get(r['sheet__contractor_id'], 0), r['n'])
        ids = set(peak) | set(AttendanceLine.objects.filter(sheet__project=p, sheet__contractor__isnull=False).values_list('sheet__contractor_id', flat=True).distinct())
        rows = []
        for v in Vendor.objects.filter(pk__in=ids).order_by('legal_name'):
            lic = svc.clra_licence(v.pk, today)
            trades = sorted(set(AttendanceLine.objects.filter(sheet__project=p, sheet__contractor=v).values_list('trade_name', flat=True)))
            n = peak.get(v.pk, 0)
            state = 'licensed' if lic else ('licence_required' if n >= svc.CLRA_THRESHOLD else 'below_threshold')
            if lic and lic.expires_on and (lic.expires_on - today).days <= 30: state = 'licence_expiring'
            rows.append({'contractor': vendor_ref(v), 'address': ', '.join(x for x in (v.address, v.city, v.state) if x), 'natureOfWork': trades,
                         'licence': {'reference': lic.reference, 'validFrom': lic.valid_from, 'expiresOn': lic.expires_on} if lic else None,
                         'peakWorkmen30d': n, 'state': state})
        return Response({'project': {'id': str(p.pk), 'code': p.code, 'name': p.name}, 'threshold': svc.CLRA_THRESHOLD, 'asOf': today, 'rows': rows,
                         'basis': 'Confirmed rosters, last 30 days; licence = approved vendor document "Labour licence (CLRA Form VI)" valid today'})
