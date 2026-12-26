"""Explicit Asset Management integration points (roles, routes, approval templates, attachments)."""
from .models import Asset, AssetIssue, AssetDisposal, MaintenanceJob, AssetVerification, CompanyPolicy

EDIT = {'draft', 'returned', 'rejected'}
# Attachments: purchase invoice / warranty / calibration certificate / photos; signed issue slip; committee / auction evidence; job card.
OWNERS = {'assets.asset': (Asset, EDIT | {'approved', 'active'}), 'assets.assetissue': (AssetIssue, EDIT | {'approved', 'issued'}),
          'assets.assetdisposal': (AssetDisposal, EDIT), 'assets.maintenancejob': (MaintenanceJob, EDIT),
          'assets.assetverification': (AssetVerification, EDIT),
          'assets.companypolicy': (CompanyPolicy, {'active', 'renewed'})}  # ⭐ POL-01 policy copy, endorsements, vehicle RC
PATHS = {'asset': '/assets/register/{}', 'asset_issue': '/assets/issue/{}', 'asset_disposal': '/assets/disposal/{}',
         'asset_depreciation': '/assets/depreciation/{}', 'asset_maintenance': '/assets/maintenance/{}',
         'asset_verification': '/assets/verification/{}', 'company_policy': '/assets/policies?open={}'}
RESOURCES = {'asset', 'asset_issue', 'asset_disposal', 'asset_depreciation', 'asset_maintenance', 'asset_verification', 'company_policy'}
TEMPLATES = {'AST': ('Asset cost & acquisition verification', ['FINANCE_CHECKER'], 'approve'),
             'AIS': ('Asset custody approval', ['PROJECT_MANAGER'], 'approve'),
             'ADS': ('Asset disposal approval', ['FINANCE_CHECKER'], 'approve'),
             'ADR': ('Depreciation posting', ['FINANCE_CHECKER'], 'approve'),
             'AMJ': ('Maintenance completion verification', ['MAINTENANCE_CHECKER'], 'approve'),
             'AVF': ('Physical verification acceptance', ['FINANCE_CHECKER'], 'approve')}

VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # Custodian: registers, commissions, issues / receives and initiates maintenance / disposal. Never posts disposal or depreciation.
    grant('ASSET_CUSTODIAN', 'asset', 'project', DRAFT + ['commission', 'archive'])
    grant('ASSET_CUSTODIAN', 'asset_issue', 'project', DRAFT + ['handover', 'return'])
    grant('ASSET_CUSTODIAN', 'asset_disposal', 'project', DRAFT)
    grant('ASSET_CUSTODIAN', 'asset_maintenance', 'project', DRAFT)
    grant('ASSET_CUSTODIAN', 'asset_depreciation', 'project', ['list', 'view'])
    # Store keeper runs the asset counter at site stores.
    grant('STORE_KEEPER', 'asset', 'project', VIEW)
    grant('STORE_KEEPER', 'asset_issue', 'project', DRAFT + ['handover', 'return'])
    grant('STORE_KEEPER', 'asset_maintenance', 'project', DRAFT)
    # Site engineer requests instruments / tools and reports faults.
    grant('SITE_ENGINEER', 'asset', 'project', VIEW)
    grant('SITE_ENGINEER', 'asset_issue', 'project', DRAFT)
    grant('SITE_ENGINEER', 'asset_maintenance', 'project', DRAFT)
    # PM approves custody changes on the project.
    grant('PROJECT_MANAGER', 'asset', 'project', VIEW)
    grant('PROJECT_MANAGER', 'asset_issue', 'project', VIEW + ['approve'])
    for r in ['asset_maintenance', 'asset_disposal']: grant('PROJECT_MANAGER', r, 'project', VIEW)
    # Maintenance checker verifies completion; no capital value / depreciation rights.
    grant('MAINTENANCE_CHECKER', 'asset', 'project', VIEW)
    grant('MAINTENANCE_CHECKER', 'asset_maintenance', 'project', VIEW + ['approve'])
    # Finance: verifies cost, approves disposals, posts / reverses depreciation.
    grant('FINANCE_CHECKER', 'asset', 'entity', VIEW + ['approve'])
    grant('FINANCE_CHECKER', 'asset_disposal', 'entity', VIEW + ['approve'])
    grant('FINANCE_CHECKER', 'asset_depreciation', 'entity', VIEW + ['approve', 'reverse'])
    for r in ['asset_issue', 'asset_maintenance']: grant('FINANCE_CHECKER', r, 'entity', VIEW)
    for code in ['ACCOUNTANT', 'AP_AR_MAKER']:
        grant(code, 'asset_depreciation', 'entity', DRAFT)
        for r in ['asset', 'asset_disposal', 'asset_maintenance']: grant(code, r, 'entity', VIEW)
    # ⭐ Physical verification: custodian / store keeper count; finance accepts; PM sees the project result.
    for code in ['ASSET_CUSTODIAN', 'STORE_KEEPER']: grant(code, 'asset_verification', 'project', DRAFT)
    grant('PROJECT_MANAGER', 'asset_verification', 'project', VIEW)
    grant('FINANCE_CHECKER', 'asset_verification', 'entity', VIEW + ['approve'])
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES: grant(code, r, 'entity', VIEW)
    # ⭐ POL-01 insurance & policies: custodian / accounts keep the register (edit_draft = attach the policy copy); finance also cancels;
    # HR (EC / mediclaim), PMs and plant see it; admin does everything incl. delete of a wrong entry.
    POL = VIEW + ['create', 'edit', 'renew', 'edit_draft']
    for code in ['ASSET_CUSTODIAN', 'ACCOUNTANT']: grant(code, 'company_policy', 'entity', POL)
    grant('FINANCE_CHECKER', 'company_policy', 'entity', POL + ['cancel'])
    grant('ORG_ADMIN', 'company_policy', 'entity', POL + ['cancel', 'delete'])
    for code in ['HR_ADMIN', 'BENEFITS_ADMIN']: grant(code, 'company_policy', 'entity', POL)  # employee covers only (EC / mediclaim / accident / gratuity) — enforced in policy_api
    for code in ['PROJECT_MANAGER', 'PLANT_DISPATCHER', 'AP_AR_MAKER']: grant(code, 'company_policy', 'entity', VIEW)


def register(router):
    from .api import AssetViewSet, IssueViewSet, DisposalViewSet, DepreciationViewSet, MaintenanceViewSet, VerificationViewSet
    router.register('assets', AssetViewSet, basename='asset')
    router.register('asset-issues', IssueViewSet, basename='asset-issue')
    router.register('asset-disposals', DisposalViewSet, basename='asset-disposal')
    router.register('asset-depreciation', DepreciationViewSet, basename='asset-depreciation')
    router.register('asset-maintenance', MaintenanceViewSet, basename='asset-maintenance')
    router.register('asset-verifications', VerificationViewSet, basename='asset-verification')
    from .policy_api import CompanyPolicyViewSet
    router.register('company-policies', CompanyPolicyViewSet, basename='company-policy')


def sync():
    """Idempotent grant + approval-template sync for existing databases; never touches accounts or transactions."""
    from django.db import transaction
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    from core.models import Organisation
    from workflow.models import ApprovalTemplate, ApprovalStage
    with transaction.atomic():
        for code, (_, _, _, _, grants) in ROLES.items():
            for resource, (scope, actions) in grants.items():
                if resource not in RESOURCES: continue
                for act in actions: RoleGrant.objects.update_or_create(role_id=code, resource=resource, action=act, defaults={'scope': scope})
        for r, a in RoleGrant.objects.filter(resource__in=RESOURCES).values_list('resource', 'action').distinct():
            RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN', resource=r, action=a, defaults={'scope': 'entity'})
        for org in Organisation.objects.all():
            for dtype, (name, roles, act) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org, doc_type=dtype).exists(): continue
                t = ApprovalTemplate.objects.create(org=org, doc_type=dtype, version=1, name=name)
                ApprovalStage.objects.create(template=t, sequence=1, name=name, roles=roles, action=act, sla_hours=48)
