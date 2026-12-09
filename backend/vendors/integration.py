"""Vendor module integration catalogue. Called by root URLs/seed/sync; no account resets."""
from .models import VendorDocumentPolicy,VendorComplianceDocument,VendorAssessmentTemplate,VendorAssessment,VendorDebarment,VendorDebarmentRevocation

OWNERS={
 'vendors.vendorcompliancedocument':(VendorComplianceDocument,{'draft','returned','rejected'}),
 'vendors.vendordebarment':(VendorDebarment,{'draft','returned','rejected'}),
 'vendors.vendordebarmentrevocation':(VendorDebarmentRevocation,{'draft','returned','rejected'}),
 'vendors.vendorassessment':(VendorAssessment,{'draft','returned','rejected'}),
 'vendors.vendorassessmenttemplate':(VendorAssessmentTemplate,{'draft','returned','rejected'}),
 'vendors.vendordocumentpolicy':(VendorDocumentPolicy,{'draft','returned','rejected'}),
}
TEMPLATES={'VDPOL':('Vendor qualification policy approval',['PROCUREMENT_APPROVER']), 'VDOC':('Vendor certificate verification',['PROCUREMENT_APPROVER']),
 'VAT':('Assessment template approval',['QA_LEAD']), 'VAS':('Vendor assessment approval',['QA_LEAD']),
 'VDB':('Vendor debarment authority',['PROCUREMENT_APPROVER']), 'VDBR':('Vendor debarment revocation',['PROCUREMENT_APPROVER'])}
PATHS={'vendor_document_policy':'/vendors/documents/policies/{}','vendor_document':'/vendors/documents/{}','vendor_assessment_template':'/vendors/assessment/templates/{}','vendor_assessment':'/vendors/assessment/{}','vendor_debarment':'/vendors/debarment/{}'}
RESOURCES=['vendor_document_policy','vendor_document','vendor_assessment_template','vendor_assessment','vendor_debarment','vendor_history','vendor_analysis']


def register(router):
    from . import governance_api as a
    for route,view in [('vendor-document-policies',a.PolicyViewSet),('vendor-documents',a.DocumentViewSet),('vendor-assessment-templates',a.TemplateViewSet),('vendor-assessments',a.AssessmentViewSet),('vendor-debarments',a.DebarmentViewSet),('vendor-debarment-revocations',a.RevocationViewSet),('vendor-intelligence',a.IntelligenceViewSet)]:router.register(route,view,basename=route)


def extend_roles(roles):
    view=['list','view'];draft=view+['create_draft','edit_draft','submit','export']
    for code in ['VENDOR_ADMIN']:
        for r in ['vendor_document_policy','vendor_document','vendor_assessment_template','vendor_debarment']:roles[code][4][r]=('entity',draft)
    for code in ['PROCUREMENT_BUYER','QA_INSPECTOR']:
        roles[code][4]['vendor_assessment']=('project',draft)
        roles[code][4]['vendor_assessment_template']=('entity',view+['export'])
    roles['QA_LEAD'][4]['vendor_assessment']=('project',view+['approve','export'])
    roles['QA_LEAD'][4]['vendor_assessment_template']=('entity',view+['approve','export'])
    for r in ['vendor_document_policy','vendor_document','vendor_debarment']:roles['PROCUREMENT_APPROVER'][4][r]=('entity',view+['approve','export'])
    for code in ['VENDOR_ADMIN','PROCUREMENT_BUYER','PROCUREMENT_APPROVER','FINANCE_CHECKER','AP_AR_MAKER','MANAGEMENT_VIEWER','AUDITOR','QA_LEAD','QA_INSPECTOR','PROJECT_MANAGER','CONTRACTS_MAKER']:
        roles[code][4].setdefault('vendor',('entity',view))
        for r in ['vendor_history','vendor_analysis']:roles[code][4][r]=('project' if code in ['QA_LEAD','QA_INSPECTOR','PROJECT_MANAGER','CONTRACTS_MAKER'] else 'entity',view+['export'])
        for r in ['vendor_document_policy','vendor_document','vendor_assessment_template','vendor_assessment','vendor_debarment']:roles[code][4].setdefault(r,('project' if r=='vendor_assessment' and code in ['PROJECT_MANAGER','CONTRACTS_MAKER','QA_INSPECTOR','QA_LEAD'] else 'entity',view+['export']))
    # Assessment evidence is calculated from source permissions, including PMO project anchors.
    for code in ['QA_INSPECTOR','QA_LEAD']:
        for r in ['purchase_order','goods_receipt','raw_material_qc']:roles[code][4].setdefault(r,('project',view))


def sync():
    from django.db import transaction
    from core.models import Organisation
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    from workflow.models import ApprovalTemplate,ApprovalStage
    with transaction.atomic():
        for code,(_,_,_,_,grants) in ROLES.items():
            for resource,(scope,actions) in grants.items():
                if resource not in RESOURCES and not (code in ['QA_INSPECTOR','QA_LEAD'] and resource in ['vendor','purchase_order','goods_receipt','raw_material_qc']):continue
                for action in actions:RoleGrant.objects.update_or_create(role_id=code,resource=resource,action=action,defaults={'scope':scope})
        for resource,action in RoleGrant.objects.filter(resource__in=RESOURCES).exclude(role_id='SUPER_ADMIN').values_list('resource','action').distinct():RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN',resource=resource,action=action,defaults={'scope':'entity'})
        for org in Organisation.objects.all():
            for dtype,(name,roles) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org,doc_type=dtype).exists():continue
                t=ApprovalTemplate.objects.create(org=org,doc_type=dtype,version=1,name=name)
                ApprovalStage.objects.create(template=t,sequence=1,name=name,roles=roles,sla_hours=24)
