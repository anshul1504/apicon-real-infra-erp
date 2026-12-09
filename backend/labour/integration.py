"""Explicit Labour Management integration points (roles, routes, approval templates, inbox links)."""
from .models import LabourTrade, LabourWorker, LabourRate, AttendanceSheet, WageRun, PaymentBatch

EDIT = {'draft', 'returned', 'rejected'}
# Attachment owners: worker ID / BOCW card / induction record, roster photos, wage sheet and bank files.
OWNERS = {'labour.labourworker': (LabourWorker, EDIT | {'active'}), 'labour.labourrate': (LabourRate, EDIT),
          'labour.attendancesheet': (AttendanceSheet, EDIT), 'labour.wagerun': (WageRun, EDIT),
          'labour.paymentbatch': (PaymentBatch, EDIT | {'approved', 'part_disbursed'})}
PATHS = {'labour_trade': '/labour/types/{}', 'labour_worker': '/labour/master/{}', 'labour_rate': '/labour/rates/{}',
         'labour_attendance': '/labour/attendance/{}', 'labour_wage': '/labour/wages/{}', 'labour_payment': '/labour/payments/{}'}
RESOURCES = {'labour_trade', 'labour_worker', 'labour_rate', 'labour_attendance', 'labour_wage', 'labour_payment', 'labour_count'}
TEMPLATES = {'LTR': ('Labour trade approval', ['LABOUR_RATE_CHECKER'], 'approve'),
             'LBW': ('Worker onboarding verification', ['SITE_ENGINEER', 'PROJECT_MANAGER'], 'approve'),
             'LRT': ('Labour rate card approval', ['LABOUR_RATE_CHECKER'], 'approve'),
             'LAT': ('Attendance confirmation', ['SITE_ENGINEER', 'PROJECT_MANAGER'], 'approve'),
             'LWR': ('Wage run approval', ['PAYROLL_CHECKER', 'FINANCE_CHECKER', 'LABOUR_RATE_CHECKER'], 'approve'),
             'LPB': ('Wage disbursement approval', ['FINANCE_CHECKER'], 'approve')}

VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # Labour supervisor: onboards workers, keeps rosters (QR / manual), transfers within the project, renews BOCW / induction.
    grant('LABOUR_SUPERVISOR', 'labour_worker', 'project', DRAFT + ['transfer', 'deactivate'])
    grant('LABOUR_SUPERVISOR', 'labour_attendance', 'project', DRAFT)
    for r in ['labour_trade', 'labour_count']: grant('LABOUR_SUPERVISOR', r, 'project' if r == 'labour_count' else 'entity', VIEW)
    # Site engineer / PM verify onboarding and confirm attendance; PM owns the correction (reactivation) route.
    for code in ['SITE_ENGINEER', 'PROJECT_MANAGER']:
        grant(code, 'labour_worker', 'project', VIEW + ['approve'])
        grant(code, 'labour_attendance', 'project', VIEW + ['approve'])
        grant(code, 'labour_count', 'project', VIEW)
        grant(code, 'labour_trade', 'entity', VIEW)
        grant(code, 'labour_rate', 'project', ['list', 'view'])
    grant('PROJECT_MANAGER', 'labour_worker', 'project', ['transfer', 'deactivate', 'reactivate'])
    grant('PROJECT_MANAGER', 'labour_wage', 'project', VIEW)
    # HR admin: trade master + worker master across the company.
    grant('HR_ADMIN', 'labour_trade', 'entity', DRAFT + ['archive'])
    grant('HR_ADMIN', 'labour_worker', 'entity', DRAFT + ['transfer', 'deactivate', 'reactivate'])
    for r in ['labour_rate', 'labour_attendance', 'labour_count']: grant('HR_ADMIN', r, 'entity', VIEW)
    # Labour payroll maker: rate cards, wage runs.
    grant('PAYROLL_MAKER', 'labour_rate', 'entity', DRAFT)
    grant('PAYROLL_MAKER', 'labour_wage', 'entity', DRAFT)
    grant('PAYROLL_MAKER', 'labour_trade', 'entity', DRAFT)
    for r in ['labour_worker', 'labour_attendance', 'labour_payment', 'labour_count']: grant('PAYROLL_MAKER', r, 'entity', VIEW)
    # Rate checker approves trades, rate cards and (with payroll / finance) wage runs.
    grant('LABOUR_RATE_CHECKER', 'labour_trade', 'entity', VIEW + ['approve', 'archive'])
    grant('LABOUR_RATE_CHECKER', 'labour_rate', 'entity', VIEW + ['approve'])
    grant('LABOUR_RATE_CHECKER', 'labour_wage', 'entity', VIEW + ['approve'])
    for r in ['labour_worker', 'labour_attendance', 'labour_count']: grant('LABOUR_RATE_CHECKER', r, 'entity', VIEW)
    grant('PAYROLL_CHECKER', 'labour_wage', 'entity', VIEW + ['approve'])
    for r in ['labour_trade', 'labour_rate', 'labour_worker', 'labour_attendance', 'labour_payment', 'labour_count']: grant('PAYROLL_CHECKER', r, 'entity', VIEW)
    # Finance: AP maker prepares disbursement and records bank outcomes; finance checker approves runs and batches.
    grant('AP_AR_MAKER', 'labour_payment', 'entity', DRAFT + ['reconcile'])
    for r in ['labour_wage', 'labour_worker']: grant('AP_AR_MAKER', r, 'entity', VIEW)
    grant('FINANCE_CHECKER', 'labour_wage', 'entity', VIEW + ['approve'])
    grant('FINANCE_CHECKER', 'labour_payment', 'entity', VIEW + ['approve', 'reconcile'])
    for r in ['labour_trade', 'labour_rate', 'labour_worker', 'labour_attendance', 'labour_count']: grant('FINANCE_CHECKER', r, 'entity', VIEW)
    grant('PMO_PLANNER', 'labour_count', 'project', VIEW)
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES: grant(code, r, 'entity', VIEW)


def register(router):
    from .api import TradeViewSet, WorkerViewSet, RateViewSet, AttendanceViewSet, WageRunViewSet, PaymentBatchViewSet, LabourCountViewSet
    router.register('labour-trades', TradeViewSet, basename='labour-trade')
    router.register('labour-workers', WorkerViewSet, basename='labour-worker')
    router.register('labour-rates', RateViewSet, basename='labour-rate')
    router.register('labour-attendance', AttendanceViewSet, basename='labour-attendance')
    router.register('labour-wages', WageRunViewSet, basename='labour-wage')
    router.register('labour-payments', PaymentBatchViewSet, basename='labour-payment')
    router.register('labour-count', LabourCountViewSet, basename='labour-count')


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
