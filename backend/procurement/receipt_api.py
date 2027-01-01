from decimal import Decimal
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from core.api.scoped import ScopedViewSetMixin
from core.api.idempotency import idempotent
from core.models import Project
from core.services import check_version
from masters.models import Bin, Item
from workflow import engine
from .models import GateEntry, GoodsReceipt, PurchaseOrder, PurchaseOrderSchedule, ReceiptPolicy
from . import receipts as svc


def q(v): return f'{Decimal(v).normalize():f}'


class GateIn(serializers.Serializer):
    poId = serializers.PrimaryKeyRelatedField(queryset=PurchaseOrder.objects.all(), source='po')
    vehicle = serializers.CharField(max_length=40)
    challanNo = serializers.CharField(max_length=80, source='challan_no')
    challanDate = serializers.DateField(source='challan_date')
    driverName = serializers.CharField(max_length=80, source='driver_name', required=False, allow_blank=True)
    driverPhone = serializers.RegexField(r'^[0-9+ -]{0,20}$', max_length=20, source='driver_phone', required=False, allow_blank=True)


class ReceiptLineIn(serializers.Serializer):
    scheduleId = serializers.PrimaryKeyRelatedField(queryset=PurchaseOrderSchedule.objects.select_related('line__uom'), source='schedule', allow_null=True)
    itemId = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all(), source='item')
    binId = serializers.PrimaryKeyRelatedField(queryset=Bin.objects.select_related('warehouse'), source='bin')
    qty = serializers.DecimalField(max_digits=18, decimal_places=3, min_value=Decimal('.001'))
    batch = serializers.CharField(max_length=100)
    heat = serializers.CharField(max_length=100, required=False, allow_blank=True)


class ReceiptIn(serializers.Serializer):
    gateId = serializers.PrimaryKeyRelatedField(queryset=GateEntry.objects.all(), source='gate')
    lines = ReceiptLineIn(many=True, allow_empty=False)
    partialReason = serializers.CharField(source='partial_reason', required=False, allow_blank=True, max_length=500)
    exceptionReason = serializers.CharField(source='exception_reason', required=False, allow_blank=True, max_length=500)


class FromPoIn(serializers.Serializer):
    poId = serializers.PrimaryKeyRelatedField(queryset=PurchaseOrder.objects.all(), source='po')
    vehicle = serializers.CharField(max_length=40)
    challanNo = serializers.CharField(max_length=80, source='challan_no')
    challanDate = serializers.DateField(source='challan_date')
    driverName = serializers.CharField(max_length=80, source='driver_name', required=False, allow_blank=True)
    driverPhone = serializers.RegexField(r'^[0-9+ -]{0,20}$', max_length=20, source='driver_phone', required=False, allow_blank=True)
    lines = ReceiptLineIn(many=True, allow_empty=False)
    partialReason = serializers.CharField(source='partial_reason', required=False, allow_blank=True, max_length=500)
    exceptionReason = serializers.CharField(source='exception_reason', required=False, allow_blank=True, max_length=500)


def _who(u):
    return (u.get_full_name() or u.username) if u else ''


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=['submit','approve','return','reject','cancel','delete','redo'])
    expectedVersion = serializers.IntegerField(min_value=1)
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


def gate_row(g, authz):
    photos = svc.evidence(g)
    return {'id':str(g.pk), 'documentNo':g.document_no, 'status':g.status, 'version':g.version,
            'entityId':str(g.entity_id), 'projectId':str(g.project_id), 'poId':str(g.po_id), 'poNo':g.po.document_no,
            'vendor':g.po.vendor.legal_name, 'vehicle':g.vehicle, 'driverName':g.driver_name, 'driverPhone':g.driver_phone, 'challanNo':g.challan_no, 'challanDate':g.challan_date.isoformat(),
            'photos':[{'id':str(f.pk),'filename':f.filename} for f in photos],
            'receiptId':str(g.receipt.pk) if hasattr(g,'receipt') else None,
            'permissions':{'edit':authz.can(g.RESOURCE,'edit_draft',g).allowed and g.status=='draft'}, 'permittedTransitions':[]}


def _process(r):
    """Whole purchase trail for the GRN page: request(s) → PO → arrival → GRN → quality checks."""
    from .models import MaterialRequest, QualityInspection
    p=r.gate.po
    mrs=MaterialRequest.objects.filter(lines__indent_allocations__line__rfq_lines__award_lines__po_lines__po=p).distinct()
    qcs=QualityInspection.objects.filter(lot__receipt_line__receipt=r).select_related('lot__item').order_by('created_at')
    return {'requests':[{'id':str(m.pk),'documentNo':m.document_no or 'MR','by':(m.created_by.get_full_name() or m.created_by.username) if m.created_by_id else ''} for m in mrs.select_related('created_by')],
            'po':{'id':str(p.pk),'documentNo':p.document_no},'gate':{'id':str(r.gate_id),'documentNo':r.gate.document_no},
            'qc':[{'id':str(x.pk),'documentNo':x.document_no,'status':x.status,'item':x.lot.item.name,'batch':x.lot.batch,'qty':q(x.sampled_qty),
                   'decision':('accept' if x.accepted_qty==x.sampled_qty else 'reject' if x.rejected_qty==x.sampled_qty else 'hold' if x.held_qty==x.sampled_qty else 'split') if x.status=='posted' else None} for x in qcs]}


def receipt_row(r, authz):
    acts = []
    if r.status in ('draft','returned') and authz.can(r.RESOURCE,'submit',r).allowed: acts += ['submit','cancel']
    elif r.status=='draft' and r.created_by_id==authz.user.pk: acts += ['submit']
    if r.status=='in_review' and engine.eligible_task(r,authz.user,authz)[0]: acts += ['approve','return','reject']
    if svc.can_redo(authz,r): acts += ['redo']
    if r.status in ('draft','returned','in_review','rejected') and authz.roles() & {'SUPER_ADMIN','MANAGEMENT_VIEWER'}: acts += ['delete']
    return {'id':str(r.pk), 'documentNo':r.document_no, 'status':r.status, 'version':r.version, 'entityId':str(r.entity_id),
            'createdAt':r.created_at.isoformat(), 'createdBy':_who(r.created_by),
            'gate':gate_row(r.gate,authz), 'partialReason':r.partial_reason, 'exceptionReason':r.exception_reason,
            'flags':svc.flags(r) if r.status!='posted' else r.flags, 'tolerancePct':q(r.tolerance_pct),
            'permissions':{'edit':r.status in ('draft','returned') and authz.can(r.RESOURCE,'edit_draft',r).allowed},
            'permittedTransitions':acts, 'approvals':engine.history(r), 'process':_process(r),
            'lines':[{'id':str(l.pk),'item':l.item.name,'code':l.item.code,'uom':l.uom.code,'qty':q(l.qty),'batch':l.batch,'heat':l.heat,
                      'bin':l.bin.code, 'spec':l.spec_snapshot,'scheduleDate':l.schedule.due_date.isoformat() if l.schedule_id else None,
                      'poQty':q(l.schedule.line.qty) if l.schedule_id else None,'poUom':l.schedule.line.uom.code if l.schedule_id else '',
                      'receivedBefore':q(l.schedule.line.received_qty) if l.schedule_id else None,
                      'lotId':str(l.lot.pk) if hasattr(l,'lot') else None} for l in r.lines.select_related('item','uom','bin','schedule__line__uom')],
            'po':{'id':str(r.gate.po_id),'documentNo':r.gate.po.document_no,'qcRequired':r.gate.po.qc_required,
                  'site':r.gate.po.site.name if r.gate.po.site_id else ''},
            'arrivedAt':r.gate.created_at.isoformat(),
            'documents':[{'id':str(f.pk),'filename':f.filename,'contentType':f.content_type,'docType':f.doc_type,'on':on,
                          'at':f.created_at.isoformat()} for on,doc in (('Gate entry',r.gate),('GRN',r)) for f in svc.evidence(doc).order_by('created_at')]}


class GateViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource = 'gate_entry'
    def _get(self,pk):return self.get_object_or_404(GateEntry.objects.select_related('po__vendor'),pk)
    def list(self,request):
        return Response({'items':[gate_row(g,self.authz) for g in self.scope_filter(GateEntry.objects.select_related('po__vendor')).order_by('-created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):
        g=self._get(pk);row=gate_row(g,self.authz);r=getattr(g,'receipt',None)
        row.update({'createdAt':g.created_at.isoformat(),'createdBy':_who(g.created_by),'site':g.site.name if g.site_id else '',
                    'project':g.project.code if g.project_id else '',
                    'receipt':{'id':str(r.pk),'documentNo':r.document_no,'status':r.status,'files':svc.evidence(r).count(),
                               'lines':[{'item':l.item.name,'qty':q(l.qty),'uom':l.uom.code,'spec':l.spec_snapshot,'batch':l.batch}
                                        for l in r.lines.select_related('item','uom')]} if r else None})
        return Response(row)
    @idempotent
    def create(self,request):
        s=GateIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;p=d['po']
        if not self.authz.check(self.resource,'create_draft',entity_id=p.entity_id,project_id=p.project_id,site_id=p.site_id).allowed:raise Http404
        return Response(gate_row(svc.gate_create(request.user,**d),self.authz),status=201)
    @action(detail=True,methods=['get'],url_path='ocr-proposals')
    def ocr_proposals(self,request,pk=None):
        from .challan_ocr import propose
        return Response(propose(self._get(pk)))
    @action(detail=False,methods=['get'])
    def sources(self,request):
        qs=PurchaseOrder.objects.filter(status='released').filter(self.authz.scope_q(self.resource,'create_draft'))
        return Response({'items':[{'id':str(p.pk),'documentNo':p.document_no,'vendor':p.vendor.legal_name} for p in qs]})


class ReceiptViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource='goods_receipt'
    def _get(self,pk):return self.get_object_or_404(GoodsReceipt.objects.select_related('gate__po__vendor'),pk)
    def list(self,request):
        return Response({'items':[receipt_row(r,self.authz) for r in self.scope_filter(GoodsReceipt.objects.select_related('gate__po__vendor')).order_by('-created_at')[:200]],'nextCursor':None})
    def retrieve(self,request,pk=None):return Response(receipt_row(self._get(pk),self.authz))
    @idempotent
    def create(self,request):
        s=ReceiptIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;g=d['gate']
        if not self.authz.check(self.resource,'create_draft',entity_id=g.entity_id,project_id=g.project_id,site_id=g.site_id).allowed:raise Http404
        return Response(receipt_row(svc.create(request.user,require_photo=False,**d),self.authz),status=201)
    def partial_update(self,request,pk=None):
        from django.db import transaction
        with transaction.atomic():
            r=self._get(pk)
            # PO lock serialises receipt edits and posting.
            PurchaseOrder.objects.select_for_update().get(pk=r.gate.po_id)
            r=GoodsReceipt.objects.select_for_update().get(pk=r.pk)
            svc.require(self.authz,r,'edit_draft');check_version(r,request.data.get('expectedVersion'))
            if r.status not in ('draft','returned'):raise svc.DomainError('Receipt is not editable',status=409)
            for key,field in [('partialReason','partial_reason'),('exceptionReason','exception_reason')]:
                if key in request.data:
                    val=str(request.data[key]).strip()
                    if len(val)>500:raise svc.DomainError('Reason must be at most 500 characters')
                    setattr(r,field,val)
            svc.changed(r,request.user,'update')
        return Response(receipt_row(r,self.authz))
    @action(detail=True,methods=['post'])
    def transitions(self,request,pk=None):
        r=self._get(pk);s=TransitionIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
        r=svc.transition(request.user,r,d['action'],d['expectedVersion'],d.get('note',''),self.authz)
        return Response(receipt_row(r,self.authz))
    @action(detail=False,methods=['get'])
    def sources(self,request):
        gs=GateEntry.objects.filter(status='draft',receipt__isnull=True).filter(self.authz.scope_q(self.resource,'create_draft'))
        return Response({'gates':[gate_row(g,self.authz) for g in gs],
            'items':[{'id':str(i.pk),'name':i.name} for i in Item.objects.filter(org=request.user.org,is_active=True)]})
    def _pending_qs(self,request,act='create_draft'):
        qs=(PurchaseOrder.objects.filter(status='released').filter(self.authz.scope_q(self.resource,act))
            .select_related('vendor','created_by','released_by','site').prefetch_related('lines__item','lines__uom','lines__schedule'))
        if request.query_params.get('project'):qs=qs.filter(project_id=request.query_params['project'])
        return qs
    @action(detail=False,methods=['get'],url_path='pending-pos')
    def pending_pos(self,request):
        """Released POs still awaiting material: what the store should expect, who raised it and when it is due."""
        from django.utils import timezone
        today=timezone.localdate();out=[]
        for p in self._pending_qs(request,'view').order_by('released_at'):
            lines=[l for l in p.lines.all() if l.outstanding>0]
            if not lines:continue
            left=[l for l in lines if svc.awaiting(l)>0]
            open_grn=GoodsReceipt.objects.filter(gate__po=p,status__in=svc.OPEN_GRN).order_by('-created_at').first()
            dues=[s.due_date for l in lines for s in l.schedule.all()]
            due=min(dues) if dues else None
            out.append({'id':str(p.pk),'documentNo':p.document_no,'vendor':p.vendor.legal_name,'raisedBy':_who(p.created_by),
                        'releasedBy':_who(p.released_by),'releasedAt':p.released_at.isoformat() if p.released_at else None,
                        'expected':due.isoformat() if due else None,'daysLeft':(due-today).days if due else None,
                        'acknowledged':bool(p.acknowledged_at),
                        'dispatch':(lambda x:{'vehicleNo':x.vehicle_no,'driverName':x.driver_name,'driverPhone':x.driver_phone,'eta':x.eta.isoformat() if x.eta else None,'at':x.created_at.isoformat()} if x else None)(p.vendor_dispatches.first()),
                        'needsGrn':bool(left),'openGrn':{'id':str(open_grn.pk),'documentNo':open_grn.document_no,'status':open_grn.status,'version':open_grn.version,
                                   'canRedo':svc.can_redo(self.authz,open_grn)} if open_grn else None,
                        'canReceive':bool(left) and self.authz.check(self.resource,'create_draft',entity_id=p.entity_id,project_id=p.project_id,site_id=p.site_id).allowed,'site':p.site.name if p.site_id else '',
                        'items':[{'item':l.item.name,'spec':l.spec,'pending':q(l.outstanding),'uom':l.uom.code} for l in lines]})
        allq=PurchaseOrder.objects.filter(self.authz.scope_q(self.resource,'view'))
        if request.query_params.get('project'):allq=allq.filter(project_id=request.query_params['project'])
        summary={'raised':allq.exclude(status__in=['cancelled','rejected']).count(),
                 'released':allq.filter(status__in=['released','amending','closed']).count(),
                 'closed':allq.filter(status='closed').count(),
                 'toReceive':sum(1 for x in out if x['needsGrn']),'overdue':sum(1 for x in out if x['daysLeft'] is not None and x['daysLeft']<0),
                 'dueWeek':sum(1 for x in out if x['daysLeft'] is not None and 0<=x['daysLeft']<=7),
                 'accepted':sum(1 for x in out if x['acknowledged'])}
        return Response({'items':out,'summary':summary})
    @action(detail=False,methods=['get'],url_path='po-form')
    def po_form(self,request):
        """Everything the store keeper needs to count a PO delivery: lines with spec / grade, pending qty, schedules and bins."""
        p=self._pending_qs(request).filter(pk=request.query_params.get('po')).first() or (self._pending_qs(request,'view').filter(pk=request.query_params.get('po')).first() if self.authz.roles() & svc.REDO_ROLES else None)
        if not p:raise Http404
        bins=Bin.objects.filter(warehouse__project_id=p.project_id,warehouse__entity_id=p.entity_id,warehouse__status='active',is_active=True).select_related('warehouse')
        if p.site_id:
            from django.db.models import Q
            bins=bins.filter(Q(warehouse__site_id=p.site_id)|Q(warehouse__site__isnull=True))
        lines=[]
        for l in sorted(p.lines.all(),key=lambda x:x.line_no):
            sch=list(l.schedule.all())
            lines.append({'lineNo':l.line_no,'itemId':str(l.item_id),'itemCode':l.item.code,'item':l.item.name,'spec':l.spec,'uom':l.uom.code,
                          'ordered':q(l.released_qty),'received':q(l.received_qty),'pending':q(svc.awaiting(l)),
                          'scheduleId':str(sch[0].pk) if sch else None,'due':sch[0].due_date.isoformat() if sch else None,
                          'schedules':[{'id':str(s.pk),'date':s.due_date.isoformat(),'qty':q(s.qty)} for s in sch]})
        from .dispatch import row as dispatch_row
        last=p.vendor_dispatches.first()
        return Response({'id':str(p.pk),'documentNo':p.document_no,'vendor':p.vendor.legal_name,'raisedBy':_who(p.created_by),
                         'site':p.site.name if p.site_id else '','lines':lines,'dispatch':dispatch_row(last) if last else None,
                         'bins':[{'id':str(b.pk),'name':f'{b.warehouse.code} / {b.code}'} for b in bins]})
    @idempotent
    @action(detail=False,methods=['post'],url_path='from-po')
    def from_po(self,request):
        s=FromPoIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data;p=d['po']
        sc=dict(entity_id=p.entity_id,project_id=p.project_id,site_id=p.site_id)
        if not (self.authz.check(self.resource,'create_draft',**sc).allowed
                or self.authz.roles() & svc.REDO_ROLES):raise Http404  # store checker / admin may re-make a GRN after returning one (not purchase)
        return Response(receipt_row(svc.create_from_po(request.user,**d),self.authz),status=201)
    @action(detail=True,methods=['get'],url_path='arrival-sources')
    def arrival_sources(self,request,pk=None):
        # pk here is a gate ID, still scoped with the receiving resource.
        g=self.get_object_or_404(GateEntry.objects.all(),pk)
        schedules=PurchaseOrderSchedule.objects.filter(line__po=g.po).select_related('line__item')
        bins=Bin.objects.filter(warehouse__project_id=g.project_id,warehouse__entity_id=g.entity_id,warehouse__status='active',is_active=True)
        if g.site_id:
            from django.db.models import Q
            bins=bins.filter(Q(warehouse__site_id=g.site_id)|Q(warehouse__site__isnull=True))
        return Response({'schedules':[{'id':str(s.pk),'itemId':str(s.line.item_id),'item':s.line.item.name,'date':s.due_date,'qty':q(s.qty),'spec':s.line.spec} for s in schedules],
                         'bins':[{'id':str(b.pk),'name':f'{b.warehouse.code} / {b.code}'} for b in bins]})


class ReceiptPolicyViewSet(ScopedViewSetMixin, viewsets.GenericViewSet):
    resource='receipt_policy'
    @action(detail=False,methods=['get','post'])
    def policy(self,request):
        from core.models import LegalEntity
        from django.db import transaction
        entity=LegalEntity.objects.filter(pk=request.query_params.get('entity'),org=request.user.org).first()
        if not entity or not self.authz.check(self.resource,'administer',entity_id=entity.pk).allowed:raise Http404
        with transaction.atomic():
            LegalEntity.objects.select_for_update().get(pk=entity.pk)
            obj,_=ReceiptPolicy.objects.get_or_create(entity=entity)
            if request.method=='POST':
                class PolicyIn(serializers.Serializer):
                    expectedVersion=serializers.IntegerField(min_value=1)
                    tolerancePct=serializers.DecimalField(max_digits=5,decimal_places=2,min_value=Decimal('0'),max_value=Decimal('100'))
                s=PolicyIn(data=request.data);s.is_valid(raise_exception=True)
                check_version(obj,s.validated_data['expectedVersion'])
                obj.tolerance_pct=s.validated_data['tolerancePct'];obj.version+=1;obj.save()
                svc.audit('receipt_policy.update',obj,actor=request.user,data={'tolerancePct':q(obj.tolerance_pct)})
                svc.emit('receipt_policy.changed',f'policy:{obj.pk}:{obj.version}',{'entityId':str(obj.pk)})
        return Response({'tolerancePct':q(obj.tolerance_pct),'version':obj.version})
