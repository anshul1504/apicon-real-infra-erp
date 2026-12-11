"""Recipient-only in-app QC/Snag notices, re-authorised against their current source scope."""
from django.db.models import Q
from rest_framework.decorators import api_view
from rest_framework.response import Response
from iam.authz import Authz


@api_view(['GET'])
def listing(request):
    return Response({'items':alerts_for(request.user),'nextCursor':None})


def alerts_for(user):
    """QC escalations + snag notices addressed to this user that they can still open (also feeds notify.sweep)."""
    from quality.models import EscalationNotice,Inspection
    from snags.models import SnagNotice,Snag
    class R: pass
    request=R();request.user=user
    authz=Authz(request.user);items=[]
    inspections=Inspection.objects.filter(org=request.user.org).filter(authz.scope_q('qc_inspection','view'))
    for n in EscalationNotice.objects.filter(org=request.user.org,recipient=request.user,acknowledged_at__isnull=True,inspection__in=inspections).select_related('inspection').order_by('-queued_at')[:20]:
        if not authz.can('qc_escalation','view',n).allowed:continue
        items.append({'id':str(n.pk),'documentNo':n.document_no,'title':'Inspection escalation',
            'note':f'{n.inspection.document_no} · {n.trigger} · stage {n.stage}',
            'link':'/quality/escalations','createdAt':n.queued_at,'deliveryState':n.delivery_state})
    snags=Snag.objects.filter(org=request.user.org).filter(authz.scope_q('quality_snag','view')).exclude(status__in=['draft','closed','waived'])
    notices=SnagNotice.objects.filter(recipient=request.user,snag__in=snags).filter(Q(trigger__in=['critical_failure','overdue'])|Q(trigger='assignment',snag__acknowledged_at__isnull=True)).select_related('snag').order_by('-queued_at')[:20]
    for n in notices:
        if n.cycle!=n.snag.assignment_cycle:continue
        items.append({'id':str(n.pk),'documentNo':n.snag.document_no,'title':'Snag '+n.trigger.replace('_',' '),
            'note':n.snag.summary,'link':f'/quality/snags/{n.snag_id}','createdAt':n.queued_at,'deliveryState':n.delivery_state})
    items.sort(key=lambda x:x['createdAt'],reverse=True)
    return items[:20]
