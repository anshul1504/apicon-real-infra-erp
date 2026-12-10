"""AS-01–06 scoped asset API. Out-of-scope records are concealed (404); every write carries expectedVersion."""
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
from vendors.models import Vendor
from workflow import engine
from . import services as svc
from .models import (AssetVerification, VerificationLine, Asset, AssetIssue, AssetDisposal, DepreciationRun, MaintenanceJob, CATEGORY_POLICY, METHODS, CONDITIONS, RECIPIENT_TYPES,
                     DISPOSAL_TYPES, JOB_KINDS, JOB_STAGES, PRIORITIES, AVAILABILITY)

s = svc.s
M = dict(max_digits=14, decimal_places=2)


def ref(o, name='name'): return {'id': str(o.pk), 'name': getattr(o, name)} if o else None
def vendor_ref(v): return {'id': str(v.pk), 'name': v.legal_name} if v else None
def user_ref(u): return {'id': str(u.pk), 'name': svc.who(u)} if u else None


def asset_ref(a):
    return {'id': str(a.pk), 'tag': a.tag, 'name': a.name, 'category': a.category, 'availability': a.availability, 'status': a.status,
            'documentNo': a.document_no}


class Base(ScopedViewSetMixin, viewsets.ViewSet):
    model = None
    related = ('entity', 'project', 'site', 'created_by')
    maker_only = True

    def qs(self): return self.model.objects.filter(org=self.request.user.org).select_related(*self.related)
    def _get(self, pk): return self.get_object_or_404(self.qs(), pk)

    def entity(self, pk, act='view'):
        e = LegalEntity.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
        if not e or not self.authz.check(self.resource, act, entity_id=e.pk).allowed: raise Http404
        return e

    def place(self, d):
        if 'projectId' in d:
            pk = d.pop('projectId')
            d['project'] = Project.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
            if pk and not d['project']: raise DomainError('Unknown project', field_errors={'projectId': ['Invalid']})
        if 'siteId' in d:
            pk = d.pop('siteId')
            d['site'] = Site.objects.filter(pk=pk, project__org=self.request.user.org).first() if pk else None
            if pk and not d['site']: raise DomainError('Unknown site', field_errors={'siteId': ['Invalid']})
        for key, field in (('vendorId', 'vendor'), ('recipientVendorId', 'recipient_vendor')):
            if key in d:
                pk = d.pop(key)
                d[field] = Vendor.objects.filter(pk=pk, org=self.request.user.org).first() if pk else None
                if pk and not d[field]: raise DomainError('Unknown vendor', field_errors={key: ['Invalid']})
        for key, field in (('custodianId', 'custodian'), ('recipientId', 'recipient')):
            if key in d: d[field] = svc.org_user(self.request.user.org_id, d.pop(key), key)
        return d

    def asset(self, pk, act='view'):
        a = Asset.objects.filter(pk=pk, org=self.request.user.org).select_related('entity', 'project', 'site').first() if pk else None
        if not a or not self.authz.can('asset', 'view', a).allowed: raise DomainError('Unknown asset', field_errors={'assetId': ['Invalid']})
        return a

    def filtered(self, act='view'):
        qs = self.scope_filter(self.qs(), act)
        q = self.request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('asset') and hasattr(self.model, 'asset'): qs = qs.filter(asset_id=q['asset'])
        term = q.get('search', '').strip()
        if term: qs = qs.filter(self.search_q(term))
        return qs.order_by('-created_at', 'pk')

    def search_q(self, term): return Q(document_no__icontains=term)

    def common(self, o):
        return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status, 'version': o.version, 'entityId': str(o.entity_id),
                'entity': o.entity.name, 'projectId': str(o.project_id) if o.project_id else None,
                'project': o.project.name if o.project_id else None, 'projectCode': o.project.code if o.project_id else None,
                'siteId': str(o.site_id) if o.site_id else None, 'site': o.site.code if o.site_id else None,
                'createdBy': svc.who(o.created_by), 'createdAt': o.created_at,
                'permittedTransitions': svc.transitions(o, self.authz, self.request.user, self.maker_only),
                'canEdit': o.status in svc.EDITABLE and (o.created_by_id == self.request.user.pk or not self.maker_only)
                           and self.authz.can(o.RESOURCE, 'edit_draft', o).allowed}

    def can(self, o, act): return self.authz.can(o.RESOURCE, act, o).allowed

    def act(self, request, fn, pk):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        return Response(self.out(fn(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note']), True))

    def creatable_entities(self):
        return [e for e in LegalEntity.objects.filter(org=self.request.user.org) if self.authz.check(self.resource, 'create_draft', entity_id=e.pk).allowed]


class Act(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')


class Versioned(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


# ---- AS-01 asset master -----------------------------------------------------------------------------------------------
class AssetIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    custodianId = serializers.UUIDField(required=False, allow_null=True)
    vendorId = serializers.UUIDField(required=False, allow_null=True)
    tag = serializers.CharField(max_length=30, required=False)
    name = serializers.CharField(max_length=160, required=False)
    category = serializers.ChoiceField(choices=list(CATEGORY_POLICY), required=False)
    make = serializers.CharField(max_length=80, required=False, allow_blank=True)
    modelNo = serializers.CharField(max_length=80, source='model_no', required=False, allow_blank=True)
    serialNo = serializers.CharField(max_length=80, source='serial_no', required=False, allow_blank=True)
    location = serializers.CharField(max_length=200, required=False, allow_blank=True)
    invoiceNo = serializers.CharField(max_length=60, source='invoice_no', required=False, allow_blank=True)
    poRef = serializers.CharField(max_length=60, source='po_ref', required=False, allow_blank=True)
    acquisitionDate = serializers.DateField(source='acquisition_date', required=False)
    cost = serializers.DecimalField(**M, required=False)
    method = serializers.ChoiceField(choices=METHODS, required=False)
    lifeMonths = serializers.IntegerField(source='life_months', min_value=1, required=False, allow_null=True)
    wdvRate = serializers.DecimalField(max_digits=6, decimal_places=2, source='wdv_rate', required=False, allow_null=True)
    residualValue = serializers.DecimalField(**M, source='residual_value', required=False, allow_null=True)
    policyBasis = serializers.CharField(max_length=300, source='policy_basis', required=False, allow_blank=True)
    openingAccumulated = serializers.DecimalField(**M, source='opening_accumulated', required=False)
    openingAsOf = serializers.DateField(source='opening_as_of', required=False, allow_null=True)
    critical = serializers.BooleanField(required=False)
    calibrationRequired = serializers.BooleanField(source='calibration_required', required=False)
    calibrationValidTo = serializers.DateField(source='calibration_valid_to', required=False, allow_null=True)
    calibrationCertNo = serializers.CharField(max_length=60, source='calibration_cert_no', required=False, allow_blank=True)
    insurancePolicy = serializers.CharField(max_length=60, source='insurance_policy', required=False, allow_blank=True)
    insuranceValidTo = serializers.DateField(source='insurance_valid_to', required=False, allow_null=True)
    serviceIntervalDays = serializers.IntegerField(source='service_interval_days', min_value=1, required=False, allow_null=True)
    nextServiceDue = serializers.DateField(source='next_service_due', required=False, allow_null=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class AssetViewSet(Base):
    resource = 'asset'
    model = Asset
    related = ('entity', 'project', 'site', 'created_by', 'custodian', 'vendor', 'commissioned_by')

    def search_q(self, term):
        return Q(tag__icontains=term) | Q(name__icontains=term) | Q(serial_no__icontains=term) | Q(document_no__icontains=term) | Q(make__icontains=term)

    def out(self, a, detail=False):
        cust = svc.open_custody(a) if a.availability in ('issued', 'reserved') else None
        d = {**self.common(a), 'tag': a.tag, 'name': a.name, 'category': a.category, 'categoryLabel': CATEGORY_POLICY.get(a.category, ('',))[0],
             'make': a.make, 'modelNo': a.model_no, 'serialNo': a.serial_no, 'location': a.location, 'custodian': user_ref(a.custodian),
             'vendor': vendor_ref(a.vendor), 'invoiceNo': a.invoice_no, 'poRef': a.po_ref, 'acquisitionDate': a.acquisition_date, 'cost': s(a.cost),
             'method': a.method, 'lifeMonths': a.life_months, 'wdvRate': s(a.wdv_rate), 'residualValue': s(a.residual_value), 'policyBasis': a.policy_basis,
             'openingAccumulated': s(a.opening_accumulated), 'openingAsOf': a.opening_as_of, 'lastVerifiedOn': a.last_verified_on,
             'lastVerification': a.last_verification, 'accumulated': s(a.accumulated), 'bookValue': s(a.book_value), 'depPostedTo': a.dep_posted_to,
             'putToUseOn': a.put_to_use_on, 'availability': a.availability, 'critical': a.critical, 'calibrationRequired': a.calibration_required,
             'calibrationValidTo': a.calibration_valid_to, 'calibrationCertNo': a.calibration_cert_no, 'insurancePolicy': a.insurance_policy,
             'insuranceValidTo': a.insurance_valid_to, 'serviceIntervalDays': a.service_interval_days, 'nextServiceDue': a.next_service_due,
             'disposedOn': a.disposed_on, 'notes': a.notes, 'archivedAt': a.archived_at, 'archiveReason': a.archive_reason, 'flags': svc.flags(a),
             'holder': {'documentNo': cust.document_no, 'id': str(cust.pk), 'name': cust.recipient_name, 'dueReturn': cust.due_return, 'status': cust.status} if cust else None}
        if detail:
            d.update({'commissionedAt': a.commissioned_at, 'commissionedBy': svc.who(a.commissioned_by), 'commissionNote': a.commission_note,
                      'canCommission': a.status == 'approved' and self.can(a, 'commission'),
                      'canMaintain': a.status in ('approved', 'active') and self.can(a, 'commission'),
                      'canArchive': a.status in ('approved', 'disposed') and self.can(a, 'archive'),
                      'canIssue': a.availability == 'available' and self.authz.can('asset_issue', 'create_draft', AssetIssue(org=a.org, entity=a.entity, project=a.project, site=a.site)).allowed,
                      'canDispose': a.status in ('active', 'approved') and self.authz.can('asset_disposal', 'create_draft', AssetDisposal(org=a.org, entity=a.entity, project=a.project, site=a.site)).allowed,
                      'canLogJob': a.status in ('active', 'approved') and self.authz.can('asset_maintenance', 'create_draft', MaintenanceJob(org=a.org, entity=a.entity, project=a.project, site=a.site)).allowed,
                      'custody': [{'id': str(i.pk), 'documentNo': i.document_no, 'status': i.status, 'recipient': i.recipient_name, 'recipientType': i.recipient_type,
                                   'issueDate': i.issue_date, 'dueReturn': i.due_return, 'returnedOn': i.returned_on, 'conditionOut': i.condition_out,
                                   'conditionIn': i.condition_in, 'exceptions': svc.issue_exceptions(i)}
                                  for i in a.issues.exclude(status='cancelled').order_by('-issue_date', '-created_at')[:50]],
                      'jobs': [{'id': str(j.pk), 'documentNo': j.document_no, 'status': j.status, 'kind': j.kind, 'task': j.task, 'stage': j.stage,
                                'priority': j.priority, 'dueDate': j.due_date, 'completedOn': j.completed_on, 'totalCost': s(j.total_cost), 'blocksIssue': j.blocks_issue}
                               for j in a.jobs.exclude(status='cancelled').order_by('-created_at')[:50]],
                      'depreciation': [{'runId': str(l.run_id), 'documentNo': l.run.document_no, 'from': l.period_start, 'to': l.period_end, 'days': l.days,
                                        'opening': s(l.opening_book), 'charge': s(l.charge), 'closing': s(l.closing_book), 'posted': l.posted, 'reversed': l.reversed,
                                        'status': l.run.status} for l in a.depreciation.select_related('run').exclude(run__status='cancelled').order_by('-period_end')[:60]],
                      'projection': svc.schedule(a, 5),
                      'disposals': [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'type': x.disposal_type, 'value': s(x.value),
                                     'gainLoss': s(x.gain_loss), 'effectiveDate': x.effective_date} for x in a.disposals.all()],
                      'approvals': engine.history(a), 'files': file_list(a)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('availability'): qs = qs.filter(availability=q['availability'])
        if q.get('category'): qs = qs.filter(category=q['category'])
        if q.get('custodian'): qs = qs.filter(custodian_id=q['custodian'])
        if q.get('due'): qs = svc.due_list(qs=qs)
        if q.get('ids'): qs = qs.filter(pk__in=[x for x in q['ids'].split(',') if len(x) == 36][:500])
        if not q.get('status') and not q.get('all'): qs = qs.exclude(status__in=['cancelled', 'archived'])
        items = [self.out(a) for a in qs.order_by('tag')[:2000]]
        if q.get('flag'): items = [i for i in items if any(f.startswith(q['flag']) for f in i['flags'])]
        return Response({'items': items, 'nextCursor': None, 'summary': svc.register_summary(qs)})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = self.creatable_entities()
        visible = [e for e in LegalEntity.objects.filter(org=request.user.org) if self.authz.check(self.resource, 'view', entity_id=e.pk).allowed]
        eids = [e.pk for e in visible]
        projects = [p for p in Project.objects.filter(org=request.user.org, entity_id__in=eids).exclude(status='closed').order_by('code')
                    if self.authz.check(self.resource, 'view', entity_id=p.entity_id, project_id=p.pk).allowed]
        return Response({'categories': [{'value': k, 'label': v[0], 'lifeYears': v[1], 'calibration': v[2]} for k, v in CATEGORY_POLICY.items()],
                         'methods': METHODS, 'availability': AVAILABILITY, 'conditions': CONDITIONS,
                         'entities': [{'id': str(e.pk), 'name': e.name} for e in (ents or visible)],
                         'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name, 'entityId': str(p.entity_id),
                                       'sites': [{'id': str(x.pk), 'code': x.code, 'name': x.name} for x in p.sites.filter(is_active=True)]} for p in projects],
                         'users': [user_ref(u) for u in User.objects.filter(org=request.user.org, is_active=True, party_id__isnull=True).order_by('first_name', 'username')[:500]],
                         'vendors': [vendor_ref(v) for v in Vendor.objects.filter(entity_id__in=eids, status='active').order_by('legal_name')[:500]],
                         'canCreate': bool(ents)})

    @action(detail=False, methods=['get'])
    def policy(self, request):
        cat, cost = request.query_params.get('category', 'other'), request.query_params.get('cost') or '0'
        try: p = svc.policy_defaults(cat, svc.Decimal(cost))
        except Exception: raise DomainError('Invalid cost', field_errors={'cost': ['Invalid']})
        return Response({'lifeMonths': p['life_months'], 'residualValue': s(p['residual_value']), 'wdvRate': s(p['wdv_rate']),
                         'calibrationRequired': p['calibration_required'], 'policyBasis': p['policy_basis']})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = AssetIn(data=request.data); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        e = self.entity(d.pop('entityId', None), 'create_draft')
        d.pop('reason', None)
        return Response(self.out(svc.asset_create(request.user, self.authz, e, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = AssetIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        d.pop('entityId', None); d.pop('reason', None)
        return Response(self.out(svc.asset_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.asset_transition, pk)

    @action(detail=True, methods=['post'])
    def commission(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        on = serializers.DateField().to_internal_value(request.data['putToUseOn']) if request.data.get('putToUseOn') else None
        return Response(self.out(svc.asset_commission(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'], on,
                                                      str(request.data.get('note', ''))[:500]), True))

    @action(detail=True, methods=['post'])
    def details(self, request, pk=None):
        ser = AssetIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        if not d.get('expectedVersion'): raise DomainError('expectedVersion is required', field_errors={'expectedVersion': ['Required']})
        return Response(self.out(svc.asset_details(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d), True))

    @action(detail=True, methods=['post'])
    def archive(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        return Response(self.out(svc.asset_archive(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'], ser.validated_data['reason']), True))

    @action(detail=False, methods=['get'], url_path='import-template')
    def import_template(self, request):
        return csv_response('asset-import-template', svc.IMPORT_COLUMNS, [svc.IMPORT_SAMPLE])

    @action(detail=False, methods=['post'], url_path='import')
    def import_register(self, request):
        """⭐ Bulk import of an existing register (CSV). dryRun=true validates only; commit is all-or-nothing."""
        import csv, io
        e = self.entity(request.data.get('entityId'), 'create_draft')
        f = request.FILES.get('file')
        if not f: raise DomainError('Attach the CSV file', field_errors={'file': ['Required']})
        if f.size > 5 * 1024 * 1024: raise DomainError('File is larger than 5 MB', field_errors={'file': ['Too large']})
        try: text = f.read().decode('utf-8-sig')
        except UnicodeDecodeError: raise DomainError('Save the sheet as CSV UTF-8', field_errors={'file': ['Encoding']})
        reader = csv.DictReader(io.StringIO(text))
        cols = [c.strip().lower() for c in (reader.fieldnames or [])]
        missing = [c for c in ('tag', 'name', 'acquisition_date', 'cost') if c not in cols]
        if missing: raise DomainError(f'Missing column(s): {", ".join(missing)} — download the template', code='BAD_TEMPLATE')
        rows = [{(k or '').strip().lower(): v for k, v in r.items()} for r in reader if any((v or '').strip() for v in r.values())]
        commit = str(request.data.get('dryRun', 'true')).lower() in ('false', '0', 'no')
        out = svc.import_assets(request.user, self.authz, e, rows, commit=commit)
        return Response(out, status=201 if out['committed'] else 200)

    @action(detail=False, methods=['post'])
    def bulk(self, request):
        ids = [str(x) for x in (request.data.get('ids') or [])][:500]
        assets = list(self.scope_filter(self.qs()).filter(pk__in=ids))
        return Response(svc.bulk(request.user, self.authz, assets, str(request.data.get('action', '')), str(request.data.get('note', ''))[:4000]))

    @action(detail=False, methods=['get'])
    def due(self, request):
        qs = svc.due_list(qs=self.scope_filter(self.qs()))
        return Response({'items': [self.out(a) for a in qs.order_by('tag')[:500]]})

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[a.tag, a.name, a.category, a.make, a.model_no, a.serial_no, a.project.code if a.project_id else 'Head office', a.site.code if a.site_id else '',
                 a.location, svc.who(a.custodian) or '', a.acquisition_date, a.put_to_use_on or '', a.invoice_no, s(a.cost), a.method.upper(), a.life_months,
                 s(a.residual_value), s(a.accumulated), s(a.book_value), a.dep_posted_to or '', a.availability, a.status, a.calibration_valid_to or '',
                 a.insurance_valid_to or '', ' '.join(svc.flags(a))] for a in self.filtered('export').exclude(status='cancelled').order_by('tag')]
        return csv_response('fixed-asset-register', ['Tag', 'Asset', 'Category', 'Make', 'Model', 'Serial', 'Project', 'Site', 'Location', 'Custodian',
                                                     'Acquired', 'Put to use', 'Invoice', 'Cost', 'Method', 'Life (months)', 'Residual', 'Accumulated dep.',
                                                     'Book value', 'Dep. posted to', 'Availability', 'Status', 'Calibration valid to', 'Insurance valid to', 'Flags'], rows)


# ---- AS-02 / AS-03 custody --------------------------------------------------------------------------------------------
class IssueIn(serializers.Serializer):
    assetId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    recipientType = serializers.ChoiceField(choices=RECIPIENT_TYPES, source='recipient_type', required=False)
    recipientId = serializers.UUIDField(required=False, allow_null=True)
    recipientVendorId = serializers.UUIDField(required=False, allow_null=True)
    location = serializers.CharField(max_length=200, required=False, allow_blank=True)
    purpose = serializers.CharField(max_length=500, required=False, allow_blank=True)
    issueDate = serializers.DateField(source='issue_date', required=False)
    dueReturn = serializers.DateField(source='due_return', required=False, allow_null=True)
    conditionOut = serializers.ChoiceField(choices=CONDITIONS, source='condition_out', required=False)
    accessories = serializers.CharField(max_length=500, required=False, allow_blank=True)


class ReturnIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    returnedOn = serializers.DateField(source='returned_on', required=False)
    conditionIn = serializers.ChoiceField(choices=CONDITIONS, source='condition_in', required=False)
    damageNote = serializers.CharField(max_length=1000, source='damage_note', required=False, allow_blank=True)
    outcome = serializers.ChoiceField(choices=['available', 'maintenance'], required=False)


class IssueViewSet(Base):
    resource = 'asset_issue'
    model = AssetIssue
    related = ('entity', 'project', 'site', 'created_by', 'asset', 'recipient', 'recipient_vendor', 'handed_over_by', 'received_by')

    def search_q(self, term):
        return Q(document_no__icontains=term) | Q(asset__tag__icontains=term) | Q(asset__name__icontains=term) | Q(recipient_name__icontains=term)

    def out(self, i, detail=False):
        d = {**self.common(i), 'asset': asset_ref(i.asset), 'recipientType': i.recipient_type, 'recipient': user_ref(i.recipient),
             'recipientVendor': vendor_ref(i.recipient_vendor), 'recipientName': i.recipient_name, 'location': i.location, 'purpose': i.purpose,
             'issueDate': i.issue_date, 'dueReturn': i.due_return, 'conditionOut': i.condition_out, 'accessories': i.accessories,
             'handedOverAt': i.handed_over_at, 'handedOverBy': svc.who(i.handed_over_by), 'acknowledgedBy': i.acknowledged_by,
             'returnedOn': i.returned_on, 'conditionIn': i.condition_in, 'damageNote': i.damage_note, 'returnOutcome': i.return_outcome,
             'receivedBy': svc.who(i.received_by), 'receivedAt': i.received_at, 'exceptions': svc.issue_exceptions(i),
             'maintenanceJob': {'id': str(i.maintenance_job_id), 'documentNo': i.maintenance_job.document_no} if i.maintenance_job_id else None}
        if detail:
            d.update({'canHandover': i.status == 'approved' and self.can(i, 'handover'), 'canReturn': i.status == 'issued' and self.can(i, 'return'),
                      'approvals': engine.history(i), 'files': file_list(i)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('open'): qs = qs.filter(status__in=['in_review', 'approved', 'issued'])
        if q.get('returnable'): qs = qs.filter(status='issued')
        if q.get('closed'): qs = qs.filter(status='closed')
        items = [self.out(i) for i in qs[:1000]]
        if q.get('exception'): items = [i for i in items if i['exceptions']]
        return Response({'items': items, 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        assets = AssetViewSet(request=request, format_kwarg=None)
        avail = assets.scope_filter(Asset.objects.filter(org=request.user.org, status='active', availability='available').select_related('project', 'site'))
        ents = {a.entity_id for a in avail}
        return Response({'assets': [{**asset_ref(a), 'projectId': str(a.project_id) if a.project_id else None, 'siteId': str(a.site_id) if a.site_id else None,
                                     'calibrationValidTo': a.calibration_valid_to, 'calibrationRequired': a.calibration_required, 'location': a.location}
                                    for a in avail.order_by('tag')[:1000]
                                    if self.authz.can('asset_issue', 'create_draft', AssetIssue(org=a.org, entity_id=a.entity_id, project=a.project, site=a.site)).allowed],
                         'recipientTypes': RECIPIENT_TYPES, 'conditions': CONDITIONS,
                         'users': [user_ref(u) for u in User.objects.filter(org=request.user.org, is_active=True, party_id__isnull=True).order_by('first_name', 'username')[:500]],
                         'vendors': [vendor_ref(v) for v in Vendor.objects.filter(entity_id__in=ents, status='active').order_by('legal_name')[:500]],
                         'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name,
                                       'sites': [{'id': str(x.pk), 'code': x.code, 'name': x.name} for x in p.sites.filter(is_active=True)]}
                                      for p in Project.objects.filter(org=request.user.org, entity_id__in=ents).exclude(status='closed').order_by('code')
                                      if self.authz.check('asset_issue', 'view', entity_id=p.entity_id, project_id=p.pk).allowed]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = IssueIn(data=request.data); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        a = self.asset(d.pop('assetId', None))
        return Response(self.out(svc.issue_create(request.user, self.authz, a, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = IssueIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data)); d.pop('assetId', None)
        return Response(self.out(svc.issue_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.issue_transition, pk)

    @action(detail=True, methods=['post'])
    def handover(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        return Response(self.out(svc.issue_handover(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'],
                                                    str(request.data.get('acknowledgedBy', ''))[:160], request.data.get('conditionOut')), True))

    @action(detail=True, methods=['post'], url_path='return')
    def receive(self, request, pk=None):
        ser = ReturnIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        return Response(self.out(svc.issue_return(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[i.document_no, i.asset.tag, i.asset.name, i.recipient_type, i.recipient_name, i.project.code if i.project_id else '', i.location, i.issue_date,
                 i.due_return or '', i.condition_out, i.acknowledged_by, i.returned_on or '', i.condition_in, i.damage_note, i.status, ' '.join(svc.issue_exceptions(i))]
                for i in self.filtered('export').exclude(status='cancelled')]
        return csv_response('asset-custody-register', ['Issue no', 'Tag', 'Asset', 'Recipient type', 'Recipient', 'Project', 'Location', 'Issued', 'Due return',
                                                       'Condition out', 'Signed by', 'Returned', 'Condition in', 'Damage', 'Status', 'Exceptions'], rows)


# ---- AS-04 disposal ---------------------------------------------------------------------------------------------------
class DisposalIn(serializers.Serializer):
    assetId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    disposalType = serializers.ChoiceField(choices=DISPOSAL_TYPES, source='disposal_type', required=False)
    value = serializers.DecimalField(**M, required=False)
    buyerName = serializers.CharField(max_length=160, source='buyer_name', required=False, allow_blank=True)
    buyerGstin = serializers.CharField(max_length=15, source='buyer_gstin', required=False, allow_blank=True)
    gstRate = serializers.DecimalField(max_digits=5, decimal_places=2, source='gst_rate', required=False)
    reference = serializers.CharField(max_length=120, required=False, allow_blank=True)
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    effectiveDate = serializers.DateField(source='effective_date', required=False)


class DisposalViewSet(Base):
    resource = 'asset_disposal'
    model = AssetDisposal
    related = ('entity', 'project', 'site', 'created_by', 'asset')

    def search_q(self, term): return Q(document_no__icontains=term) | Q(asset__tag__icontains=term) | Q(asset__name__icontains=term) | Q(buyer_name__icontains=term)

    def out(self, x, detail=False):
        d = {**self.common(x), 'asset': asset_ref(x.asset), 'disposalType': x.disposal_type, 'value': s(x.value), 'buyerName': x.buyer_name,
             'buyerGstin': x.buyer_gstin, 'gstRate': s(x.gst_rate), 'gstAmount': s(svc.r2(x.value * x.gst_rate / 100)), 'reference': x.reference,
             'reason': x.reason, 'effectiveDate': x.effective_date, 'costAt': s(x.cost_at), 'accumulatedAt': s(x.accumulated_at),
             'bookValueAt': s(x.book_value_at), 'gainLoss': s(x.gain_loss), 'approvedAt': x.approved_at}
        if detail:
            c = svc.open_custody(x.asset)
            d.update({'openCustody': {'id': str(c.pk), 'documentNo': c.document_no, 'status': c.status} if c else None,
                      'assetCost': s(x.asset.cost), 'assetMake': x.asset.make, 'assetSerial': x.asset.serial_no, 'acquisitionDate': x.asset.acquisition_date,
                      'approvals': engine.history(x), 'files': file_list(x)})
        return d

    def list(self, request):
        return Response({'items': [self.out(x) for x in self.filtered()[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        assets = AssetViewSet(request=request, format_kwarg=None)
        qs = assets.scope_filter(Asset.objects.filter(org=request.user.org, status__in=['active', 'approved']).select_related('project', 'site'))
        taken = set(AssetDisposal.objects.filter(org=request.user.org).exclude(status__in=['cancelled', 'rejected']).values_list('asset_id', flat=True))
        return Response({'types': DISPOSAL_TYPES,
                         'assets': [{**asset_ref(a), 'cost': s(a.cost), 'accumulated': s(a.accumulated), 'bookValue': s(a.book_value), 'depPostedTo': a.dep_posted_to}
                                    for a in qs.order_by('tag')[:1000] if a.pk not in taken and
                                    self.authz.can('asset_disposal', 'create_draft', AssetDisposal(org=a.org, entity_id=a.entity_id, project=a.project, site=a.site)).allowed]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = DisposalIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        a = self.asset(d.pop('assetId', None))
        return Response(self.out(svc.disposal_create(request.user, self.authz, a, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = DisposalIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('assetId', None)
        return Response(self.out(svc.disposal_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.disposal_transition, pk)

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[x.document_no, x.asset.tag, x.asset.name, x.disposal_type, x.effective_date, s(x.cost_at), s(x.accumulated_at), s(x.book_value_at), s(x.value),
                 s(x.gain_loss), x.buyer_name, x.buyer_gstin, x.reference, x.status] for x in self.filtered('export').exclude(status='cancelled')]
        return csv_response('asset-disposals', ['Disposal no', 'Tag', 'Asset', 'Type', 'Effective', 'Cost', 'Accumulated', 'Book value', 'Proceeds',
                                                'Gain / (loss)', 'Buyer', 'GSTIN', 'Reference', 'Status'], rows)


# ---- AS-05 depreciation -----------------------------------------------------------------------------------------------
class RunIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    periodStart = serializers.DateField(source='period_start', required=False)
    periodEnd = serializers.DateField(source='period_end', required=False)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


class DepreciationViewSet(Base):
    resource = 'asset_depreciation'
    model = DepreciationRun
    related = ('entity', 'project', 'site', 'created_by', 'reversed_by')

    def out(self, r, detail=False):
        d = {**self.common(r), 'periodStart': r.period_start, 'periodEnd': r.period_end, 'total': s(r.total), 'note': r.note, 'approvedAt': r.approved_at,
             'reversedAt': r.reversed_at, 'reversedBy': svc.who(r.reversed_by), 'reversalReason': r.reversal_reason, 'assetCount': r.lines.count()}
        if detail:
            lines = list(r.lines.select_related('asset', 'asset__project'))
            cats = {}
            for l in lines:
                c = cats.setdefault(l.asset.category, {'category': l.asset.category, 'count': 0, 'charge': svc.Z})
                c['count'] += 1; c['charge'] += l.charge
            d.update({'lines': [{'assetId': str(l.asset_id), 'tag': l.asset.tag, 'name': l.asset.name, 'category': l.asset.category,
                                 'project': l.asset.project.code if l.asset.project_id else 'HO', 'from': l.period_start, 'to': l.period_end, 'days': l.days,
                                 'method': l.method, 'basis': l.basis, 'opening': s(l.opening_book), 'charge': s(l.charge), 'closing': s(l.closing_book),
                                 'posted': l.posted, 'reversed': l.reversed} for l in lines],
                      'byCategory': [{**c, 'charge': s(c['charge'])} for c in cats.values()],
                      'canReverse': r.status == 'posted' and self.can(r, 'reverse'), 'approvals': engine.history(r)})
        return d

    def list(self, request):
        return Response({'items': [self.out(r) for r in self.filtered()[:500]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = self.creatable_entities()
        today = business_date()
        start = today.replace(day=1)
        prev_end = start - svc.timedelta(days=1)
        return Response({'entities': [{'id': str(e.pk), 'name': e.name} for e in ents], 'canCreate': bool(ents),
                         'suggested': {'periodStart': prev_end.replace(day=1), 'periodEnd': prev_end}})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = RunIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        return Response(self.out(svc.run_create(request.user, self.authz, e, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = RunIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data); d.pop('entityId', None)
        return Response(self.out(svc.run_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.run_transition, pk)

    @action(detail=True, methods=['post'])
    def reverse(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        return Response(self.out(svc.run_reverse(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'], ser.validated_data['reason']), True))

    @action(detail=True, methods=['get'])
    def export(self, request, pk=None):
        r = self._get(pk)
        rows = [[l.asset.tag, l.asset.name, l.asset.category, l.period_start, l.period_end, l.days, l.method.upper(), l.basis, s(l.opening_book), s(l.charge),
                 s(l.closing_book), 'Posted' if l.posted else ('Reversed' if l.reversed else 'Preview')] for l in r.lines.select_related('asset')]
        return csv_response(f'depreciation-{r.document_no}', ['Tag', 'Asset', 'Category', 'From', 'To', 'Days', 'Method', 'Basis', 'Opening WDV', 'Charge',
                                                             'Closing WDV', 'State'], rows)


# ---- AS-06 maintenance ------------------------------------------------------------------------------------------------
class JobIn(serializers.Serializer):
    assetId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=JOB_KINDS, required=False)
    task = serializers.CharField(max_length=500, required=False, allow_blank=True)
    priority = serializers.ChoiceField(choices=PRIORITIES, required=False)
    blocksIssue = serializers.BooleanField(source='blocks_issue', required=False)
    stage = serializers.ChoiceField(choices=JOB_STAGES, required=False)
    dueDate = serializers.DateField(source='due_date', required=False, allow_null=True)
    scheduledOn = serializers.DateField(source='scheduled_on', required=False, allow_null=True)
    vendorId = serializers.UUIDField(required=False, allow_null=True)
    startedOn = serializers.DateField(source='started_on', required=False, allow_null=True)
    completedOn = serializers.DateField(source='completed_on', required=False, allow_null=True)
    findings = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    partsCost = serializers.DecimalField(max_digits=12, decimal_places=2, source='parts_cost', required=False)
    labourCost = serializers.DecimalField(max_digits=12, decimal_places=2, source='labour_cost', required=False)
    vendorInvoice = serializers.CharField(max_length=60, source='vendor_invoice', required=False, allow_blank=True)
    calibrationCertNo = serializers.CharField(max_length=60, source='calibration_cert_no', required=False, allow_blank=True)
    calibrationValidTo = serializers.DateField(source='calibration_valid_to', required=False, allow_null=True)


class MaintenanceViewSet(Base):
    resource = 'asset_maintenance'
    model = MaintenanceJob
    related = ('entity', 'project', 'site', 'created_by', 'asset', 'vendor')
    maker_only = False

    def search_q(self, term): return Q(document_no__icontains=term) | Q(asset__tag__icontains=term) | Q(asset__name__icontains=term) | Q(task__icontains=term)

    def out(self, j, detail=False):
        today = business_date()
        d = {**self.common(j), 'asset': asset_ref(j.asset), 'kind': j.kind, 'task': j.task, 'priority': j.priority, 'blocksIssue': j.blocks_issue,
             'stage': j.stage, 'dueDate': j.due_date, 'scheduledOn': j.scheduled_on, 'vendor': vendor_ref(j.vendor), 'startedOn': j.started_on,
             'completedOn': j.completed_on, 'findings': j.findings, 'partsCost': s(j.parts_cost), 'labourCost': s(j.labour_cost), 'totalCost': s(j.total_cost),
             'vendorInvoice': j.vendor_invoice, 'calibrationCertNo': j.calibration_cert_no, 'calibrationValidTo': j.calibration_valid_to,
             'approvedAt': j.approved_at, 'overdue': bool(j.due_date and j.due_date < today and j.status in svc.OPEN_JOB)}
        if detail: d.update({'approvals': engine.history(j), 'files': file_list(j)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('open'): qs = qs.filter(status__in=svc.OPEN_JOB)
        if q.get('kind'): qs = qs.filter(kind=q['kind'])
        return Response({'items': [self.out(j) for j in qs[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        assets = AssetViewSet(request=request, format_kwarg=None)
        qs = assets.scope_filter(Asset.objects.filter(org=request.user.org, status__in=['active', 'approved']).select_related('project', 'site'))
        ents = {a.entity_id for a in qs}
        return Response({'kinds': JOB_KINDS, 'stages': JOB_STAGES, 'priorities': PRIORITIES,
                         'assets': [{**asset_ref(a), 'calibrationRequired': a.calibration_required, 'critical': a.critical} for a in qs.order_by('tag')[:1000]
                                    if self.authz.can('asset_maintenance', 'create_draft', MaintenanceJob(org=a.org, entity_id=a.entity_id, project=a.project, site=a.site)).allowed],
                         'vendors': [vendor_ref(v) for v in Vendor.objects.filter(entity_id__in=ents, status='active').order_by('legal_name')[:500]]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = JobIn(data=request.data); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        a = self.asset(d.pop('assetId', None))
        return Response(self.out(svc.job_create(request.user, self.authz, a, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = JobIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data)); d.pop('assetId', None)
        return Response(self.out(svc.job_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.job_transition, pk)

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[j.document_no, j.asset.tag, j.asset.name, j.kind, j.priority, j.task, j.due_date or '', j.vendor.legal_name if j.vendor_id else '', j.completed_on or '',
                 s(j.parts_cost), s(j.labour_cost), s(j.total_cost), j.calibration_cert_no, j.calibration_valid_to or '', j.stage, j.status]
                for j in self.filtered('export').exclude(status='cancelled')]
        return csv_response('asset-maintenance', ['Job no', 'Tag', 'Asset', 'Kind', 'Priority', 'Task', 'Due', 'Vendor', 'Completed', 'Parts', 'Labour', 'Total',
                                                  'Calibration cert', 'Calibration valid to', 'Stage', 'Status'], rows)


# ---- ⭐ Physical verification -----------------------------------------------------------------------------------------
class VerificationIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    asOf = serializers.DateField(source='as_of', required=False)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
    team = serializers.CharField(max_length=300, required=False, allow_blank=True)


class LineIn(serializers.Serializer):
    id = serializers.IntegerField()
    result = serializers.ChoiceField(choices=['found', 'missing', 'pending'])
    condition = serializers.ChoiceField(choices=CONDITIONS, required=False, allow_blank=True)
    foundLocation = serializers.CharField(max_length=300, source='found_location', required=False, allow_blank=True)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


class VerificationViewSet(Base):
    resource = 'asset_verification'
    model = AssetVerification
    maker_only = False

    def line(self, l):
        return {'id': l.pk, 'assetId': str(l.asset_id), 'tag': l.asset.tag, 'name': l.asset.name, 'category': l.asset.category,
                'expectedLocation': l.expected_location, 'expectedHolder': l.expected_holder, 'listed': l.listed, 'result': l.result,
                'outcome': svc.line_outcome(l), 'condition': l.condition, 'foundLocation': l.found_location, 'note': l.note, 'method': l.method,
                'checkedAt': l.checked_at, 'checkedBy': svc.who(l.checked_by), 'bookValue': s(l.asset.book_value)}

    def out(self, v, detail=False):
        d = {**self.common(v), 'asOf': v.as_of, 'note': v.note, 'team': v.team, 'approvedAt': v.approved_at, 'summary': svc.verification_summary(v),
             'canCount': v.status in svc.EDITABLE and self.can(v, 'edit_draft')}
        if detail:
            d.update({'lines': [self.line(l) for l in v.lines.select_related('asset', 'checked_by')], 'approvals': engine.history(v), 'files': file_list(v)})
        return d

    def list(self, request):
        return Response({'items': [self.out(v) for v in self.filtered()[:500]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = self.creatable_entities()
        eids = [e.pk for e in ents]
        return Response({'entities': [{'id': str(e.pk), 'name': e.name} for e in ents], 'canCreate': bool(ents),
                         'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name, 'entityId': str(p.entity_id),
                                       'sites': [{'id': str(x.pk), 'code': x.code, 'name': x.name} for x in p.sites.filter(is_active=True)]}
                                      for p in Project.objects.filter(org=request.user.org, entity_id__in=eids).exclude(status='closed').order_by('code')
                                      if self.authz.check(self.resource, 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = VerificationIn(data=request.data); ser.is_valid(raise_exception=True); d = self.place(dict(ser.validated_data))
        e = self.entity(d.pop('entityId', None), 'create_draft')
        return Response(self.out(svc.verification_create(request.user, self.authz, e, d), True), status=201)

    @action(detail=True, methods=['post'])
    def lines(self, request, pk=None):
        items = LineIn(data=request.data.get('lines') or [], many=True); items.is_valid(raise_exception=True)
        ver = serializers.IntegerField(min_value=1).to_internal_value(request.data.get('expectedVersion'))
        return Response(self.out(svc.verification_lines(request.user, self.authz, self._get(pk), ver, [dict(x) for x in items.validated_data]), True))

    @action(detail=True, methods=['post'])
    def scan(self, request, pk=None):
        d = {'code': str(request.data.get('code', ''))[:200], 'condition': request.data.get('condition') or 'good',
             'found_location': str(request.data.get('foundLocation', ''))[:300], 'note': str(request.data.get('note', ''))[:500]}
        v, l, added = svc.verification_scan(request.user, self.authz, self._get(pk), d)
        return Response({'line': self.line(l), 'added': added, 'version': AssetVerification.objects.get(pk=v.pk).version,
                         'summary': svc.verification_summary(v)})

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None): return self.act(request, svc.verification_transition, pk)

    @action(detail=True, methods=['get'])
    def export(self, request, pk=None):
        v = self._get(pk)
        rows = [[l.asset.tag, l.asset.name, l.expected_location, l.expected_holder, 'Yes' if l.listed else 'No (found here)', svc.line_outcome(l), l.condition,
                 l.found_location, l.note, l.method, svc.who(l.checked_by) or '', s(l.asset.book_value)] for l in v.lines.select_related('asset', 'checked_by')]
        return csv_response(f'physical-verification-{v.document_no}', ['Tag', 'Asset', 'Expected location', 'Expected holder', 'On list', 'Outcome', 'Condition',
                                                                       'Found at', 'Remarks', 'Method', 'Checked by', 'Book value'], rows)
