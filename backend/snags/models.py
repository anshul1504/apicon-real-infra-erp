"""SN-01–03 project snag tickets, frozen evidence, assignment history and independent waivers."""
import uuid
from django.conf import settings
from django.db import models
from django.db.models import Q
from core.models import Envelope

SEVERITIES=['minor','major','critical']
CATEGORIES=['workmanship','safety','material','design','documentation','other']

class Snag(Envelope):
    DOC_TYPE='SNG'
    RESOURCE='quality_snag'
    client_draft_id=models.UUIDField(default=uuid.uuid4)
    create_payload=models.JSONField(default=dict)
    wbs=models.ForeignKey('projects.WbsNode',on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    wo=models.ForeignKey('contracts.WorkOrder',on_delete=models.PROTECT,null=True,blank=True,related_name='quality_snags')
    summary=models.CharField(max_length=300)
    description=models.TextField(blank=True)
    location=models.CharField(max_length=300)
    category=models.CharField(max_length=30,default='workmanship')
    severity=models.CharField(max_length=12,default='major')
    blocking=models.BooleanField(default=True)
    captured_at=models.DateTimeField()
    latitude=models.DecimalField(max_digits=9,decimal_places=6,null=True,blank=True)
    longitude=models.DecimalField(max_digits=9,decimal_places=6,null=True,blank=True)
    assignee=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    verifier=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    watchers=models.JSONField(default=list)
    due_at=models.DateTimeField(null=True,blank=True)
    original_due_at=models.DateTimeField(null=True,blank=True)
    assignment_cycle=models.PositiveIntegerField(default=0)
    escalation_stages=models.JSONField(default=list)
    acknowledged_at=models.DateTimeField(null=True,blank=True)
    resolution=models.TextField(blank=True)
    required_steps=models.TextField(blank=True)
    initial_evidence=models.JSONField(default=list)
    fix_evidence=models.JSONField(default=list)
    history=models.JSONField(default=list)
    submitted_at=models.DateTimeField(null=True,blank=True)
    ready_at=models.DateTimeField(null=True,blank=True)
    closed_at=models.DateTimeField(null=True,blank=True)
    closed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    source_key=models.CharField(max_length=180,blank=True)
    source_type=models.CharField(max_length=60,blank=True)
    source_id=models.UUIDField(null=True,blank=True)
    source_snapshot=models.JSONField(default=dict)

    class Meta(Envelope.Meta):
        constraints=[models.UniqueConstraint(fields=['project','created_by','client_draft_id'],name='unique_snag_client_draft'),
                     models.UniqueConstraint(fields=['source_key'],condition=~Q(source_key=''),name='unique_snag_inspection_item')]

class SnagWaiver(Envelope):
    DOC_TYPE='QSW'
    RESOURCE='quality_snag_waiver'
    snag=models.ForeignKey(Snag,on_delete=models.PROTECT,related_name='waivers')
    reason=models.TextField()
    risk_controls=models.TextField()
    approved_at=models.DateTimeField(null=True,blank=True)
    approved_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    evidence=models.JSONField(default=list)
    snag_version=models.PositiveIntegerField(default=1)
    snag_snapshot=models.JSONField(default=dict)

class SnagNotice(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    snag=models.ForeignKey(Snag,on_delete=models.PROTECT,related_name='notices')
    trigger=models.CharField(max_length=40)
    stage=models.PositiveSmallIntegerField(default=1)
    cycle=models.PositiveIntegerField(default=0)
    recipient=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='+')
    delivery_state=models.CharField(max_length=20,default='queued')
    source_event_id=models.CharField(max_length=240,unique=True)
    queued_at=models.DateTimeField(auto_now_add=True)
    delivered_at=models.DateTimeField(null=True,blank=True)
    error=models.CharField(max_length=1000,blank=True)

    class Meta:
        constraints=[models.UniqueConstraint(fields=['snag','trigger','stage','cycle','recipient'],name='one_snag_notice_threshold')]
