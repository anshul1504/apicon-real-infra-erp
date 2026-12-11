"""Explicit accounting integration points (roles, routes, approval templates)."""
VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']
OWNERS = {}
PATHS = {'gl_account': '/accounts/coa/{}', 'posting_policy': '/accounts/policy/{}', 'journal': '/accounts/journals/{}'}
NON_RECORD = {'fiscal_period', 'ledger'}
RESOURCES = set(PATHS) | NON_RECORD
# doc type: (name, [(stage name, roles, action)])
TEMPLATES = {'GLA': ('Ledger account', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'PPM': ('Posting policy sign-off', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'JV': ('Journal voucher', [('Finance checker', ['FINANCE_CHECKER'], 'approve')])}


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # Accountant prepares (accounts, groups, policy, journals); finance checker approves, reverses, signs the policy, locks periods.
    grant('ACCOUNTANT', 'gl_account', 'entity', DRAFT + ['configure'])
    grant('ACCOUNTANT', 'posting_policy', 'entity', DRAFT)
    grant('ACCOUNTANT', 'journal', 'entity', DRAFT)
    grant('ACCOUNTANT', 'ledger', 'entity', VIEW + ['sync'])
    grant('ACCOUNTANT', 'fiscal_period', 'entity', VIEW)
    grant('FINANCE_CHECKER', 'gl_account', 'entity', VIEW + ['approve', 'close', 'configure'])
    grant('FINANCE_CHECKER', 'posting_policy', 'entity', VIEW + ['approve'])
    grant('FINANCE_CHECKER', 'journal', 'entity', VIEW + ['approve', 'reverse'])
    grant('FINANCE_CHECKER', 'ledger', 'entity', VIEW + ['sync'])
    grant('FINANCE_CHECKER', 'fiscal_period', 'entity', VIEW + ['lock', 'unlock'])
    for r in ['gl_account', 'journal', 'ledger', 'fiscal_period']: grant('AP_AR_MAKER', r, 'entity', VIEW)
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES: grant(code, r, 'entity', VIEW)


def register(router):
    from .api import AccountViewSet, GroupViewSet, PolicyViewSet, JournalViewSet, PeriodViewSet, LedgerViewSet
    router.register('gl-accounts', AccountViewSet, basename='gl-account')
    router.register('account-groups', GroupViewSet, basename='account-group')
    router.register('posting-policies', PolicyViewSet, basename='posting-policy')
    router.register('journals', JournalViewSet, basename='journal')
    router.register('fiscal-periods', PeriodViewSet, basename='fiscal-period')
    router.register('ledger', LedgerViewSet, basename='ledger')


def sync():
    """Idempotent grant + approval-template sync for existing databases; never touches books or transactions."""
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
            for dtype, (name, stages) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org, doc_type=dtype).exists(): continue
                t = ApprovalTemplate.objects.create(org=org, doc_type=dtype, version=1, name=name)
                for i, (sname, roles, act, *rest) in enumerate(stages, start=1):
                    ApprovalStage.objects.create(template=t, sequence=i, name=sname, roles=roles, action=act, sla_hours=48,
                                                 min_amount=rest[0] if rest else None)
