"""Explicit Snag integration points; no credential or demo transaction resets."""
from .models import Snag,SnagWaiver
OWNERS={'snags.snag':(Snag,{'draft','open','assigned','in_progress'}),'snags.snagwaiver':(SnagWaiver,{'draft','returned','rejected'})}
PATHS={'quality_snag':'/quality/snags/{}','quality_snag_waiver':'/quality/snags/waivers/{}'}
RESOURCES={'quality_snag','quality_snag_waiver'}
TEMPLATES={'SNG':('Independent snag verification',['PROJECT_MANAGER','QA_LEAD'],'verify'),
           'QSW':('Quality snag waiver approval',['PROJECT_MANAGER','QA_LEAD'],'approve')}

def register(router):
    from .api import SnagViewSet,WaiverViewSet
    router.register('quality-snags',SnagViewSet,basename='quality-snag')
    router.register('quality-snag-waivers',WaiverViewSet,basename='quality-snag-waiver')

def extend_roles(roles):
    view=['list','view','export']
    for code in ['SITE_ENGINEER','LABOUR_SUPERVISOR','QA_INSPECTOR','QA_LEAD','PROJECT_MANAGER']:
        roles[code][4]['quality_snag']=('project',view+['create_draft','edit_draft','submit','work'])
        roles[code][4]['quality_snag_waiver']=('project',view+['create_draft','edit_draft','submit'])
    for code in ['PROJECT_MANAGER','QA_LEAD']:
        roles[code][4]['quality_snag'][1].extend(['assign','verify'])
        roles[code][4]['quality_snag_waiver'][1].append('approve')
    for code in ['PMO_PLANNER','MEASUREMENT_CHECKER','CONTRACTS_MAKER']:
        roles[code][4]['quality_snag']=('project',view)
        roles[code][4]['quality_snag_waiver']=('project',view)
    for code in ['AUDITOR','MANAGEMENT_VIEWER']:
        for r in RESOURCES:roles[code][4][r]=('entity',view)

def sync():
    from django.db import transaction
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    from core.models import Organisation
    from workflow.models import ApprovalTemplate,ApprovalStage
    with transaction.atomic():
        for code,(_,_,_,_,grants) in ROLES.items():
            for resource,(scope,actions) in grants.items():
                if resource not in RESOURCES:continue
                for action in actions:RoleGrant.objects.update_or_create(role_id=code,resource=resource,action=action,defaults={'scope':scope})
        for r,a in RoleGrant.objects.filter(resource__in=RESOURCES).values_list('resource','action').distinct():RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN',resource=r,action=a,defaults={'scope':'entity'})
        for org in Organisation.objects.all():
            for dtype,(name,roles,action) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org,doc_type=dtype).exists():continue
                t=ApprovalTemplate.objects.create(org=org,doc_type=dtype,version=1,name=name)
                ApprovalStage.objects.create(template=t,sequence=1,name=name,roles=roles,action=action,sla_hours=24)
