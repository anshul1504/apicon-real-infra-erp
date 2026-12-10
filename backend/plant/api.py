"""MC-01–10 scoped plant API. Out-of-scope records are concealed (404); every write carries expectedVersion."""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from assets.api import Base as AssetBase, Versioned, ref, vendor_ref, user_ref
from assets.models import Asset
from core.api.idempotency import idempotent
from core.models import LegalEntity, Project
from core.services import DomainError, business_date
from iam.models import User
from sales.api import csv_response, files as file_list
from vendors.models import Vendor
from workflow import engine
from . import services as svc
from .models import (Machine, MachineSpec, MachineBooking, MeterReset, MachineLog, MachineDowntime, FuelIssue, RepairJob, ServiceRecord, MachineWorkOrder,
                     CATEGORY_INFO, OWNERSHIP, RATE_BASIS, METER_UNITS, FUEL_TYPES, SEVERITY, CAUSES, RESET_KINDS, READINESS, JOB_TYPES, AVAILABILITY)

s = svc.s
M = dict(max_digits=12, decimal_places=2)
R = dict(max_digits=12, decimal_places=1)


def machine_ref(m):
    return {'id': str(m.pk), 'code': m.code, 'name': m.name, 'category': m.category, 'availability': m.availability, 'ownership': m.ownership,
            'meterUnit': m.meter_unit, 'status': m.status} if m else None


def doc_ref(o): return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status} if o else None


class Base(AssetBase):
    related = ('entity', 'project', 'site', 'created_by', 'machine')

    def filtered(self, act='view'):
        qs = super().filtered(act)
        q = self.request.query_params
        if q.get('machine') and hasattr(self.model, 'machine'): qs = qs.filter(machine_id=q['machine'])
        if q.get('open'): qs = qs.exclude(status__in=['closed', 'cancelled', 'rejected', 'posted', 'active', 'superseded'])
        return qs

    def search_q(self, term): return Q(document_no__icontains=term) | Q(machine__code__icontains=term) | Q(machine__name__icontains=term)

    def machine(self, pk):
        m = Machine.objects.filter(pk=pk, org=self.request.user.org).select_related('entity', 'project', 'site', 'active_spec', 'vendor').first() if pk else None
        if not m or not self.authz.can('machine', 'view', m).allowed: raise DomainError('Unknown machine', field_errors={'machineId': ['Invalid']})
        return m

    def resolve(self, d):
        from procurement.models import StockLot
        from projects.models import WbsNode
        org = self.request.user.org
        if 'machineId' in d: d['machine'] = self.machine(d.pop('machineId'))
        for key, field, model, extra in (('lotId', 'lot', StockLot, {}), ('wbsId', 'wbs', WbsNode, {'project__org': org}),
                                         ('bookingId', 'booking', MachineBooking, {}), ('downtimeId', 'downtime', MachineDowntime, {})):
            if key in d:
                pk = d.pop(key)
                kw = extra or {'org': org}
                d[field] = model.objects.filter(pk=pk, **kw).first() if pk else None
                if pk and not d[field]: raise DomainError('Unknown reference', field_errors={key: ['Invalid']})
        for key, field in (('operatorId', 'operator'), ('receiverId', 'receiver')):
            if key in d: d[field] = svc.org_user(org.pk, d.pop(key), key)
        if 'assetId' in d:
            pk = d.pop('assetId')
            d['asset'] = Asset.objects.filter(pk=pk, org=org).first() if pk else None
            if pk and not d['asset']: raise DomainError('Unknown asset', field_errors={'assetId': ['Invalid']})
        return self.place(d)

    def row(self, o):
        return {**self.common(o), 'machine': machine_ref(o.machine)}

    def projects(self, resource=None):
        resource = resource or self.resource
        eids = [e.pk for e in LegalEntity.objects.filter(org=self.request.user.org) if self.authz.check(resource, 'view', entity_id=e.pk).allowed]
        return [{'id': str(p.pk), 'code': p.code, 'name': p.name, 'entityId': str(p.entity_id),
                 'sites': [{'id': str(x.pk), 'code': x.code, 'name': x.name} for x in p.sites.filter(is_active=True)]}
                for p in Project.objects.filter(org=self.request.user.org, entity_id__in=eids).exclude(status='closed').order_by('code')
                if self.authz.check(resource, 'view', entity_id=p.entity_id, project_id=p.pk).allowed]

    def machines_for(self, act='create_draft', statuses=('active',)):
        res = self.resource
        out = []
        for m in Machine.objects.filter(org=self.request.user.org, status__in=statuses).select_related('project', 'active_spec').order_by('code'):
            probe = self.model(org=m.org, entity=m.entity, project=m.project, site=m.site)
            if self.authz.can(res, act, probe).allowed and self.authz.can('machine', 'view', m).allowed:
                out.append({**machine_ref(m), 'projectId': str(m.project_id), 'projectCode': m.project.code, 'currentMeter': svc.mtr(m.current_meter),
                            'fuelNorm': s(m.active_spec.fuel_norm) if m.active_spec_id and m.active_spec.fuel_norm else None,
                            'tankLitres': s(m.active_spec.tank_litres) if m.active_spec_id and m.active_spec.tank_litres else None,
                            'rate': s(svc.default_rate(m)[0]) if svc.default_rate(m)[0] else None, 'rateBasis': m.rate_basis,
                            'rentalFrom': m.rental_from, 'rentalTo': m.rental_to})
        return out

    def users(self): return [user_ref(u) for u in User.objects.filter(org=self.request.user.org, is_active=True, party_id__isnull=True).order_by('first_name', 'username')[:500]]

    def vendors(self):
        eids = [e.pk for e in LegalEntity.objects.filter(org=self.request.user.org)]
        return [vendor_ref(v) for v in Vendor.objects.filter(entity_id__in=eids, status='active').order_by('legal_name')[:500]]


class ActIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.CharField(max_length=20)
    note = serializers.CharField(max_length=4000, required=False, allow_blank=True, default='')
    meter = serializers.DecimalField(**R, required=False, allow_null=True)
    machineId = serializers.UUIDField(required=False)
    startAt = serializers.DateTimeField(source='start_at', required=False)
    endAt = serializers.DateTimeField(source='end_at', required=False)
    lotId = serializers.UUIDField(required=False)
    qty = serializers.DecimalField(max_digits=12, decimal_places=3, required=False)
    actualQty = serializers.DecimalField(max_digits=10, decimal_places=2, source='actual_qty', required=False)
    otherCharges = serializers.DecimalField(**M, source='other_charges', required=False)
    chargesNote = serializers.CharField(max_length=500, source='charges_note', required=False, allow_blank=True)
    workDone = serializers.CharField(max_length=2000, source='work_done', required=False, allow_blank=True)
    labourCost = serializers.DecimalField(**M, source='labour_cost', required=False)
    outsidePartsCost = serializers.DecimalField(**M, source='outside_parts_cost', required=False)
    vendorInvoice = serializers.CharField(max_length=60, source='vendor_invoice', required=False, allow_blank=True)
    readiness = serializers.ChoiceField(choices=READINESS, required=False)
    readinessNote = serializers.CharField(max_length=500, source='readiness_note', required=False, allow_blank=True)
    actionTaken = serializers.CharField(max_length=1000, source='action_taken', required=False, allow_blank=True)
    fault = serializers.CharField(max_length=500, required=False)
    severity = serializers.ChoiceField(choices=SEVERITY, required=False)
    cause = serializers.ChoiceField(choices=CAUSES, required=False)


class Acting:
    """POST /<id>/transitions {expectedVersion, action, note, …extra}."""
    action_fn = None

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = ActIn(data=request.data); ser.is_valid(raise_exception=True)
        d = self.resolve(dict(ser.validated_data))
        obj = self._get(pk)
        fn = type(self).action_fn
        version, act, note = d.pop('expectedVersion'), d.pop('action'), d.pop('note')
        if getattr(fn, 'plain', False): out = fn(request.user, self.authz, obj, version, act, note)
        else: out = fn(request.user, self.authz, obj, version, act, note, d)
        return Response(self.out(self._get(out.pk), True))


def plain(fn):
    def wrap(*a): return fn(*a)
    wrap.plain = True
    return staticmethod(wrap)


def extra(fn): return staticmethod(fn)


# ---- MC-01 / MC-03 machines -----------------------------------------------------------------------------------------------
class MachineIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    custodianId = serializers.UUIDField(required=False, allow_null=True)
    vendorId = serializers.UUIDField(required=False, allow_null=True)
    assetId = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=30, required=False)
    name = serializers.CharField(max_length=160, required=False)
    category = serializers.ChoiceField(choices=list(CATEGORY_INFO), required=False)
    ownership = serializers.ChoiceField(choices=OWNERSHIP, required=False)
    agreementRef = serializers.CharField(max_length=80, source='agreement_ref', required=False, allow_blank=True)
    rentalFrom = serializers.DateField(source='rental_from', required=False, allow_null=True)
    rentalTo = serializers.DateField(source='rental_to', required=False, allow_null=True)
    rentalRate = serializers.DecimalField(**M, source='rental_rate', required=False, allow_null=True)
    rateBasis = serializers.ChoiceField(choices=RATE_BASIS, source='rate_basis', required=False)
    costRate = serializers.DecimalField(**M, source='cost_rate', required=False, allow_null=True)
    make = serializers.CharField(max_length=80, required=False, allow_blank=True)
    modelNo = serializers.CharField(max_length=80, source='model_no', required=False, allow_blank=True)
    serialNo = serializers.CharField(max_length=80, source='serial_no', required=False, allow_blank=True)
    registrationNo = serializers.CharField(max_length=20, source='registration_no', required=False, allow_blank=True)
    year = serializers.IntegerField(required=False, allow_null=True)
    meterUnit = serializers.ChoiceField(choices=METER_UNITS, source='meter_unit', required=False)
    currentMeter = serializers.DecimalField(**R, source='current_meter', required=False)
    loadTestRequired = serializers.BooleanField(source='load_test_required', required=False)
    loadTestCert = serializers.CharField(max_length=60, source='load_test_cert', required=False, allow_blank=True)
    loadTestValidTo = serializers.DateField(source='load_test_valid_to', required=False, allow_null=True)
    fitnessRequired = serializers.BooleanField(source='fitness_required', required=False)
    fitnessValidTo = serializers.DateField(source='fitness_valid_to', required=False, allow_null=True)
    insurancePolicy = serializers.CharField(max_length=60, source='insurance_policy', required=False, allow_blank=True)
    insuranceValidTo = serializers.DateField(source='insurance_valid_to', required=False, allow_null=True)
    serviceIntervalHours = serializers.IntegerField(source='service_interval_hours', min_value=1, required=False, allow_null=True)
    serviceIntervalDays = serializers.IntegerField(source='service_interval_days', min_value=1, required=False, allow_null=True)
    lastServiceMeter = serializers.DecimalField(**R, source='last_service_meter', required=False, allow_null=True)
    lastServiceOn = serializers.DateField(source='last_service_on', required=False, allow_null=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class RenewIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    agreementRef = serializers.CharField(max_length=80, source='agreement_ref')
    rentalFrom = serializers.DateField(source='rental_from', required=False, allow_null=True)
    rentalTo = serializers.DateField(source='rental_to')
    rentalRate = serializers.DecimalField(**M, source='rental_rate', required=False, allow_null=True)
    rateBasis = serializers.ChoiceField(choices=RATE_BASIS, source='rate_basis', required=False)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


class MachineViewSet(Acting, Base):
    resource = 'machine'
    model = Machine
    related = ('entity', 'project', 'site', 'created_by', 'custodian', 'vendor', 'asset', 'active_spec')
    action_fn = plain(svc.machine_transition)

    def search_q(self, term):
        return Q(code__icontains=term) | Q(name__icontains=term) | Q(registration_no__icontains=term) | Q(serial_no__icontains=term) | Q(document_no__icontains=term)

    def out(self, m, detail=False):
        sp = m.active_spec
        cur = m.bookings.filter(status='dispatched').first() if m.availability == 'dispatched' else None
        d = {**self.common(m), 'code': m.code, 'name': m.name, 'category': m.category, 'categoryLabel': CATEGORY_INFO.get(m.category, ('',))[0],
             'ownership': m.ownership, 'asset': {'id': str(m.asset_id), 'tag': m.asset.tag, 'name': m.asset.name, 'bookValue': s(m.asset.book_value)} if m.asset_id else None,
             'vendor': vendor_ref(m.vendor), 'agreementRef': m.agreement_ref, 'rentalFrom': m.rental_from, 'rentalTo': m.rental_to, 'rentalRate': s(m.rental_rate),
             'rateBasis': m.rate_basis, 'costRate': s(m.cost_rate), 'make': m.make, 'modelNo': m.model_no, 'serialNo': m.serial_no, 'registrationNo': m.registration_no,
             'year': m.year, 'custodian': user_ref(m.custodian), 'meterUnit': m.meter_unit, 'currentMeter': svc.mtr(m.current_meter), 'meterOn': m.meter_on,
             'availability': m.availability, 'loadTestRequired': m.load_test_required, 'loadTestCert': m.load_test_cert, 'loadTestValidTo': m.load_test_valid_to,
             'fitnessRequired': m.fitness_required, 'fitnessValidTo': m.fitness_valid_to, 'insurancePolicy': m.insurance_policy, 'insuranceValidTo': m.insurance_valid_to,
             'serviceIntervalHours': m.service_interval_hours, 'serviceIntervalDays': m.service_interval_days, 'lastServiceMeter': svc.mtr(m.last_service_meter) if m.last_service_meter is not None else None,
             'lastServiceOn': m.last_service_on, 'service': svc.service_state(m), 'flags': svc.flags(m), 'notes': m.notes, 'retiredAt': m.retired_at, 'retireReason': m.retire_reason,
             'spec': {'id': str(sp.pk), 'revision': sp.revision, 'capacity': s(sp.capacity) if sp.capacity else None, 'capacityUnit': sp.capacity_unit, 'fuelType': sp.fuel_type,
                      'fuelNorm': s(sp.fuel_norm) if sp.fuel_norm else None, 'tankLitres': s(sp.tank_litres) if sp.tank_litres else None} if sp else None,
             'deployment': {'id': str(cur.pk), 'documentNo': cur.document_no, 'activity': cur.activity, 'project': cur.project.code, 'endAt': cur.end_at} if cur else None}
        if detail:
            can = lambda r, a: self.authz.can(r, a, MachineBooking(org=m.org, entity=m.entity, project=m.project, site=m.site)).allowed
            d.update({'canMaintain': m.status == 'active' and self.can(m, 'maintain'), 'canRenew': m.status == 'active' and m.ownership == 'rented' and self.can(m, 'renew'),
                      'canRetire': m.status == 'active' and self.can(m, 'retire'),
                      'canBook': m.status == 'active' and can('machine_booking', 'create_draft'), 'canLog': m.status == 'active' and can('machine_log', 'create_draft'),
                      'canReport': m.status == 'active' and can('machine_downtime', 'create_draft'), 'canSpec': m.status not in ('cancelled', 'rejected', 'retired') and can('machine_spec', 'create_draft'),
                      'canRepair': m.status == 'active' and can('machine_repair', 'create_draft'), 'canService': m.status == 'active' and can('machine_service', 'create_draft'),
                      'canFuel': m.status == 'active' and can('machine_fuel', 'create_draft'), 'canWorkOrder': m.status == 'active' and can('machine_work_order', 'create_draft'),
                      'canReset': m.status == 'active' and can('machine_meter', 'create_draft'),
                      'rentals': [{'id': r.pk, 'kind': r.kind, 'agreementRef': r.agreement_ref, 'from': r.valid_from, 'to': r.valid_to, 'rate': s(r.rate), 'basis': r.rate_basis,
                                   'note': r.note, 'by': svc.who(r.created_by), 'at': r.created_at} for r in m.rentals.all()],
                      'specs': [{'id': str(x.pk), 'documentNo': x.document_no, 'revision': x.revision, 'status': x.status, 'effectiveFrom': x.effective_from,
                                 'capacity': s(x.capacity) if x.capacity else None, 'capacityUnit': x.capacity_unit, 'fuelNorm': s(x.fuel_norm) if x.fuel_norm else None,
                                 'meterUnit': x.meter_unit} for x in m.specs.exclude(status='cancelled')],
                      'bookings': [{'id': str(b.pk), 'documentNo': b.document_no, 'status': b.status, 'activity': b.activity, 'project': b.project.code, 'startAt': b.start_at,
                                    'endAt': b.end_at, 'operator': b.operator_name} for b in m.bookings.exclude(status='cancelled').select_related('project').order_by('-start_at')[:40]],
                      'logs': [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'date': x.log_date, 'start': svc.mtr(x.start_meter), 'end': svc.mtr(x.end_meter), 'hours': svc.mtr(x.hours),
                                'fuel': s(x.fuel_litres), 'efficiency': str(x.efficiency) if x.efficiency is not None else None, 'flags': x.flags}
                               for x in m.logs.exclude(status='cancelled').order_by('-log_date', '-created_at')[:40]],
                      'downtimes': [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'startAt': x.start_at, 'endAt': x.end_at, 'fault': x.fault,
                                     'severity': x.severity, 'hours': s(svc.hours_between(x.start_at, x.end_at)) if x.end_at else None} for x in m.downtimes.exclude(status='cancelled')[:30]],
                      'repairs': [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'fault': x.fault, 'readiness': x.readiness, 'total': svc.repair_totals(x)['total']}
                                  for x in m.repairs.exclude(status='cancelled')[:30]],
                      'services': [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'type': x.service_type, 'doneOn': x.done_on, 'meter': svc.mtr(x.meter_at_service) if x.meter_at_service is not None else None}
                                   for x in m.services.exclude(status='cancelled')[:30]],
                      'resets': [{'id': str(x.pk), 'documentNo': x.document_no, 'status': x.status, 'kind': x.kind, 'date': x.reading_date, 'old': svc.mtr(x.old_reading), 'new': svc.mtr(x.new_reading),
                                  'dueBefore': svc.mtr(x.due_before) if x.due_before is not None else None, 'dueAfter': svc.mtr(x.due_after) if x.due_after is not None else None} for x in m.resets.exclude(status='cancelled')[:20]],
                      'fuelIssued': s(m.fuel_issues.filter(status='posted').aggregate(q=Sum('qty'))['q'] or 0),
                      'approvals': engine.history(m), 'files': file_list(m)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        for k, f in (('availability', 'availability'), ('category', 'category'), ('ownership', 'ownership')):
            if q.get(k): qs = qs.filter(**{f: q[k]})
        if q.get('heavyLift'): qs = qs.filter(load_test_required=True)
        if not q.get('status') and not q.get('all'): qs = qs.exclude(status__in=['cancelled', 'retired'])
        items = [self.out(m) for m in qs.order_by('code')[:2000]]
        if q.get('flag'): items = [i for i in items if any(f.startswith(q['flag']) for f in i['flags'])]
        return Response({'items': items, 'nextCursor': None, 'summary': svc.machine_summary(qs)})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = self.creatable_entities()
        visible = [e for e in LegalEntity.objects.filter(org=request.user.org) if self.authz.check(self.resource, 'view', entity_id=e.pk).allowed]
        linked = Machine.objects.filter(asset__isnull=False).exclude(status__in=['cancelled', 'rejected', 'retired']).values_list('asset_id', flat=True)
        assets = Asset.objects.filter(org=request.user.org, entity__in=visible, status__in=['approved', 'active']).exclude(pk__in=linked).order_by('tag')[:500]
        return Response({'categories': [{'value': k, 'label': v[0], 'heavyLift': v[1], 'roadVehicle': v[2], 'meterUnit': v[3]} for k, v in CATEGORY_INFO.items()],
                         'ownership': OWNERSHIP, 'rateBasis': RATE_BASIS, 'meterUnits': METER_UNITS, 'availability': AVAILABILITY,
                         'entities': [{'id': str(e.pk), 'name': e.name} for e in (ents or visible)], 'projects': self.projects(),
                         'assets': [{'id': str(a.pk), 'tag': a.tag, 'name': a.name, 'entityId': str(a.entity_id), 'make': a.make, 'modelNo': a.model_no, 'serialNo': a.serial_no}
                                    for a in assets], 'users': self.users(), 'vendors': self.vendors(), 'canCreate': bool(ents)})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = MachineIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        e = self.entity(d.pop('entityId', None), 'create_draft'); d.pop('reason', None)
        return Response(self.out(svc.machine_create(request.user, self.authz, e, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = MachineIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        d.pop('entityId', None); d.pop('reason', None)
        return Response(self.out(svc.machine_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=True, methods=['post'])
    def details(self, request, pk=None):
        ser = MachineIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        if not d.get('expectedVersion'): raise DomainError('expectedVersion is required', field_errors={'expectedVersion': ['Required']})
        return Response(self.out(svc.machine_details(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d), True))

    @action(detail=True, methods=['post'])
    def renew(self, request, pk=None):
        ser = RenewIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        return Response(self.out(svc.machine_renew(request.user, self.authz, self._get(pk), d.pop('expectedVersion'), d), True))

    @action(detail=True, methods=['post'])
    def retire(self, request, pk=None):
        ser = Versioned(data=request.data); ser.is_valid(raise_exception=True)
        return Response(self.out(svc.machine_retire(request.user, self.authz, self._get(pk), ser.validated_data['expectedVersion'], ser.validated_data['reason']), True))

    @action(detail=False, methods=['get'])
    def due(self, request):
        """Certificates, rentals and services due / expired across the visible fleet."""
        items = [self.out(m) for m in self.scope_filter(self.qs()).filter(status='active').order_by('code')]
        return Response({'items': [i for i in items if any(f.endswith(('_due', '_expired', '_overdue', '_expiring')) for f in i['flags'])]})

    @action(detail=False, methods=['get'])
    def wbs(self, request):
        from projects.models import WbsNode
        p = Project.objects.filter(pk=request.query_params.get('project'), org=request.user.org).first()
        if not p: return Response({'items': []})
        return Response({'items': [{'id': str(w.pk), 'code': w.code, 'name': w.name} for w in WbsNode.objects.filter(project=p, is_active=True).order_by('code')[:1000]]})

    @action(detail=False, methods=['get'])
    def calendar(self, request):
        """MC-04 board: bookings per machine for a date window (default today + 13 days)."""
        q = request.query_params
        try: start = serializers.DateField().to_internal_value(q['from']) if q.get('from') else business_date()
        except Exception: start = business_date()
        end = start + timedelta(days=min(int(q.get('days') or 14), 45))
        ms = list(self.scope_filter(self.qs()).filter(status='active').order_by('code'))
        tz = svc.ist()
        from datetime import datetime, time
        lo, hi = datetime.combine(start, time.min, tz), datetime.combine(end, time.min, tz)
        bks = MachineBooking.objects.filter(machine__in=ms, status__in=['in_review', 'confirmed', 'dispatched', 'closed'], start_at__lt=hi, end_at__gt=lo).select_related('project')
        downs = MachineDowntime.objects.filter(machine__in=ms, status__in=['open', 'in_review', 'closed'], start_at__lt=hi).filter(Q(end_at__isnull=True) | Q(end_at__gt=lo))
        return Response({'from': start, 'to': end, 'machines': [machine_ref(m) for m in ms],
                         'bookings': [{'id': str(b.pk), 'machineId': str(b.machine_id), 'documentNo': b.document_no, 'status': b.status, 'activity': b.activity, 'project': b.project.code,
                                       'startAt': b.start_at, 'endAt': b.end_at, 'operator': b.operator_name} for b in bks],
                         'downtime': [{'id': str(x.pk), 'machineId': str(x.machine_id), 'documentNo': x.document_no, 'startAt': x.start_at, 'endAt': x.end_at, 'status': x.status}
                                      for x in downs]})

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[m.code, m.name, m.category, m.ownership, m.asset.tag if m.asset_id else '', m.vendor.legal_name if m.vendor_id else '', m.agreement_ref, m.rental_to or '',
                 s(m.rental_rate) or '', m.rate_basis, m.make, m.model_no, m.registration_no, m.project.code, m.meter_unit, svc.mtr(m.current_meter), m.availability,
                 m.load_test_valid_to or '', m.fitness_valid_to or '', m.insurance_valid_to or '', svc.service_state(m)['nextMeter'] or '', svc.service_state(m)['nextOn'] or '',
                 m.status, ' '.join(svc.flags(m))] for m in self.filtered('export').exclude(status='cancelled').order_by('code')]
        return csv_response('machine-register', ['Code', 'Machine', 'Category', 'Ownership', 'Asset tag', 'Hire vendor', 'Agreement', 'Hire valid to', 'Hire rate', 'Basis',
                                                 'Make', 'Model', 'Registration', 'Project', 'Meter unit', 'Meter', 'Availability', 'Load test to', 'Fitness to', 'Insurance to',
                                                 'Next service (meter)', 'Next service (date)', 'Status', 'Flags'], rows)


# ---- MC-02 specifications -------------------------------------------------------------------------------------------------
class SpecIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    make = serializers.CharField(max_length=80, required=False, allow_blank=True)
    modelNo = serializers.CharField(max_length=80, source='model_no', required=False, allow_blank=True)
    capacity = serializers.DecimalField(**M, required=False, allow_null=True)
    capacityUnit = serializers.CharField(max_length=20, source='capacity_unit', required=False, allow_blank=True)
    fuelType = serializers.ChoiceField(choices=FUEL_TYPES, source='fuel_type', required=False)
    tankLitres = serializers.DecimalField(max_digits=8, decimal_places=1, source='tank_litres', required=False, allow_null=True)
    meterUnit = serializers.ChoiceField(choices=METER_UNITS, source='meter_unit', required=False)
    fuelNorm = serializers.DecimalField(max_digits=8, decimal_places=2, source='fuel_norm', required=False, allow_null=True)
    tolerancePct = serializers.DecimalField(max_digits=5, decimal_places=1, source='tolerance_pct', required=False)
    conversionFactor = serializers.DecimalField(max_digits=10, decimal_places=4, source='conversion_factor', required=False, allow_null=True)
    attachments = serializers.CharField(max_length=500, required=False, allow_blank=True)
    inspectionParams = serializers.CharField(max_length=5000, source='inspection_params', required=False, allow_blank=True)
    effectiveFrom = serializers.DateField(source='effective_from', required=False)
    changeNote = serializers.CharField(max_length=500, source='change_note', required=False, allow_blank=True)


class SpecViewSet(Acting, Base):
    resource = 'machine_spec'
    model = MachineSpec
    action_fn = plain(svc.spec_transition)

    def out(self, x, detail=False):
        d = {**self.row(x), 'revision': x.revision, 'make': x.make, 'modelNo': x.model_no, 'capacity': s(x.capacity) if x.capacity else None, 'capacityUnit': x.capacity_unit,
             'fuelType': x.fuel_type, 'tankLitres': s(x.tank_litres) if x.tank_litres else None, 'meterUnit': x.meter_unit, 'fuelNorm': s(x.fuel_norm) if x.fuel_norm else None,
             'tolerancePct': str(x.tolerance_pct), 'conversionFactor': str(x.conversion_factor) if x.conversion_factor else None, 'attachments': x.attachments,
             'inspectionParams': x.inspection_params, 'effectiveFrom': x.effective_from, 'changeNote': x.change_note, 'approvedAt': x.approved_at,
             'unitChange': x.meter_unit != x.machine.meter_unit and x.status not in ('active', 'superseded')}
        if detail: d.update({'approvals': engine.history(x), 'files': file_list(x)})
        return d

    def list(self, request):
        return Response({'items': [self.out(x) for x in self.filtered().exclude(status='cancelled').order_by('machine__code', '-revision')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'machines': self.machines_for('create_draft', ('draft', 'returned', 'in_review', 'approved', 'active')), 'fuelTypes': FUEL_TYPES,
                         'meterUnits': METER_UNITS})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = SpecIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.spec_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = SpecIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.spec_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))


# ---- MC-04 bookings -------------------------------------------------------------------------------------------------------
class BookingIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    wbsId = serializers.UUIDField(required=False, allow_null=True)
    operatorId = serializers.UUIDField(required=False, allow_null=True)
    operatorName = serializers.CharField(max_length=160, source='operator_name', required=False, allow_blank=True)
    activity = serializers.CharField(max_length=300, required=False)
    startAt = serializers.DateTimeField(source='start_at', required=False)
    endAt = serializers.DateTimeField(source='end_at', required=False)
    exceptionReason = serializers.CharField(max_length=500, source='exception_reason', required=False, allow_blank=True)


class BookingViewSet(Acting, Base):
    resource = 'machine_booking'
    model = MachineBooking
    maker_only = False
    action_fn = extra(svc.booking_action)

    def search_q(self, term): return super().search_q(term) | Q(activity__icontains=term) | Q(operator_name__icontains=term)

    def out(self, b, detail=False):
        d = {**self.row(b), 'activity': b.activity, 'wbs': {'id': str(b.wbs_id), 'code': b.wbs.code, 'name': b.wbs.name} if b.wbs_id else None, 'startAt': b.start_at,
             'endAt': b.end_at, 'operator': user_ref(b.operator), 'operatorName': b.operator_name, 'outsideRental': b.outside_rental, 'exceptionReason': b.exception_reason,
             'workOrder': doc_ref(b.work_order) if b.work_order_id else None, 'confirmedAt': b.confirmed_at, 'confirmedBy': svc.who(b.confirmed_by),
             'dispatchedAt': b.dispatched_at, 'dispatchedBy': svc.who(b.dispatched_by), 'startMeter': svc.mtr(b.start_meter) if b.start_meter is not None else None,
             'closedAt': b.closed_at, 'endMeter': svc.mtr(b.end_meter) if b.end_meter is not None else None, 'releaseReason': b.release_reason,
             'hours': s(svc.hours_between(b.start_at, b.end_at)), 'permittedTransitions': svc.booking_transitions(b, self.authz, self.request.user),
             'rentalWindow': [b.machine.rental_from, b.machine.rental_to] if b.machine.ownership == 'rented' else None}
        if detail: d.update({'approvals': engine.history(b), 'files': file_list(b), 'spec': b.spec.revision if b.spec_id else None})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('from'): qs = qs.filter(end_at__date__gte=q['from'])
        if q.get('to'): qs = qs.filter(start_at__date__lte=q['to'])
        if not q.get('status') and not q.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(b) for b in qs.select_related('wbs', 'operator', 'work_order', 'machine').order_by('-start_at')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'machines': self.machines_for(), 'allMachines': self.machines_for('view'), 'projects': self.projects(), 'users': self.users()})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = BookingIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        if not d.get('machine'): raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.booking_create(request.user, self.authz, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = BookingIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        return Response(self.out(svc.booking_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[b.document_no, b.machine.code, b.project.code, b.activity, svc.fmt(b.start_at), svc.fmt(b.end_at), b.operator_name, b.status,
                 'Yes' if b.outside_rental else '', b.exception_reason] for b in self.filtered('export').exclude(status='cancelled').order_by('start_at')]
        return csv_response('machine-schedule', ['Booking', 'Machine', 'Project', 'Activity', 'Start', 'End', 'Operator', 'Status', 'Outside hire', 'Exception'], rows)


# ---- MC-05 logs + meter resets --------------------------------------------------------------------------------------------
class LogIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    bookingId = serializers.UUIDField(required=False, allow_null=True)
    operatorId = serializers.UUIDField(required=False, allow_null=True)
    operatorName = serializers.CharField(max_length=160, source='operator_name', required=False, allow_blank=True)
    logDate = serializers.DateField(source='log_date', required=False)
    activity = serializers.CharField(max_length=300, required=False, allow_blank=True)
    startMeter = serializers.DecimalField(**R, source='start_meter', required=False)
    endMeter = serializers.DecimalField(**R, source='end_meter', required=False)
    hours = serializers.DecimalField(max_digits=6, decimal_places=1, required=False, allow_null=True)
    idleHours = serializers.DecimalField(max_digits=6, decimal_places=1, source='idle_hours', required=False)
    fuelLitres = serializers.DecimalField(max_digits=9, decimal_places=1, source='fuel_litres', required=False)
    remarks = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class LogViewSet(Acting, Base):
    resource = 'machine_log'
    model = MachineLog
    action_fn = plain(svc.log_transition)

    def out(self, l, detail=False):
        d = {**self.row(l), 'logDate': l.log_date, 'activity': l.activity, 'booking': doc_ref(l.booking) if l.booking_id else None, 'operator': user_ref(l.operator),
             'operatorName': l.operator_name, 'startMeter': svc.mtr(l.start_meter), 'endMeter': svc.mtr(l.end_meter), 'hours': svc.mtr(l.hours), 'idleHours': svc.mtr(l.idle_hours),
             'fuelLitres': s(l.fuel_litres), 'meterUnit': l.meter_unit, 'norm': s(l.norm) if l.norm else None, 'tolerancePct': str(l.tolerance_pct) if l.tolerance_pct else None,
             'efficiency': str(l.efficiency) if l.efficiency is not None else None, 'specRevision': l.spec.revision if l.spec_id else None, 'flags': l.flags or [],
             'remarks': l.remarks, 'approvedAt': l.approved_at}
        if detail: d.update({'approvals': engine.history(l), 'files': file_list(l)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('from'): qs = qs.filter(log_date__gte=q['from'])
        if q.get('to'): qs = qs.filter(log_date__lte=q['to'])
        if not q.get('status') and not q.get('all'): qs = qs.exclude(status='cancelled')
        items = [self.out(l) for l in qs.select_related('booking', 'operator', 'spec').order_by('-log_date', '-created_at')[:1500]]
        if q.get('abnormal'): items = [i for i in items if set(i['flags']) & svc.ABNORMAL]
        return Response({'items': items, 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ms = self.machines_for()
        ids = [m['id'] for m in ms]
        bookings = MachineBooking.objects.filter(machine_id__in=ids, status__in=['confirmed', 'dispatched', 'closed'],
                                                 end_at__date__gte=business_date() - timedelta(days=45)).order_by('-start_at')[:500]
        return Response({'machines': ms, 'users': self.users(),
                         'bookings': [{'id': str(b.pk), 'documentNo': b.document_no, 'machineId': str(b.machine_id), 'activity': b.activity, 'startAt': b.start_at} for b in bookings]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = LogIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.log_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = LogIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.log_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[l.document_no, l.machine.code, l.log_date, l.activity, l.operator_name, svc.mtr(l.start_meter), svc.mtr(l.end_meter), l.meter_unit, s(l.hours), s(l.idle_hours),
                 s(l.fuel_litres), l.efficiency or '', s(l.norm) if l.norm else '', ' '.join(l.flags or []), l.status] for l in self.filtered('export').exclude(status='cancelled').order_by('log_date')]
        return csv_response('machine-logbook', ['Log', 'Machine', 'Date', 'Activity', 'Operator', 'Start', 'End', 'Unit', 'Hours', 'Idle', 'Fuel (L)', 'L / unit', 'Norm',
                                                'Flags', 'Status'], rows)


class ResetIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=RESET_KINDS, required=False)
    readingDate = serializers.DateField(source='reading_date', required=False)
    newReading = serializers.DecimalField(**R, source='new_reading', required=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class ResetViewSet(Acting, Base):
    resource = 'machine_meter'
    model = MeterReset
    action_fn = plain(svc.reset_transition)

    def out(self, r, detail=False):
        d = {**self.row(r), 'kind': r.kind, 'readingDate': r.reading_date, 'oldReading': svc.mtr(r.old_reading), 'newReading': svc.mtr(r.new_reading), 'reason': r.reason,
             'dueBefore': svc.mtr(r.due_before) if r.due_before is not None else None, 'dueAfter': svc.mtr(r.due_after) if r.due_after is not None else None, 'approvedAt': r.approved_at}
        if detail: d.update({'approvals': engine.history(r), 'files': file_list(r)})
        return d

    def list(self, request):
        return Response({'items': [self.out(r) for r in self.filtered().exclude(status='cancelled')[:500]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = ResetIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.reset_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = ResetIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.reset_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))


# ---- MC-06 downtime -------------------------------------------------------------------------------------------------------
class DowntimeIn(serializers.Serializer):
    machineId = serializers.UUIDField()
    bookingId = serializers.UUIDField(required=False, allow_null=True)
    startAt = serializers.DateTimeField(source='start_at', required=False)
    fault = serializers.CharField(max_length=500)
    severity = serializers.ChoiceField(choices=SEVERITY, required=False, default='breakdown')
    cause = serializers.ChoiceField(choices=CAUSES, required=False, default='mechanical')
    actionTaken = serializers.CharField(max_length=1000, source='action_taken', required=False, allow_blank=True)


class DowntimeViewSet(Acting, Base):
    resource = 'machine_downtime'
    model = MachineDowntime
    action_fn = extra(svc.downtime_action)

    def out(self, x, detail=False):
        d = {**self.row(x), 'startAt': x.start_at, 'endAt': x.end_at, 'fault': x.fault, 'severity': x.severity, 'cause': x.cause, 'actionTaken': x.action_taken,
             'booking': doc_ref(x.booking) if x.booking_id else None, 'hours': s(svc.hours_between(x.start_at, x.end_at or svc.timezone.now())),
             'permittedTransitions': svc.downtime_transitions(x, self.authz, self.request.user), 'canEdit': False, 'approvedAt': x.approved_at,
             'impacted': [{'id': str(b.pk), 'documentNo': b.document_no, 'status': b.status, 'activity': b.activity, 'startAt': b.start_at, 'endAt': b.end_at,
                           'project': b.project.code} for b in svc.impacted(x).select_related('project')] if x.status in ('open', 'in_review') else []}
        if detail: d.update({'approvals': engine.history(x), 'files': file_list(x),
                             'repairs': [doc_ref(r) for r in x.repairs.exclude(status='cancelled')], 'canRepair': x.status in ('open', 'in_review') and self.authz.can('machine_repair', 'create_draft', RepairJob(org=x.org, entity=x.entity, project=x.machine.project, site=x.machine.site)).allowed})
        return d

    def list(self, request):
        qs = self.filtered()
        if not request.query_params.get('status') and not request.query_params.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(x) for x in qs.select_related('booking').order_by('-start_at')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ms = self.machines_for()
        bks = MachineBooking.objects.filter(machine_id__in=[m['id'] for m in ms], status__in=['confirmed', 'dispatched']).order_by('start_at')[:500]
        return Response({'machines': ms, 'severity': SEVERITY, 'causes': CAUSES,
                         'bookings': [{'id': str(b.pk), 'documentNo': b.document_no, 'machineId': str(b.machine_id), 'activity': b.activity} for b in bks]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = DowntimeIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        return Response(self.out(svc.downtime_create(request.user, self.authz, d.pop('machine'), d), True), status=201)

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[x.document_no, x.machine.code, svc.fmt(x.start_at), svc.fmt(x.end_at), s(svc.hours_between(x.start_at, x.end_at)) if x.end_at else 'open', x.severity, x.cause,
                 x.fault, x.action_taken, x.status] for x in self.filtered('export').exclude(status='cancelled').order_by('start_at')]
        return csv_response('machine-downtime', ['Downtime', 'Machine', 'From', 'To', 'Hours', 'Severity', 'Cause', 'Fault', 'Action taken', 'Status'], rows)


# ---- MC-07 fuel issue -----------------------------------------------------------------------------------------------------
class FuelIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    lotId = serializers.UUIDField(required=False)
    qty = serializers.DecimalField(max_digits=12, decimal_places=3, required=False)
    issueDate = serializers.DateField(source='issue_date', required=False)
    meterReading = serializers.DecimalField(**R, source='meter_reading', required=False, allow_null=True)
    receiverId = serializers.UUIDField(required=False, allow_null=True)
    receiverName = serializers.CharField(max_length=160, source='receiver_name', required=False, allow_blank=True)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


def lot_ref(lot):
    from procurement.stock import available
    return {'id': str(lot.pk), 'documentNo': lot.document_no, 'batch': lot.batch, 'item': f'{lot.item.code} · {lot.item.name}', 'uom': lot.uom.code,
            'bin': lot.bin.code if hasattr(lot.bin, 'code') else str(lot.bin_id), 'projectId': str(lot.project_id), 'available': str(available(lot))}


class FuelViewSet(Acting, Base):
    resource = 'machine_fuel'
    model = FuelIssue
    action_fn = plain(svc.fuel_transition)

    def out(self, f, detail=False):
        d = {**self.row(f), 'lot': lot_ref(f.lot), 'qty': str(f.qty), 'issueDate': f.issue_date, 'meterReading': svc.mtr(f.meter_reading) if f.meter_reading is not None else None,
             'receiver': user_ref(f.receiver), 'receiverName': f.receiver_name, 'note': f.note, 'unitCost': str(f.unit_cost), 'amount': s(f.amount), 'postedAt': f.posted_at,
             'approvedAt': f.approved_at}
        if detail: d.update({'approvals': engine.history(f), 'files': file_list(f)})
        return d

    def list(self, request):
        qs = self.filtered()
        q = request.query_params
        if q.get('from'): qs = qs.filter(issue_date__gte=q['from'])
        if q.get('to'): qs = qs.filter(issue_date__lte=q['to'])
        if not q.get('status') and not q.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(f) for f in qs.select_related('lot__item', 'lot__uom', 'lot__bin', 'receiver').order_by('-issue_date', '-created_at')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        from procurement.models import StockLot
        from procurement.stock import available
        ms = self.machines_for()
        pids = {m['projectId'] for m in ms}
        term = request.query_params.get('search', '').strip()
        lots = StockLot.objects.filter(org=request.user.org, project_id__in=pids, ownership='own').select_related('item', 'uom', 'bin')
        if term: lots = lots.filter(Q(item__name__icontains=term) | Q(item__code__icontains=term) | Q(batch__icontains=term))
        else: lots = lots.filter(Q(item__name__iregex=r'diesel|hsd|petrol|fuel|lubric|oil|grease') | Q(item__category__name__iregex=r'fuel|pol|lubric'))
        out = [lot_ref(l) for l in lots.order_by('created_at')[:300] if available(l) > 0]
        return Response({'machines': ms, 'lots': out, 'users': self.users()})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = FuelIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.fuel_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = FuelIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.fuel_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=False, methods=['get'])
    def reconcile(self, request):
        q = request.query_params
        try:
            end = serializers.DateField().to_internal_value(q['to']) if q.get('to') else business_date()
            start = serializers.DateField().to_internal_value(q['from']) if q.get('from') else end.replace(day=1)
        except Exception: raise DomainError('Invalid dates', field_errors={'from': ['Invalid']})
        ms = MachineViewSet(request=request, format_kwarg=None)
        ms.request = request
        machines = ms.scope_filter(Machine.objects.filter(org=request.user.org, status__in=['active', 'retired'])).order_by('code')
        return Response({'from': start, 'to': end, 'items': svc.fuel_reconcile(machines, start, end)})

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[f.document_no, f.machine.code, f.issue_date, f.lot.item.name, f.lot.batch, str(f.qty), f.lot.uom.code, svc.mtr(f.meter_reading) if f.meter_reading is not None else '',
                 f.receiver_name, str(f.unit_cost), s(f.amount), f.status] for f in self.filtered('export').exclude(status='cancelled').select_related('lot__item', 'lot__uom').order_by('issue_date')]
        return csv_response('machine-fuel-issues', ['Issue', 'Machine', 'Date', 'Fuel', 'Batch', 'Qty', 'UOM', 'Meter', 'Received by', 'Unit cost', 'Amount', 'Status'], rows)


# ---- MC-08 repairs --------------------------------------------------------------------------------------------------------
class RepairIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    downtimeId = serializers.UUIDField(required=False, allow_null=True)
    vendorId = serializers.UUIDField(required=False, allow_null=True)
    fault = serializers.CharField(max_length=500, required=False)
    holdsMachine = serializers.BooleanField(source='holds_machine', required=False)
    estimateParts = serializers.DecimalField(**M, source='estimate_parts', required=False)
    estimateLabour = serializers.DecimalField(**M, source='estimate_labour', required=False)


class RepairViewSet(Acting, Base):
    resource = 'machine_repair'
    model = RepairJob
    maker_only = False
    action_fn = extra(svc.repair_action)

    def out(self, r, detail=False):
        d = {**self.row(r), 'fault': r.fault, 'downtime': doc_ref(r.downtime) if r.downtime_id else None, 'vendor': vendor_ref(r.vendor), 'holdsMachine': r.holds_machine,
             'estimateParts': s(r.estimate_parts), 'estimateLabour': s(r.estimate_labour), 'labourCost': s(r.labour_cost), 'outsidePartsCost': s(r.outside_parts_cost),
             'vendorInvoice': r.vendor_invoice, 'workDone': r.work_done, 'readiness': r.readiness, 'readinessNote': r.readiness_note, 'startedAt': r.started_at,
             'completedAt': r.completed_at, 'completedBy': svc.who(r.completed_by), 'verifiedAt': r.verified_at, 'verifiedBy': svc.who(r.verified_by), 'verifyNote': r.verify_note,
             'totals': svc.repair_totals(r), 'permittedTransitions': svc.repair_transitions(r, self.authz, self.request.user)}
        if detail: d.update({'approvals': engine.history(r), 'files': file_list(r),
                             'parts': [{'id': p.pk, 'lot': lot_ref(p.lot), 'qty': str(p.qty), 'unitCost': str(p.unit_cost), 'amount': s(p.amount), 'by': svc.who(p.issued_by),
                                        'at': p.issued_at} for p in r.parts.select_related('lot__item', 'lot__uom', 'lot__bin')]})
        return d

    def list(self, request):
        qs = self.filtered()
        if not request.query_params.get('status') and not request.query_params.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(r) for r in qs.select_related('vendor', 'downtime').order_by('-created_at')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ms = self.machines_for()
        downs = MachineDowntime.objects.filter(machine_id__in=[m['id'] for m in ms], status__in=['open', 'in_review'])
        return Response({'machines': ms, 'vendors': self.vendors(), 'readiness': READINESS,
                         'downtime': [{'id': str(x.pk), 'documentNo': x.document_no, 'machineId': str(x.machine_id), 'fault': x.fault} for x in downs]})

    @action(detail=True, methods=['get'])
    def lots(self, request, pk=None):
        from procurement.models import StockLot
        from procurement.stock import available
        r = self._get(pk)
        term = request.query_params.get('search', '').strip()
        lots = StockLot.objects.filter(org=request.user.org, project_id=r.project_id, entity_id=r.entity_id, ownership='own').select_related('item', 'uom', 'bin')
        if term: lots = lots.filter(Q(item__name__icontains=term) | Q(item__code__icontains=term) | Q(batch__icontains=term))
        return Response({'items': [lot_ref(l) for l in lots.order_by('created_at')[:300] if available(l) > 0]})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = RepairIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.repair_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = RepairIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.repair_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = []
        for r in self.filtered('export').exclude(status='cancelled').order_by('created_at'):
            t = svc.repair_totals(r)
            rows.append([r.document_no, r.machine.code, r.fault, r.vendor.legal_name if r.vendor_id else 'In-house', t['estimate'], t['parts'], t['labour'], t['total'],
                         r.readiness, r.status])
        return csv_response('machine-repairs', ['Job', 'Machine', 'Fault', 'Vendor', 'Estimate', 'Parts', 'Labour', 'Total', 'Readiness', 'Status'], rows)


# ---- MC-09 servicing ------------------------------------------------------------------------------------------------------
class ServiceIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    vendorId = serializers.UUIDField(required=False, allow_null=True)
    serviceType = serializers.CharField(max_length=60, source='service_type', required=False)
    plannedOn = serializers.DateField(source='planned_on', required=False, allow_null=True)
    doneOn = serializers.DateField(source='done_on', required=False, allow_null=True)
    meterAtService = serializers.DecimalField(**R, source='meter_at_service', required=False, allow_null=True)
    checklist = serializers.ListField(child=serializers.DictField(), required=False, max_length=60)
    cost = serializers.DecimalField(**M, required=False)
    remarks = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class ServiceViewSet(Acting, Base):
    resource = 'machine_service'
    model = ServiceRecord
    maker_only = False
    action_fn = plain(svc.service_transition)

    def out(self, x, detail=False):
        d = {**self.row(x), 'serviceType': x.service_type, 'dueBasis': x.due_basis, 'dueMeter': svc.mtr(x.due_meter) if x.due_meter is not None else None, 'dueOn': x.due_on,
             'plannedOn': x.planned_on, 'doneOn': x.done_on, 'meterAtService': svc.mtr(x.meter_at_service) if x.meter_at_service is not None else None, 'checklist': x.checklist,
             'vendor': vendor_ref(x.vendor), 'cost': s(x.cost), 'remarks': x.remarks, 'nextMeter': svc.mtr(x.next_meter) if x.next_meter is not None else None, 'nextOn': x.next_on,
             'approvedAt': x.approved_at, 'meterUnit': x.machine.meter_unit, 'currentMeter': svc.mtr(x.machine.current_meter)}
        if detail: d.update({'approvals': engine.history(x), 'files': file_list(x)})
        return d

    def list(self, request):
        qs = self.filtered()
        if not request.query_params.get('status') and not request.query_params.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(x) for x in qs.select_related('vendor').order_by('-created_at')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def due(self, request):
        ms = MachineViewSet(); ms.request = request; ms.format_kwarg = None
        machines = ms.scope_filter(Machine.objects.filter(org=request.user.org, status='active')).order_by('code')
        return Response({'items': [{**machine_ref(m), 'currentMeter': svc.mtr(m.current_meter), 'service': st, 'lastServiceOn': m.last_service_on,
                                    'lastServiceMeter': svc.mtr(m.last_service_meter) if m.last_service_meter is not None else None,
                                    'open': doc_ref(m.services.filter(status__in=['draft', 'returned', 'in_review']).first())} for m, st in svc.service_due_list(machines)]})

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ms = self.machines_for()
        objs = {str(m.pk): m for m in Machine.objects.filter(pk__in=[x['id'] for x in ms]).select_related('active_spec')}
        return Response({'machines': [{**m, 'service': svc.service_state(objs[m['id']]), 'checklist': svc.checklist_for(objs[m['id']])} for m in ms], 'vendors': self.vendors()})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = ServiceIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.service_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = ServiceIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.service_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))


# ---- MC-10 work orders ----------------------------------------------------------------------------------------------------
class WorkOrderIn(serializers.Serializer):
    machineId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    siteId = serializers.UUIDField(required=False, allow_null=True)
    wbsId = serializers.UUIDField(required=False, allow_null=True)
    operatorId = serializers.UUIDField(required=False, allow_null=True)
    operatorName = serializers.CharField(max_length=160, source='operator_name', required=False, allow_blank=True)
    jobType = serializers.ChoiceField(choices=JOB_TYPES, source='job_type', required=False)
    activity = serializers.CharField(max_length=300, required=False)
    plannedStart = serializers.DateTimeField(source='planned_start', required=False)
    plannedEnd = serializers.DateTimeField(source='planned_end', required=False)
    rateBasis = serializers.ChoiceField(choices=RATE_BASIS, source='rate_basis', required=False)
    rate = serializers.DecimalField(**M, required=False, allow_null=True)
    estQty = serializers.DecimalField(max_digits=10, decimal_places=2, source='est_qty', required=False)
    exceptionReason = serializers.CharField(max_length=500, source='exception_reason', required=False, allow_blank=True)


class WorkOrderViewSet(Acting, Base):
    resource = 'machine_work_order'
    model = MachineWorkOrder
    action_fn = extra(svc.wo_action)

    def search_q(self, term): return super().search_q(term) | Q(activity__icontains=term)

    def out(self, w, detail=False):
        d = {**self.row(w), 'jobType': w.job_type, 'activity': w.activity, 'wbs': {'id': str(w.wbs_id), 'code': w.wbs.code, 'name': w.wbs.name} if w.wbs_id else None,
             'operator': user_ref(w.operator), 'operatorName': w.operator_name, 'plannedStart': w.planned_start, 'plannedEnd': w.planned_end, 'rateBasis': w.rate_basis,
             'rate': s(w.rate), 'estQty': s(w.est_qty), 'estimate': s(Decimal(w.est_qty) * Decimal(w.rate)), 'exceptionReason': w.exception_reason,
             'booking': doc_ref(w.booking) if w.booking_id else None, 'actualQty': s(w.actual_qty) if w.actual_qty is not None else None, 'otherCharges': s(w.other_charges),
             'chargesNote': w.charges_note, 'cost': s(w.cost), 'approvedAt': w.approved_at, 'dispatchedAt': w.dispatched_at, 'closedAt': w.closed_at,
             'closedBy': svc.who(w.closed_by), 'costPosted': bool(w.cost_event_key), 'permittedTransitions': svc.wo_transitions(w, self.authz, self.request.user),
             'outsideRental': svc.outside_rental(w.machine, w.planned_start, w.planned_end)}
        if detail: d.update({'approvals': engine.history(w), 'files': file_list(w)})
        return d

    def list(self, request):
        qs = self.filtered()
        if not request.query_params.get('status') and not request.query_params.get('all'): qs = qs.exclude(status='cancelled')
        return Response({'items': [self.out(w) for w in qs.select_related('wbs', 'operator', 'booking').order_by('-planned_start')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        return Response({'machines': self.machines_for(), 'projects': self.projects(), 'users': self.users(), 'jobTypes': JOB_TYPES, 'rateBasis': RATE_BASIS})

    @transaction.atomic
    def create(self, request):
        r = self._create(request); self._get(r.data['id']); return r

    @idempotent
    def _create(self, request):
        ser = WorkOrderIn(data=request.data); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data))
        m = d.pop('machine', None)
        if not m: raise DomainError('Choose the machine', field_errors={'machineId': ['Required']})
        return Response(self.out(svc.wo_create(request.user, self.authz, m, d), True), status=201)

    def partial_update(self, request, pk=None):
        ser = WorkOrderIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = self.resolve(dict(ser.validated_data)); d.pop('machine', None)
        return Response(self.out(svc.wo_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d), True))

    @action(detail=False, methods=['get'])
    def export(self, request):
        rows = [[w.document_no, w.machine.code, w.project.code, w.wbs.code if w.wbs_id else '', w.job_type, w.activity, svc.fmt(w.planned_start), svc.fmt(w.planned_end),
                 w.rate_basis, s(w.rate), s(w.actual_qty) if w.actual_qty is not None else '', s(w.other_charges), s(w.cost), w.status]
                for w in self.filtered('export').exclude(status='cancelled').select_related('wbs').order_by('planned_start')]
        return csv_response('machine-work-orders', ['Work order', 'Machine', 'Project', 'WBS', 'Type', 'Activity', 'Start', 'End', 'Basis', 'Rate', 'Actual qty',
                                                    'Other charges', 'Cost', 'Status'], rows)
