"""Project/WBS/WO completion gates shared with WCC and activity actual completion."""
from django.db.models import Q
from core.services import DomainError
from .models import Snag


def scoped(project,wbs=None,wo=None):
    qs=Snag.objects.filter(project=project)
    if wo is not None:
        from contracts.models import WorkOrder
        order=wo if hasattr(wo,'lines') else WorkOrder.objects.get(pk=wo)
        ids=order.lines.values_list('wbs_id',flat=True)
        qs=qs.filter(Q(wo_id=order.pk)|Q(wo__isnull=True,wbs_id__in=ids)|Q(wo__isnull=True,wbs__isnull=True))
    elif wbs is not None:
        qs=qs.filter(Q(wbs_id=getattr(wbs,'pk',wbs))|Q(wbs__isnull=True,wo__isnull=True))
    return qs


def require_completion(project,wbs=None,wo=None):
    blocked=scoped(project,wbs,wo).filter(blocking=True).exclude(status__in=['draft','closed','waived'])
    if blocked.exists():
        raise DomainError('Blocking quality snags require independently verified closure or an approved waiver',code='BLOCKING_SNAGS',field_errors={'snags':[f'{s.document_no}: {s.summary}' for s in blocked.order_by('document_no')]},status=409)


def evidence_snapshot(project,wbs=None,wo=None):
    return [{'type':'quality_snag','id':str(s.pk),'documentNo':s.document_no,'version':s.version,'status':s.status,'blocking':s.blocking,
             'sourceId':str(s.source_id) if s.source_id else None,'evidence':s.initial_evidence,'fixEvidence':s.fix_evidence,
             'waivers':[{'id':str(v.pk),'version':v.version,'approvedAt':v.approved_at.isoformat() if v.approved_at else None,'approvedBy':str(v.approved_by_id) if v.approved_by_id else None} for v in s.waivers.filter(status='approved').order_by('document_no')]}
            for s in scoped(project,wbs,wo).exclude(status='draft').order_by('document_no','id')]
