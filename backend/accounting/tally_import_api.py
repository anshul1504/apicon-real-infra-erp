"""⭐ TL-02 Tally import API: upload masters / day book XML → preview → apply (accountant or finance checker: gl_account configure)."""
from datetime import date

from django.http import Http404
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from core.services import DomainError
from . import services as svc, tally_import as ti
from .api import Base
from .models import TallyImport


class TallyImportViewSet(Base):
    model = TallyImport
    resource = 'gl_account'

    def qs(self): return TallyImport.objects.filter(org=self.request.user.org).select_related('entity', 'created_by', 'applied_by')

    def _mine(self, pk):
        o = self.qs().filter(pk=pk).first()
        if not o or not self.authz.check('gl_account', 'configure', entity_id=o.entity_id).allowed: raise Http404
        return o

    def out(self, o, full=False):
        d = {'id': str(o.pk), 'kind': o.kind, 'fileName': o.file_name, 'status': o.status, 'entityId': str(o.entity_id), 'entity': o.entity.code,
             'summary': o.summary, 'result': o.result, 'createdBy': svc.who(o.created_by), 'createdAt': o.created_at,
             'appliedBy': svc.who(o.applied_by) if o.applied_by_id else None, 'appliedAt': o.applied_at}
        if full:
            if o.kind == 'masters': d['rows'] = o.data
            else: d['sample'] = o.data[:50]
        return d

    def list(self, request):
        ents = self.entities('configure')
        if not ents: raise Http404
        ids = {e['id'] for e in ents}
        items = [self.out(o) for o in self.qs().filter(entity_id__in=ids)[:50]]
        return Response({'items': items, 'entities': ents, 'fyStart': svc.fy_start(self.default_entity(), date.today())})

    def retrieve(self, request, pk=None): return Response(self.out(self._mine(pk), True))

    def create(self, request):
        return self.upload(request)

    @action(detail=False, methods=['post'], url_path='upload', parser_classes=[MultiPartParser, FormParser])
    def upload(self, request):
        e = self.entity(request.data.get('entityId'), 'configure')
        up = request.FILES.get('file')
        if not up: raise DomainError('Choose the Tally XML file', field_errors={'file': ['Missing']})
        o = ti.create(request.user, e, request.data.get('kind') or 'masters', up)
        return Response(self.out(o, True), status=201)

    @action(detail=True, methods=['post'])
    def apply(self, request, pk=None):
        o = self._mine(pk)
        if o.status != 'ready': raise DomainError('This file is already applied — upload it again to import changes', code='INVALID_TRANSITION', status=409)
        books_from = None
        if o.kind == 'masters':
            try: books_from = date.fromisoformat(str(request.data.get('booksFrom') or ''))
            except ValueError: raise DomainError('Enter “Books beginning from” as shown in Tally', field_errors={'booksFrom': ['Required']})
        elif not o.summary.get('ready'): raise DomainError('No voucher is ready to post — import the masters first', code='NOTHING_TO_POST', status=409)
        n = len(o.data)
        if o.kind == 'vouchers' and n > ti.INLINE_LIMIT:
            from .tasks import apply_tally_import
            o.status = 'applying'; o.save(update_fields=['status'])
            apply_tally_import.delay(str(o.pk), request.user.pk, None)
            return Response(self.out(o), status=202)
        o = ti.run(o.pk, request.user.pk, books_from)
        if o.status == 'failed': raise DomainError(o.result.get('error') or 'Import failed', code='IMPORT_FAILED', status=422)
        return Response(self.out(o, True))
