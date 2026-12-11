"""AC-06 / ⭐ TDS working-paper snapshots: prepared by the tax team (accountant), reviewed and approved by the finance checker.
Unresolved rows stay in the paper; approving a paper that does not reconcile needs an explicit reviewer note."""
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from assets.services import need, stamp, flow
from core.services import DomainError, audit, business_date, check_version, next_document_no
from .services import bad, month_bounds
from . import tax


def _data(kind, entity, month):
    d = tax.gst(entity, month) if kind == 'gst' else tax.tds(entity, month)
    return json.loads(json.dumps(d, cls=DjangoJSONEncoder))


@transaction.atomic
def paper_create(user, authz, entity, kind, month):
    from .report_models import TaxWorkingPaper
    if kind not in ('gst', 'tds'): raise bad('Choose GST or TDS', 'kind')
    start, end = month_bounds(month)
    if start > business_date(): raise bad('Choose a month up to the current one', 'month')
    o = TaxWorkingPaper(org_id=entity.org_id, entity=entity, kind=kind, period_start=start, period_end=end, created_by=user, updated_by=user)
    need(authz, o, 'create_draft')
    o.data, o.generated_at = _data(kind, entity, start), timezone.now()
    o.document_no = next_document_no(entity, TaxWorkingPaper.DOC_TYPE, end)
    o.save()
    audit('tax_working.create', o, actor=user)
    return o


@transaction.atomic
def paper_transition(user, authz, o, version, action, note=''):
    from .report_models import TaxWorkingPaper
    o = TaxWorkingPaper.objects.select_for_update().select_related('entity').get(pk=o.pk)
    check_version(o, version)
    o.updated_by = user
    if action == 'refresh':
        need(authz, o, 'edit_draft')
        if o.status not in ('draft', 'returned'): raise DomainError('An approved paper is frozen — prepare a new one', code='INVALID_TRANSITION', status=409)
        o.data, o.generated_at = _data(o.kind, o.entity, o.period_start), timezone.now()
        return stamp(o, user, 'refresh')

    def approve(x):
        if TaxWorkingPaper.objects.filter(entity_id=x.entity_id, kind=x.kind, period_start=x.period_start, status='approved').exclude(pk=x.pk).exists():
            raise DomainError('This month already has an approved working paper', code='DUPLICATE', status=409)
        if not x.data.get('reconciled') and not (note or '').strip():
            raise DomainError('The paper does not reconcile to the ledger — record the reviewer note explaining the open items', code='RECONCILIATION_NOTE_REQUIRED', status=409,
                              field_errors={'note': ['Required']})
        x.review_note = (note or '')[:1000]
    return flow(user, authz, o, action, note, on_approve=approve)
