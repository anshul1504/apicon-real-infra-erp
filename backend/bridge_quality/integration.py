"""Explicit Bridge QA integration points; root mounts these without resetting configured routes/accounts."""
from .models import TestPlan,QualityRecord

OWNERS={'bridge_quality.testplan':(TestPlan,{'draft','returned','rejected'}),'bridge_quality.qualityrecord':(QualityRecord,{'draft','returned','rejected'})}
PATHS={'bridge_quality_plan':'/quality/test-plans/{}','bridge_quality_record':'/quality/bridge-records/{}'}
RESOURCES=['bridge_quality_plan','bridge_quality_record']
TEMPLATES={'BQP':('Engineering test-plan approval',['QA_LEAD']),'BQR':('Bridge inspection / laboratory review',['QA_LEAD']),'NCR':('Non-conformance corrective-action verification',['QA_LEAD'])}


def register(router):
    from .api import PlanViewSet,RecordViewSet
    router.register('bridge-quality-plans',PlanViewSet,basename='bridge-quality-plan')
    router.register('bridge-quality-records',RecordViewSet,basename='bridge-quality-record')


def extend_roles(roles):
    read=['list','view','export'];draft=read+['create_draft','edit_draft','submit']
    for code in ['QA_INSPECTOR','SITE_ENGINEER']:
        roles[code][4]['bridge_quality_record']=('project',draft+['execute'])
    roles['QA_INSPECTOR'][4]['bridge_quality_plan']=('project',draft)
    for r in RESOURCES:roles['QA_LEAD'][4][r]=('project',read+['approve'])
    for code in ['PROJECT_MANAGER','PMO_PLANNER','CONTRACTS_MAKER','MEASUREMENT_CHECKER']:
        for r in RESOURCES:roles[code][4].setdefault(r,('project',read))
    roles['SITE_ENGINEER'][4]['bridge_quality_plan']=('project',read)
    for code in ['MANAGEMENT_VIEWER','AUDITOR']:
        for r in RESOURCES:roles[code][4][r]=('entity',read)
    for code in ['QA_INSPECTOR','QA_LEAD']:
        roles[code][4].setdefault('drawing',('project',['list','view']))
        roles[code][4].setdefault('work_order',('project',['list','view']))


def sync():
    from django.db import transaction
    from core.models import Organisation
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    from workflow.models import ApprovalTemplate,ApprovalStage
    with transaction.atomic():
        for code,(_,_,_,_,grants) in ROLES.items():
            for resource,(scope,actions) in grants.items():
                if resource not in RESOURCES and not (code in ['QA_INSPECTOR','QA_LEAD'] and resource in ['drawing','work_order']):continue
                for action in actions:RoleGrant.objects.update_or_create(role_id=code,resource=resource,action=action,defaults={'scope':scope})
        for resource,action in RoleGrant.objects.filter(resource__in=RESOURCES).exclude(role_id='SUPER_ADMIN').values_list('resource','action').distinct():RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN',resource=resource,action=action,defaults={'scope':'entity'})
        for org in Organisation.objects.all():
            for dtype,(name,roles) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org,doc_type=dtype).exists():continue
                t=ApprovalTemplate.objects.create(org=org,doc_type=dtype,version=1,name=name)
                ApprovalStage.objects.create(template=t,sequence=1,name=name,roles=roles,sla_hours=24)
