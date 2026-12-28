from decimal import Decimal
from django.http import Http404
from rest_framework import serializers,viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from iam.models import User
from iam.authz import Authz
from workflow import engine
from .models import MaterialRequest,MaterialRequestLine,MaterialIssue,MaterialReturn,StockLot
from .receipt_api import q
from .stock_api import lot_row
from . import issues as svc


class ReserveIn(serializers.Serializer):
    requestLineId=serializers.PrimaryKeyRelatedField(queryset=MaterialRequestLine.objects.select_related('request__project'),source='request_line')
    lotId=serializers.PrimaryKeyRelatedField(queryset=StockLot.objects.select_related('bin'),source='lot')
    qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
    recipientId=serializers.PrimaryKeyRelatedField(queryset=User.objects.all(),source='recipient')
    expectedVersion=serializers.IntegerField(source='expected_version',min_value=1)


class ReturnIn(serializers.Serializer):
    qty=serializers.DecimalField(max_digits=18,decimal_places=3,min_value=Decimal('.001'))
    condition=serializers.ChoiceField(choices=['accepted','quarantine','rejected'])
    reason=serializers.CharField(max_length=500)
    expectedVersion=serializers.IntegerField(source='expected_version',min_value=1)


def issue_row(obj,authz):
    acts=[]
    if obj.status=='reserved':
        if obj.recipient_id==authz.user.pk and obj.created_by_id!=authz.user.pk and authz.can(obj.RESOURCE,'receive',obj).allowed:acts.append('confirm')
        if authz.can(obj.RESOURCE,'submit',obj).allowed:acts.append('cancel')
    if obj.status=='posted' and authz.can(obj.RESOURCE,'return',obj).allowed:acts.append('return')
    return {'id':str(obj.pk),'documentNo':obj.document_no,'version':obj.version,'status':obj.status,'item':obj.lot.item.name,'entityId':str(obj.entity_id),'projectId':str(obj.project_id) if getattr(obj,'project_id',None) else None,'issuedAt':getattr(obj,'created_at',None),
        'lotId':str(obj.lot_id),'lotNo':obj.lot.document_no,'qty':q(obj.qty),'uom':obj.lot.uom.code,'recipient':obj.recipient.get_full_name() or obj.recipient.username,
        'requestNo':obj.request_line.request.document_no,'wbs':obj.request_line.wbs.code,'unitCost':q(obj.unit_cost),
        'consumptionQty':q(sum((e.qty for e in obj.consumption.all()),Decimal('0'))),
        'consumptionValue':q(sum((e.amount for e in obj.consumption.all()),Decimal('0'))),'permittedTransitions':acts,'permissions':{},
        'returns':[return_row(r,authz) for r in obj.returns.all()]}


def return_row(obj,authz):
    acts=['approve','reject'] if obj.status=='in_review' and engine.eligible_task(obj,authz.user,authz)[0] else []
    return {'id':str(obj.pk),'documentNo':obj.document_no,'version':obj.version,'status':obj.status,'issueId':str(obj.issue_id),
        'qty':q(obj.qty),'condition':obj.condition,'reason':obj.reason,'inspectionNote':obj.inspection_note,
        'permittedTransitions':acts,'permissions':{},'approvals':engine.history(obj)}


class IssueViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='material_issue'
    def qs(self):return MaterialIssue.objects.select_related('lot__item','lot__uom','recipient','request_line__request','request_line__wbs')
    def _get(self,pk):return self.get_object_or_404(self.qs(),pk)
    def list(self,request):return Response({'items':[issue_row(o,self.authz) for o in self.scope_filter(self.qs()).order_by('-created_at')[:200]],'nextCursor':None})
    @action(detail=False,methods=['get'],url_path='returnable')
    def returnable(self,request):
        """Non-consumable (returnable) material issued to site and not yet back: who holds it and for how many days."""
        from django.utils import timezone
        today=timezone.localdate(); out=[]
        qs=(self.scope_filter(self.qs().filter(status='posted',request_line__usage='non_consumable'))
            .select_related('request_line__request__site','request_line__request__project').prefetch_related('returns').order_by('created_at'))
        for o in qs[:1000]:
            back=sum((r.qty for r in o.returns.all() if r.status=='posted'),Decimal('0'))
            pending=sum((r.qty for r in o.returns.all() if r.status=='in_review'),Decimal('0'))
            out_qty=o.qty-back
            if out_qty<=0:continue
            mr=o.request_line.request; since=timezone.localdate(o.updated_at) if o.updated_at else today
            out.append({'id':str(o.pk),'documentNo':o.document_no,'item':o.lot.item.name,'itemCode':o.lot.item.code,'spec':o.request_line.spec,'uom':o.lot.uom.code,
                        'issued':q(o.qty),'returned':q(back),'returnInReview':q(pending),'outstanding':q(out_qty),
                        'holder':o.recipient.get_full_name() or o.recipient.username,'requestNo':mr.document_no,'requestId':str(mr.pk),
                        'project':mr.project.code,'site':mr.site.name if mr.site_id else '','since':since,'days':(today-since).days,
                        'value':q(out_qty*o.unit_cost)})
        return Response({'items':out,'count':len(out),'overdue':sum(1 for x in out if x['days']>30)})
    def retrieve(self,request,pk=None):return Response(issue_row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=ReserveIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;mr=d['request_line'].request
        if not self.authz.can(self.resource,'create_draft',mr).allowed or not self.authz.can(self.resource,'view',d['lot']).allowed:raise Http404
        return Response(issue_row(svc.reserve(request.user,**d),self.authz),status=201)
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        class T(serializers.Serializer):
            action=serializers.ChoiceField(choices=['confirm','cancel'])
            expectedVersion=serializers.IntegerField(min_value=1)
            note=serializers.CharField(required=False,allow_blank=True,max_length=1000)
        s=T(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;o=self._get(pk)
        o=svc.confirm(request.user,o,d['expectedVersion'],self.authz) if d['action']=='confirm' else svc.cancel(request.user,o,d['expectedVersion'],d.get('note',''),self.authz)
        return Response(issue_row(o,self.authz))
    @action(detail=True,methods=['post'],url_path='returns')
    @idempotent
    def returns_create(self,request,pk=None):
        s=ReturnIn(data=request.data);s.is_valid(raise_exception=True)
        return Response(return_row(svc.return_create(request.user,issue=self._get(pk),authz=self.authz,**s.validated_data),self.authz),status=201)
    @action(detail=False,methods=['get'])
    def sources(self,request):
        mrs=MaterialRequest.objects.filter(status='approved').filter(self.authz.scope_q(self.resource,'create_draft'))
        lots=StockLot.objects.filter(self.authz.scope_q(self.resource,'view')).select_related('item','uom','bin__warehouse')
        projects=set(mrs.values_list('project_id',flat=True))
        recipients=[]
        for u in User.objects.filter(org=request.user.org,is_active=True):
            allowed=[str(p) for p in projects if Authz(u).check(self.resource,'receive',entity_id=MaterialRequest.objects.filter(project_id=p).first().entity_id,project_id=p).allowed]
            if allowed:recipients.append({'id':str(u.pk),'name':u.get_full_name() or u.username,'projects':allowed})
        return Response({'requests':[{'id':str(m.pk),'version':m.version,'documentNo':m.document_no,'projectId':str(m.project_id),
            'lines':[{'id':str(l.pk),'itemId':str(l.item_id),'item':l.item.name,'wbs':l.wbs.code,'remaining':q(l.approved_qty-l.reserved_qty-l.issued_qty)} for l in m.lines.all()]} for m in mrs],
            'lots':[lot_row(l) for l in lots if svc.available(l)>0],'recipients':recipients})


class ReturnViewSet(ScopedViewSetMixin,viewsets.GenericViewSet):
    resource='material_issue'
    def _get(self,pk):return self.get_object_or_404(MaterialReturn.objects.select_related('issue__lot__bin'),pk)
    def retrieve(self,request,pk=None):return Response(return_row(self._get(pk),self.authz))
    def list(self,request):return Response({'items':[return_row(o,self.authz) for o in self.scope_filter(MaterialReturn.objects.all())[:200]],'nextCursor':None})
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        class T(serializers.Serializer):
            action=serializers.ChoiceField(choices=['approve','reject'])
            expectedVersion=serializers.IntegerField(min_value=1)
            note=serializers.CharField(max_length=1000)
        s=T(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        return Response(return_row(svc.return_decide(request.user,self._get(pk),d['action'],d['expectedVersion'],d['note'],self.authz),self.authz))
