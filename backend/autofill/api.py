"""AUTO-01..05 API: provenance, recent selections, templates, import jobs, OCR extractions, voice drafts, form metrics."""
import uuid
from datetime import date

from django.http import Http404, HttpResponse
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from core.services import DomainError

from iam.authz import Authz
from . import imports, onboarding, ocr, services as svc, voice
from .models import IMPORT_KINDS, METRIC_FORMS, OCR_DOC_TYPES, OUTCOMES, RECENT_KINDS, SOURCE_LABELS, SOURCES, TEMPLATE_FORMS, ImportJob


def _uuid(v):
    try: return uuid.UUID(str(v))
    except (ValueError, TypeError): raise Http404


class FieldIn(serializers.Serializer):
    field = serializers.CharField(max_length=80)
    origin = serializers.ChoiceField(choices=SOURCES)
    originRef = serializers.CharField(max_length=120, required=False, allow_blank=True, default='')
    original = serializers.JSONField(required=False, allow_null=True, default=None)
    value = serializers.JSONField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')


class ProvenanceIn(serializers.Serializer):
    resource = serializers.CharField(max_length=40)
    recordId = serializers.UUIDField()
    fields = FieldIn(many=True, allow_empty=False, max_length=300)


class ProvenanceViewSet(viewsets.ViewSet):
    def list(self, request):
        p = request.query_params
        rows = svc.provenance_list(request.user, p.get('resource', ''), _uuid(p.get('record')))
        return Response({'items': [svc.provenance_out(r) for r in rows], 'labels': SOURCE_LABELS})

    def create(self, request):
        s = ProvenanceIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        rows = svc.provenance_record(request.user, d['resource'], d['recordId'], [dict(f) for f in d['fields']])
        return Response({'items': [svc.provenance_out(r) for r in rows]}, status=201)


class RecentIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=RECENT_KINDS)
    ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=20)


class RecentViewSet(viewsets.ViewSet):
    def list(self, request):
        kind = request.query_params.get('kind', '')
        if kind not in RECENT_KINDS: raise DomainError('Unknown kind', field_errors={'kind': RECENT_KINDS})
        return Response({'items': svc.recent_list(request.user, kind)})

    def create(self, request):
        s = RecentIn(data=request.data); s.is_valid(raise_exception=True)
        return Response({'remembered': svc.recent_push(request.user, s.validated_data['kind'], [str(i) for i in s.validated_data['ids']])}, status=201)


class TemplateIn(serializers.Serializer):
    form = serializers.ChoiceField(choices=TEMPLATE_FORMS)
    name = serializers.CharField(max_length=120)
    payload = serializers.JSONField()
    projectId = serializers.UUIDField(required=False, allow_null=True)
    shared = serializers.BooleanField(default=False)


class TemplateViewSet(viewsets.ViewSet):
    def list(self, request):
        form = request.query_params.get('form', '')
        if form not in TEMPLATE_FORMS: raise DomainError('Unknown form', field_errors={'form': TEMPLATE_FORMS})
        pid = request.query_params.get('project') or None
        return Response({'items': [svc.template_out(t, request.user) for t in svc.templates_visible(request.user, form, pid and _uuid(pid))[:100]]})

    def create(self, request):
        s = TemplateIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        if not isinstance(d['payload'], dict): raise DomainError('Invalid template', field_errors={'payload': ['Object expected']})
        t = svc.template_save(request.user, d['form'], d['name'], d['payload'], d.get('projectId'), d['shared'])
        return Response(svc.template_out(t, request.user), status=201)

    @action(detail=True, methods=['post'])
    def use(self, request, pk=None):
        t, payload, warnings = svc.template_use(request.user, _uuid(pk))
        return Response({**svc.template_out(t, request.user), 'payload': payload, 'warnings': warnings})

    def destroy(self, request, pk=None):
        svc.template_archive(request.user, _uuid(pk))
        return Response(status=204)


class ImportViewSet(viewsets.ViewSet):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _file(self, request):
        f = request.FILES.get('file')
        if not f: raise DomainError('Choose a file', field_errors={'file': ['Required']})
        return f.name, f.read()

    def list(self, request):
        qs = ImportJob.objects.filter(org_id=request.user.org_id, created_by=request.user).select_related('project', 'created_by').order_by('-created_at')
        if request.query_params.get('kind'): qs = qs.filter(kind=request.query_params['kind'])
        return Response({'items': [imports.job_out(j) for j in qs[:50]], 'kinds': [{'kind': k, 'label': imports.KINDS[k].label} for k in IMPORT_KINDS]})

    def retrieve(self, request, pk=None):
        j = ImportJob.objects.filter(pk=_uuid(pk), org_id=request.user.org_id, created_by=request.user).select_related('project', 'created_by').first()
        if not j: raise Http404
        return Response(imports.job_out(j, rows=True))

    def create(self, request):
        """Dry run: validate every row, write nothing."""
        name, content = self._file(request)
        pid = request.data.get('projectId') or None
        j = imports.dry_run(request.user, request.data.get('kind', ''), name, content, pid and _uuid(pid))
        return Response(imports.job_out(j, rows=True), status=201)

    @action(detail=True, methods=['post'])
    def commit(self, request, pk=None):
        name, content = self._file(request)
        return Response(imports.job_out(imports.commit(request.user, _uuid(pk), name, content), rows=True))

    @action(detail=False, methods=['get'])
    def template(self, request):
        kind = request.query_params.get('kind', '')
        r = HttpResponse(imports.template_csv(kind), content_type='text/csv; charset=utf-8')
        r['Content-Disposition'] = f'attachment; filename="{kind}-import-template.csv"'
        return r


class OnboardingViewSet(viewsets.ViewSet):
    """AUTO-06 go-live workbook: download (one sheet per department) → check all sheets → import all valid rows."""
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if getattr(request.user, 'party_id', None):  # go-live data is internal — never for vendor / contractor / client logins
            from django.http import Http404
            raise Http404

    def list(self, request):
        dept = request.query_params.get('dept') or None
        r = HttpResponse(onboarding.workbook(request.user, dept), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        r['Content-Disposition'] = f'attachment; filename="BridgeLink-{dept or "all"}-data.xlsx"'
        return r

    @action(detail=False, methods=['get'])
    def status(self, request):
        return Response(onboarding.status(request.user))

    @action(detail=False, methods=['post'])
    def check(self, request):
        f = request.FILES.get('file')
        if not f: raise DomainError('Choose a file', field_errors={'file': ['Required']})
        jobs = onboarding.check(request.user, f.name, f.read())
        return Response({'jobs': [imports.job_out(j, rows=True) for j in jobs]}, status=201)

    @action(detail=False, methods=['post'])
    def commit(self, request):
        f = request.FILES.get('file')
        if not f: raise DomainError('Choose a file', field_errors={'file': ['Required']})
        ids = [_uuid(x) for x in str(request.data.get('jobIds', '')).split(',') if x.strip()]
        jobs = onboarding.commit(request.user, ids, f.name, f.read())
        return Response({'jobs': [imports.job_out(j, rows=True) for j in jobs]})

    @action(detail=False, methods=['post'])
    def attach(self, request):
        """Bulk documents & photos: one file per call, matched to its record by file name."""
        f = request.FILES.get('file')
        if not f: raise DomainError('Choose a file', field_errors={'file': ['Required']})
        if not onboarding.my_sheets(Authz(request.user)): raise DomainError('Not permitted', code='FORBIDDEN', status=403)
        return Response(onboarding.attach(request.user, f), status=201)


class ExtractIn(serializers.Serializer):
    fileId = serializers.UUIDField()
    docType = serializers.ChoiceField(choices=list(OCR_DOC_TYPES))


class ReviewLine(serializers.Serializer):
    lineNo = serializers.IntegerField(required=False, allow_null=True)
    itemId = serializers.UUIDField(required=False, allow_null=True)
    qty = serializers.CharField(max_length=30, required=False, allow_blank=True, allow_null=True)
    uom = serializers.CharField(max_length=10, required=False, allow_blank=True, allow_null=True)
    rate = serializers.CharField(max_length=30, required=False, allow_blank=True, allow_null=True)


class ReviewIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    supplierId = serializers.UUIDField(required=False, allow_null=True)
    documentNo = serializers.CharField(max_length=60, required=False, allow_blank=True)
    documentDate = serializers.CharField(max_length=30, required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=15, required=False, allow_blank=True)
    taxAmount = serializers.CharField(max_length=30, required=False, allow_blank=True)
    totalAmount = serializers.CharField(max_length=30, required=False, allow_blank=True)
    vehicleNo = serializers.CharField(max_length=20, required=False, allow_blank=True)
    ewayBillNo = serializers.CharField(max_length=20, required=False, allow_blank=True)
    netWeight = serializers.CharField(max_length=30, required=False, allow_blank=True)
    lines = ReviewLine(many=True, required=False)


class ExtractionViewSet(viewsets.ViewSet):
    def list(self, request):
        return Response({'items': [ocr.out(x, full=False) for x in ocr.history(request.user, _uuid(request.query_params.get('file')))],
                         'docTypes': [{'value': k, 'label': v[0], 'required': v[1]} for k, v in OCR_DOC_TYPES.items()]})

    def retrieve(self, request, pk=None):
        return Response(ocr.out(ocr.get(request.user, _uuid(pk))))

    def create(self, request):
        s = ExtractIn(data=request.data); s.is_valid(raise_exception=True)
        return Response(ocr.out(ocr.run(request.user, s.validated_data['fileId'], s.validated_data['docType'])), status=201)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        s = ReviewIn(data=request.data); s.is_valid(raise_exception=True); d = dict(s.validated_data)
        ver = d.pop('expectedVersion')
        final = {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in d.items() if k != 'lines'}
        final['lines'] = [{k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in dict(l).items()} for l in d.get('lines') or []]
        return Response(ocr.out(ocr.review(request.user, _uuid(pk), ver, final)))


class VoiceIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['material_request', 'dpr', 'quality_snag'])
    text = serializers.CharField(max_length=2000)
    lang = serializers.ChoiceField(choices=['hi', 'en'], default='hi')
    projectId = serializers.UUIDField()
    siteId = serializers.UUIDField(required=False, allow_null=True)
    date = serializers.DateField(required=False, allow_null=True)


class VoiceViewSet(viewsets.ViewSet):
    def create(self, request):
        s = VoiceIn(data=request.data); s.is_valid(raise_exception=True); d = s.validated_data
        return Response(voice.draft(request.user, d['kind'], d['text'], d['projectId'], d.get('siteId'), d.get('date'), d['lang']))


class MetricIn(serializers.Serializer):
    sessionId = serializers.UUIDField()
    form = serializers.ChoiceField(choices=list(METRIC_FORMS))
    startedAt = serializers.DateTimeField()
    finishedAt = serializers.DateTimeField()
    fieldsTotal = serializers.IntegerField(min_value=0, max_value=5000, default=0)
    fieldsPrefilled = serializers.IntegerField(min_value=0, max_value=5000, default=0)
    fieldsCorrected = serializers.IntegerField(min_value=0, max_value=5000, default=0)
    outcome = serializers.ChoiceField(choices=OUTCOMES)
    errorCode = serializers.CharField(max_length=60, required=False, allow_blank=True, default='')
    recordId = serializers.UUIDField(required=False, allow_null=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    device = serializers.ChoiceField(choices=['mobile', 'tablet', 'desktop'], required=False, allow_blank=True)
    sources = serializers.ListField(child=serializers.CharField(max_length=20), required=False, default=list, max_length=10)


class MetricViewSet(viewsets.ViewSet):
    def create(self, request):
        s = MetricIn(data=request.data); s.is_valid(raise_exception=True)
        row, made = svc.metric_record(request.user, dict(s.validated_data))
        return Response({'id': str(row.pk), 'recorded': made}, status=201 if made else 200)

    @action(detail=False, methods=['get'])
    def summary(self, request):
        p = request.query_params
        try: days = max(1, min(365, int(p.get('days') or 30)))
        except ValueError: days = 30
        pid = p.get('project') or None
        return Response(svc.metric_summary(request.user, days, pid and _uuid(pid)))
