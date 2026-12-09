"""Bridge QA completion holds; no unrelated project or work-order records are included."""
from django.db.models import Q
from core.services import DomainError
from .models import QualityRecord


def records(project,wbs=None,wo=None):
    q=QualityRecord.objects.filter(project=project)
    if wo is not None:
        ids=wo.lines.values_list('wbs_id',flat=True)
        q=q.filter(Q(wo=wo)|Q(wo__isnull=True,wbs_id__in=ids))
    elif wbs is not None:q=q.filter(wbs=wbs)
    # A draft correction cannot erase a signed result or hold.
    superseded=QualityRecord.objects.filter(project=project,status__in=['approved','posted','closed'],supersedes__isnull=False).values('supersedes_id')
    return q.exclude(pk__in=superseded)


def require_completion(project,wbs=None,wo=None):
    q=records(project,wbs,wo)
    holds=list(q.filter(Q(kind='ncr')&~Q(status='closed')|Q(kind='cube')&~Q(status='approved',result='passed')|Q(kind__in=['pile','bearing'],status='approved',result='failed')).values_list('document_no',flat=True))
    if holds:raise DomainError('Bridge QA completion holds: '+', '.join(sorted(holds)),code='BRIDGE_QUALITY_HOLD',status=409)


def evidence_snapshot(project,wbs=None,wo=None):
    return [{'type':'bridge_quality','id':str(r.pk),'documentNo':r.document_no,'revision':r.revision,'version':r.version,'kind':r.kind,'result':r.result,'status':r.status,'criteria':r.criteria_snapshot,'evidence':r.evidence,'closure':r.closure} for r in records(project,wbs,wo).filter(status__in=['approved','posted','closed']).order_by('pk')]
