"""Approved engineering criteria and frozen bridge QA field/laboratory records."""
from django.conf import settings
from django.db import models
from core.models import Envelope

KINDS=('pour','cube','pile','bearing','ncr')
PLAN_KINDS=('concrete','pile','bearing')

class TestPlan(Envelope):
    DOC_TYPE='BQP';RESOURCE='bridge_quality_plan'
    title=models.CharField(max_length=200)
    kind=models.CharField(max_length=20)
    specification=models.CharField(max_length=500)
    criteria=models.JSONField(default=list)
    configuration=models.JSONField(default=dict)
    revision=models.PositiveIntegerField(default=0)
    revision_reason=models.TextField(blank=True)
    signed_at=models.DateTimeField(null=True,blank=True)
    signed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')

class QualityRecord(Envelope):
    DOC_TYPE='BQR';RESOURCE='bridge_quality_record'
    kind=models.CharField(max_length=20)
    title=models.CharField(max_length=200)
    reference=models.CharField(max_length=200,blank=True)
    location=models.CharField(max_length=250)
    wbs=models.ForeignKey('projects.WbsNode',on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    wo=models.ForeignKey('contracts.WorkOrder',on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    element=models.ForeignKey('projects.StructureElement',on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    drawing=models.ForeignKey('projects.DrawingRevision',on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    stage=models.ForeignKey('projects.StageRecord',on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    plan=models.ForeignKey(TestPlan,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    source=models.ForeignKey('self',on_delete=models.PROTECT,null=True,blank=True,related_name='followups')
    on=models.DateField()
    due_on=models.DateField(null=True,blank=True)
    age_days=models.PositiveIntegerField(null=True,blank=True)
    data=models.JSONField(default=dict)
    criteria_snapshot=models.JSONField(default=dict)
    evidence=models.JSONField(default=list)
    result=models.CharField(max_length=12,default='pending')
    revision=models.PositiveIntegerField(default=0)
    revision_reason=models.TextField(blank=True)
    signed_at=models.DateTimeField(null=True,blank=True)
    signed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True,related_name='+')
    actual_on=models.DateField(null=True,blank=True)
    actual_volume=models.DecimalField(max_digits=15,decimal_places=3,null=True,blank=True)
    batch_reference=models.CharField(max_length=200,blank=True)
    closure=models.JSONField(default=dict)

    class Meta(Envelope.Meta):
        constraints=[models.UniqueConstraint(fields=['source','kind','age_days'],condition=models.Q(kind='cube',supersedes__isnull=True),name='bridge_one_cube_schedule_age'),models.UniqueConstraint(fields=['source','kind'],condition=models.Q(kind='ncr',supersedes__isnull=True),name='bridge_one_source_ncr')]
