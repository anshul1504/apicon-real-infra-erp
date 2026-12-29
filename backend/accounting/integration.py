"""Explicit accounting integration points (roles, routes, approval templates)."""
VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']
OWNERS = {}
PATHS = {'gl_account': '/accounts/coa/{}', 'posting_policy': '/accounts/policy/{}', 'journal': '/accounts/journals/{}',
         'vendor_payment': '/accounts/vendor-payments/{}', 'bank_reconciliation': '/accounts/brs/{}',
         'financial_statement': '/accounts/statements/{}', 'tax_working': '/accounts/tax/{}', 'cash_forecast': '/accounts/forecasts/{}', 'tally_export': '/accounts/tally/{}'}
NON_RECORD = {'fiscal_period', 'ledger'}
RESOURCES = set(PATHS) | NON_RECORD
SHARED = {'client_receipt'}  # AC-03 reuses the SL-07 receipt resource; accounts roles get it here too
# doc type: (name, [(stage name, roles, action)])
TEMPLATES = {'GLA': ('Ledger account', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'PPM': ('Posting policy sign-off', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'JV': ('Journal voucher', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             # second stage only when cash goes beyond the approved open payable (amount = on-account part)
             'VPY': ('Vendor payment', [('Finance checker', ['FINANCE_CHECKER'], 'approve'), ('On-account approval', ['ORG_ADMIN'], 'approve_on_account', '0.01')]),
             'BRS': ('Bank reconciliation', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'FST': ('Financial statement sign-off', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'TXW': ('Tax working paper', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'FCS': ('Cash forecast scenario', [('Finance checker', ['FINANCE_CHECKER'], 'approve')]),
             'TLX': ('Tally export batch', [('Finance checker', ['FINANCE_CHECKER'], 'approve')])}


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
    for r in ['gl_account', 'journal', 'ledger', 'fiscal_period', 'bank_reconciliation']: grant('AP_AR_MAKER', r, 'entity', VIEW)
    # AC-03 / 04 / 05: AP / AR clerk and accountant prepare, finance checker approves; treasury release + bank result by accountant / checker.
    grant('AP_AR_MAKER', 'vendor_payment', 'entity', DRAFT)
    grant('ACCOUNTANT', 'vendor_payment', 'entity', DRAFT + ['release', 'outcome'])
    grant('FINANCE_CHECKER', 'vendor_payment', 'entity', VIEW + ['approve', 'release', 'outcome'])
    grant('ORG_ADMIN', 'vendor_payment', 'entity', VIEW + ['approve_on_account'])
    # Client 2026-12-29: management can make and approve vendor payments (super admin gets it via the union)
    grant('MANAGEMENT_VIEWER', 'vendor_payment', 'entity', DRAFT + ['approve', 'release', 'outcome', 'approve_on_account'])
    grant('MANAGEMENT_VIEWER', 'vendor', 'entity', VIEW + ['view_bank'])
    grant('ACCOUNTANT', 'bank_reconciliation', 'entity', DRAFT + ['match'])
    grant('FINANCE_CHECKER', 'bank_reconciliation', 'entity', VIEW + ['approve', 'match'])
    grant('ACCOUNTANT', 'client_receipt', 'entity', DRAFT)
    # AC-06/07/09..12, TL-01: accountant prepares statements, tax papers, forecasts and Tally batches; finance checker signs / freezes.
    for r in ['financial_statement', 'tax_working', 'cash_forecast']:
        grant('ACCOUNTANT', r, 'entity', DRAFT)
        grant('FINANCE_CHECKER', r, 'entity', VIEW + ['approve'])
        grant('AP_AR_MAKER', r, 'entity', VIEW)
    grant('ACCOUNTANT', 'tally_export', 'entity', DRAFT + ['acknowledge'])
    grant('FINANCE_CHECKER', 'tally_export', 'entity', VIEW + ['approve', 'acknowledge'])
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES - {'tally_export'}: grant(code, r, 'entity', VIEW)
        grant(code, 'tally_export', 'entity', ['list', 'view'])  # downloading a frozen batch is a controlled hand-off


def register(router):
    from .api import AccountViewSet, GroupViewSet, PolicyViewSet, JournalViewSet, PeriodViewSet, LedgerViewSet
    router.register('gl-accounts', AccountViewSet, basename='gl-account')
    router.register('account-groups', GroupViewSet, basename='account-group')
    router.register('posting-policies', PolicyViewSet, basename='posting-policy')
    router.register('journals', JournalViewSet, basename='journal')
    router.register('fiscal-periods', PeriodViewSet, basename='fiscal-period')
    router.register('ledger', LedgerViewSet, basename='ledger')
    from .payment_api import CustomerPaymentViewSet, VendorPaymentViewSet, BankRecoViewSet, BrsViewSet
    router.register('customer-payments', CustomerPaymentViewSet, basename='customer-payment')
    router.register('vendor-payments', VendorPaymentViewSet, basename='vendor-payment')
    router.register('bank-reco', BankRecoViewSet, basename='bank-reco')
    router.register('bank-reconciliations', BrsViewSet, basename='bank-reconciliation')
    from .reports_api import ReportViewSet, StatementViewSet, TaxViewSet, ForecastViewSet, TallyViewSet
    router.register('reports', ReportViewSet, basename='finance-report')
    router.register('financial-statements', StatementViewSet, basename='financial-statement')
    router.register('tax-working', TaxViewSet, basename='tax-working')
    router.register('cash-forecasts', ForecastViewSet, basename='cash-forecast')
    router.register('tally-exports', TallyViewSet, basename='tally-export')
    from .tally_import_api import TallyImportViewSet
    router.register('tally-imports', TallyImportViewSet, basename='tally-import')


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
                if resource not in RESOURCES | SHARED: continue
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
