"""Quality registration catalogue; account-preserving grants/template synchronization."""
from .models import ChecklistTemplate,Inspection,InspectionWaiver
OWNERS={'quality.checklisttemplate':(ChecklistTemplate,{'draft','returned','rejected'}),'quality.inspection':(Inspection,{'draft','returned','rejected'}),'quality.inspectionwaiver':(InspectionWaiver,{'draft','returned','rejected'})}
PATHS={'qc_template':'/quality/checklists/templates/{}','qc_inspection':'/quality/checklists/{}','qc_waiver':'/quality/checklists/waivers/{}','qc_escalation':'/quality/escalations/{}'}
RESOURCES=['qc_template','qc_inspection','qc_waiver','qc_escalation','qc_versions']

def register(router):
    from . import api
    for route,view in [('quality-templates',api.TemplateViewSet),('quality-inspections',api.InspectionViewSet),('quality-waivers',api.WaiverViewSet),('quality-escalations',api.EscalationViewSet),('quality-version-reports',api.VersionViewSet)]:router.register(route,view,basename=route)

def extend_roles(roles):
    view=['list','view','export'];draft=view+['create_draft','edit_draft','submit']
    for code in ['QA_INSPECTOR','SITE_ENGINEER']:roles[code][4]['qc_inspection']=('project',draft);roles[code][4]['qc_waiver']=('project',draft)
    roles['QA_INSPECTOR'][4]['qc_template']=('project',draft)
    for code in ['QA_LEAD','PROJECT_MANAGER']:
        for r in ['qc_template','qc_inspection','qc_waiver']:roles[code][4][r]=('project',view+['approve'])
        roles[code][4]['qc_escalation']=('project',view+['approve'])
    for code in ['QA_INSPECTOR','QA_LEAD','SITE_ENGINEER','PROJECT_MANAGER','PMO_PLANNER','MEASUREMENT_CHECKER','CONTRACTS_MAKER','MANAGEMENT_VIEWER','AUDITOR']:
        for r in RESOURCES:roles[code][4].setdefault(r,('entity' if code in ['MANAGEMENT_VIEWER','AUDITOR'] else 'project',view))

def sync():
    from django.db import transaction
    from core.models import Organisation
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    from workflow.models import ApprovalTemplate,ApprovalStage
    with transaction.atomic():
        for code,(_,_,_,_,grants) in ROLES.items():
            for resource,(scope,actions) in grants.items():
                if resource not in RESOURCES:continue
                for action in actions:RoleGrant.objects.update_or_create(role_id=code,resource=resource,action=action,defaults={'scope':scope})
        for resource,action in RoleGrant.objects.filter(resource__in=RESOURCES).values_list('resource','action').distinct():RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN',resource=resource,action=action,defaults={'scope':'entity'})
        for org in Organisation.objects.all():
            for dtype,name in [('QCT','Checklist technical approval'),('QCI','Independent inspection review'),('QIW','Inspection waiver authority')]:
                if ApprovalTemplate.objects.filter(org=org,doc_type=dtype).exists():continue
                t=ApprovalTemplate.objects.create(org=org,doc_type=dtype,version=1,name=name)
                ApprovalStage.objects.create(template=t,sequence=1,name=name,roles=['QA_LEAD'],sla_hours=24)
