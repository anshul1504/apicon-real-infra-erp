"""Completion gates and stable evidence used by WCC / schedule / bridge completion."""
from django.db.models import Q
from core.services import DomainError
from .models import Inspection


def scoped(project,wbs=None,wo=None):
    q=Inspection.objects.filter(project=project).exclude(status='cancelled')
    if wo:
        ids=wo.lines.values_list('wbs_id',flat=True)
        q=q.filter(Q(wo=wo)|Q(wo__isnull=True,wbs_id__in=ids))
    elif wbs:q=q.filter(wbs=wbs)
    return q


def require_completion(project,wbs=None,wo=None):
    for i in scoped(project,wbs,wo).filter(blocking=True):
        if not i.waivers.filter(inspection_revision=i.revision,status='approved').exists():
            raise DomainError(f'{i.document_no}: mandatory quality failure requires passed reinspection or approved waiver',code='QC_COMPLETION_BLOCKED',field_errors={'inspectionId':[str(i.pk)]},status=409)


def evidence_snapshot(project,wbs=None,wo=None):
    rows=[]
    for i in scoped(project,wbs,wo).order_by('pk'):
        rows.append({'type':'quality_inspection','id':str(i.pk),'revision':i.revision,'status':i.status,'blocking':i.blocking,'passed':i.passed,
                     'reviewedBy':str(i.reviewed_by_id) if i.reviewed_by_id else None,'reviewedAt':i.reviewed_at.isoformat() if i.reviewed_at else None,
                     'evidence':i.snapshot,'waivers':list(i.waivers.filter(status='approved').order_by('pk').values_list('id',flat=True))})
    # UUID values are converted to strings before storing into WCC JSON.
    for r in rows:r['waivers']=[str(x) for x in r['waivers']]
    return rows
