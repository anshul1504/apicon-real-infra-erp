"""QC-01–04 versioned questions, exact-response evidence and deduplicated escalations."""
import uuid
from django.conf import settings
from django.db import models
from core.models import Envelope

class ChecklistTemplate(Envelope):
    DOC_TYPE='QCT';RESOURCE='qc_template'
    title=models.CharField(max_length=200)
    revision=models.PositiveIntegerField(default=0)
    items=models.JSONField(default=list)
    escalation_stages=models.JSONField(default=list)
    approved_at=models.DateTimeField(null=True,blank=True)

class Inspection(Envelope):
    DOC_TYPE='QCI';RESOURCE='qc_inspection'
    template=models.ForeignKey(ChecklistTemplate,on_delete=models.PROTECT)
    template_snapshot=models.JSONField(default=dict)
    wbs=models.ForeignKey('projects.WbsNode',on_delete=models.PROTECT,null=True,blank=True)
    wo=models.ForeignKey('contracts.WorkOrder',on_delete=models.PROTECT,null=True,blank=True)
    activity_key=models.CharField(max_length=80,blank=True)
    location=models.CharField(max_length=300)
    inspected_on=models.DateField()
    revision=models.PositiveIntegerField(default=0)
    responses=models.JSONField(default=list)
    remarks=models.TextField(blank=True)
    snapshot=models.JSONField(default=dict)
    blocking=models.BooleanField(default=False)
    passed=models.BooleanField(null=True)
    submitted_at=models.DateTimeField(null=True,blank=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    client_draft_id=models.UUIDField(default=uuid.uuid4)
    create_payload=models.JSONField(default=dict)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['org','created_by','client_draft_id'],name='unique_qc_client_draft')]

class InspectionRevision(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    inspection=models.ForeignKey(Inspection,on_delete=models.PROTECT,related_name='revisions')
    revision=models.PositiveIntegerField()
    snapshot=models.JSONField(default=dict)
    submitted_at=models.DateTimeField()
    submitted_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    reviewed_at=models.DateTimeField(null=True,blank=True)
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    decision=models.CharField(max_length=20,blank=True)
    review_note=models.TextField(blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['inspection','revision'],name='unique_inspection_revision')]

class InspectionWaiver(Envelope):
    DOC_TYPE='QIW';RESOURCE='qc_waiver'
    inspection=models.ForeignKey(Inspection,on_delete=models.PROTECT,related_name='waivers')
    inspection_revision=models.PositiveIntegerField()
    reason=models.TextField()
    approved_at=models.DateTimeField(null=True,blank=True)
    approved_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')

class EscalationNotice(Envelope):
    DOC_TYPE='QCE';RESOURCE='qc_escalation'
    inspection=models.ForeignKey(Inspection,on_delete=models.PROTECT,related_name='escalations')
    inspection_revision=models.PositiveIntegerField()
    trigger=models.CharField(max_length=30)
    stage=models.PositiveIntegerField()
    recipient=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    recipient_snapshot=models.JSONField(default=dict)
    queued_at=models.DateTimeField()
    acknowledged_at=models.DateTimeField(null=True,blank=True)
    acknowledged_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    delivery_state=models.CharField(max_length=30,default='queued_internal')
    source_event_id=models.CharField(max_length=120,unique=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['inspection','inspection_revision','trigger','stage'],name='unique_qc_escalation_threshold')]
