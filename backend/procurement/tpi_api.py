"""Third-party inspection (TPI) requests: materials from pending QCs, tests, letter, agency report → QC."""
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.services import DomainError, Forbidden, audit, bump, check_version, next_document_no
from files.models import FileObject
from .models import QualityInspection, ThirdPartyInspection

OPEN_QC = ('draft', 'returned')


def _qc_row(x):
    lot = x.lot; root = lot.origin_receipt_line
    pl = root.schedule.line if root and root.schedule_id else None
    return {'id': str(x.pk), 'documentNo': x.document_no or lot.document_no, 'status': x.status, 'item': lot.item.name,
            'category': lot.item.category.name if lot.item.category_id else '', 'spec': pl.spec if pl else x.spec_snapshot,
            'receivedSpec': x.received_spec, 'qty': str(x.sampled_qty.normalize()), 'uom': lot.uom.code, 'heat': lot.heat, 'batch': lot.batch,
            'grnNo': root.receipt.document_no if root else '', 'poNo': pl.po.document_no if pl else ''}


def _files(t):
    return FileObject.objects.filter(owner_type=t._meta.label_lower, owner_id=t.pk, status='complete', is_removed=False)


def row(t, authz):
    e = t.entity
    return {'id': str(t.pk), 'documentNo': t.document_no, 'status': t.status, 'version': t.version, 'entityId': str(t.entity_id),
            'projectId': str(t.project_id) if t.project_id else None, 'project': t.project.name if t.project_id else '',
            'poId': str(t.po_id) if t.po_id else None, 'poNo': t.po.document_no if t.po_id else '', 'vendor': t.po.vendor.legal_name if t.po_id else '',
            'agencyName': t.agency_name, 'agencyAddress': t.agency_address, 'agencyContact': t.agency_contact, 'place': t.place,
            'tests': t.tests, 'subject': t.subject, 'letterBody': t.letter_body, 'result': t.result, 'reportNo': t.report_no,
            'reportDate': t.report_date.isoformat() if t.report_date else None, 'remarks': t.remarks,
            'sentAt': t.sent_at.isoformat() if t.sent_at else None, 'createdAt': t.created_at.isoformat(),
            'createdBy': t.created_by.get_full_name() or t.created_by.username, 'company': e.name,
            'materials': [_qc_row(x) for x in t.inspections.select_related('lot__item__category', 'lot__uom')],
            'reportFiles': _files(t).count(),
            'permissions': {'edit': t.status in ('draft', 'sent') and authz.can(t.RESOURCE, 'edit_draft', t).allowed}}


class TpiIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    inspectionIds = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, required=False)
    agencyName = serializers.CharField(source='agency_name', max_length=200, required=False, allow_blank=True)
    agencyAddress = serializers.CharField(source='agency_address', required=False, allow_blank=True)
    agencyContact = serializers.CharField(source='agency_contact', max_length=200, required=False, allow_blank=True)
    place = serializers.CharField(max_length=200, required=False, allow_blank=True)
    tests = serializers.ListField(child=serializers.CharField(max_length=120), required=False)
    subject = serializers.CharField(max_length=300, required=False, allow_blank=True)
    letterBody = serializers.CharField(source='letter_body', required=False, allow_blank=True)
    remarks = serializers.CharField(required=False, allow_blank=True)


class ResultIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    result = serializers.ChoiceField(choices=['pass', 'fail', 'partial'])
    reportNo = serializers.CharField(max_length=100)
    reportDate = serializers.DateField()
    remarks = serializers.CharField(required=False, allow_blank=True)


class TpiViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource = 'raw_material_qc'

    def qs(self):
        return ThirdPartyInspection.objects.select_related('po__vendor', 'project', 'entity', 'created_by')

    def _get(self, pk):
        return self.get_object_or_404(self.qs(), pk)

    def _qcs(self, ids):
        qs = QualityInspection.objects.filter(pk__in=ids).filter(self.authz.scope_q(self.resource, 'edit_draft')).select_related('lot')
        if len(qs) != len(set(ids)):
            raise Http404
        return list(qs)

    def list(self, request):
        qs = self.scope_filter(self.qs())
        if request.query_params.get('project'):
            qs = qs.filter(project_id=request.query_params['project'])
        return Response({'items': [row(t, self.authz) for t in qs.order_by('-created_at')[:200]], 'nextCursor': None})

    def retrieve(self, request, pk=None):
        return Response(row(self._get(pk), self.authz))

    @action(detail=False, methods=['get'])
    def candidates(self, request):
        """Pending QCs that can go for third-party inspection (same project as the starting QC)."""
        start = QualityInspection.objects.filter(pk=request.query_params.get('qc')).filter(self.authz.scope_q(self.resource, 'view')).first()
        qs = QualityInspection.objects.filter(status__in=OPEN_QC).filter(self.authz.scope_q(self.resource, 'edit_draft')).select_related('lot__item__category', 'lot__uom')
        if start:
            qs = qs.filter(project_id=start.project_id)
        elif request.query_params.get('project'):
            qs = qs.filter(project_id=request.query_params['project'])
        out = [_qc_row(x) for x in qs.order_by('-created_at')[:200]]
        po = None
        if start and start.lot.origin_receipt_line and start.lot.origin_receipt_line.schedule_id:
            p = start.lot.origin_receipt_line.schedule.line.po
            po = {'id': str(p.pk), 'documentNo': p.document_no, 'vendor': p.vendor.legal_name, 'labTestRequired': p.lab_test_required}
        last = ThirdPartyInspection.objects.filter(org=request.user.org).exclude(agency_name='').order_by('-created_at').values('agency_name', 'agency_address', 'agency_contact').first()
        return Response({'items': out, 'po': po, 'start': str(start.pk) if start else None, 'lastAgency': last})

    @idempotent
    def create(self, request):
        s = TpiIn(data=request.data); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        ids = d.pop('inspectionIds', None)
        if not ids:
            raise DomainError('Select at least one material', field_errors={'inspectionIds': ['required']})
        qcs = self._qcs(ids)
        if len({x.project_id for x in qcs}) > 1:
            raise DomainError('Pick materials of one project')
        first = qcs[0]; d.pop('expectedVersion', None)
        if not self.authz.check(self.resource, 'edit_draft', entity_id=first.entity_id, project_id=first.project_id, site_id=first.site_id).allowed:
            raise Http404
        root = first.lot.origin_receipt_line
        po = root.schedule.line.po if root and root.schedule_id else None
        with transaction.atomic():
            t = ThirdPartyInspection.objects.create(org_id=first.org_id, entity_id=first.entity_id, project_id=first.project_id, site_id=first.site_id,
                                                    po=po, created_by=request.user, updated_by=request.user, **d)
            t.inspections.set(qcs)
            t.document_no = next_document_no(t.entity, t.DOC_TYPE); t.save(update_fields=['document_no'])
            audit('third_party_inspection.create', t, actor=request.user)
        return Response(row(t, self.authz), status=201)

    def partial_update(self, request, pk=None):
        s = TpiIn(data=request.data, partial=True); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        with transaction.atomic():
            t = ThirdPartyInspection.objects.select_for_update().get(pk=self._get(pk).pk)
            check_version(t, d.pop('expectedVersion', None))
            if t.status not in ('draft', 'sent') or not self.authz.can(t.RESOURCE, 'edit_draft', t).allowed:
                raise DomainError('This request can no longer be edited', status=409)
            ids = d.pop('inspectionIds', None)
            if ids:
                t.inspections.set(self._qcs(ids))
            for k, v in d.items():
                setattr(t, k, v)
            t.updated_by = request.user; t.save(); bump(t, request.user)
            audit('third_party_inspection.update', t, actor=request.user)
        return Response(row(t, self.authz))

    @action(detail=True, methods=['post'])
    def send(self, request, pk=None):
        with transaction.atomic():
            t = ThirdPartyInspection.objects.select_for_update().get(pk=self._get(pk).pk)
            check_version(t, request.data.get('expectedVersion'))
            if not self.authz.can(t.RESOURCE, 'edit_draft', t).allowed: raise Forbidden('Not allowed')
            if t.status != 'draft': raise DomainError('Already sent', status=409)
            if not t.agency_name.strip(): raise DomainError('Enter the inspection agency', field_errors={'agencyName': ['required']})
            if not t.tests: raise DomainError('Select the tests', field_errors={'tests': ['required']})
            t.status, t.sent_at = 'sent', timezone.now(); t.save(); bump(t, request.user)
            audit('third_party_inspection.sent', t, actor=request.user)
        return Response(row(t, self.authz))

    @action(detail=True, methods=['post'])
    def result(self, request, pk=None):
        s = ResultIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        with transaction.atomic():
            t = ThirdPartyInspection.objects.select_for_update().get(pk=self._get(pk).pk)
            check_version(t, d['expectedVersion'])
            if not self.authz.can(t.RESOURCE, 'edit_draft', t).allowed: raise Forbidden('Not allowed')
            if t.status not in ('draft', 'sent'): raise DomainError('Report already recorded', status=409)
            if not _files(t).exists(): raise DomainError('Upload the third-party report first', code='REPORT_REQUIRED')
            t.result, t.report_no, t.report_date, t.remarks = d['result'], d['reportNo'].strip(), d['reportDate'], d.get('remarks', t.remarks)
            t.status = 'closed'; t.save(); bump(t, request.user)
            for x in t.inspections.filter(status__in=OPEN_QC):  # QC carries the agency report reference
                x.lab_reference = (x.lab_reference or t.report_no)[:100]
                note = f'Third-party inspection {t.document_no} ({t.agency_name}): {t.result.upper()}, report {t.report_no} dated {t.report_date:%d %b %Y}'
                x.results = (x.results + '\n' + note).strip() if x.results else note
                x.save(update_fields=['lab_reference', 'results'])
            audit('third_party_inspection.result', t, actor=request.user, data={'result': t.result, 'report': t.report_no})
        return Response(row(t, self.authz))
