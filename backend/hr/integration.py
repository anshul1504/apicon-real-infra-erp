"""Explicit HR integration points (roles, routes, approval templates, attachments)."""
from .models import (Employee, EmployeeChange, Separation, EmployeeDocument, Transfer, Vacancy, Candidate, Regularization, LeaveRequest, OvertimeClaim,
                     EmployeeLoan, PayrollRun, ExpenseClaim, InsurancePolicy, ReviewCycle, TenantCase, TenantAllotment)

EDIT = {'draft', 'returned', 'rejected'}
# Attachments: employee photo / joining kit; change evidence; resignation letter & no-dues; scanned HR documents; resumes & offer letters.
OWNERS = {'hr.employee': (Employee, EDIT | {'active', 'notice'}), 'hr.employeechange': (EmployeeChange, EDIT),
          'hr.separation': (Separation, EDIT | {'in_review'}), 'hr.employeedocument': (EmployeeDocument, EDIT | {'in_review'}),
          'hr.transfer': (Transfer, EDIT), 'hr.vacancy': (Vacancy, EDIT), 'hr.candidate': (Candidate, EDIT),
          'hr.regularization': (Regularization, EDIT), 'hr.leaverequest': (LeaveRequest, EDIT), 'hr.overtimeclaim': (OvertimeClaim, EDIT),
          'hr.employeeloan': (EmployeeLoan, EDIT | {'in_review', 'approved'}), 'hr.payrollrun': (PayrollRun, EDIT),
          # bills / boarding passes stay attachable while finance verifies; policy schedule & endorsements after approval
          'hr.expenseclaim': (ExpenseClaim, EDIT | {'in_review'}), 'hr.insurancepolicy': (InsurancePolicy, EDIT | {'approved'}),
          'hr.reviewcycle': (ReviewCycle, EDIT),
          # R&R: survey form, cut-off proof, ID (restricted) while verifying; possession letter / key receipt at handover
          'hr.tenantcase': (TenantCase, EDIT | {'in_review', 'approved'}), 'hr.tenantallotment': (TenantAllotment, EDIT | {'approved'})}
PATHS = {'employee': '/hr/employees/{}', 'employee_change': '/hr/changes/{}', 'employee_separation': '/hr/exits/{}',
         'employee_document': '/hr/documents/{}', 'employee_transfer': '/hr/transfers/{}', 'vacancy': '/hr/vacancies/{}', 'candidate': '/hr/candidates/{}',
         'attendance_regularization': '/hr/regularizations/{}', 'attendance_period': '/hr/attendance-periods/{}', 'leave_request': '/hr/leaves/{}',
         'overtime': '/hr/overtime/{}', 'payroll_config': '/hr/pf/{}', 'employee_loan': '/hr/loans/{}', 'loan_revision': '/hr/loan-revisions/{}',
         'payroll_run': '/hr/payroll/{}', 'expense_claim': '/hr/claims/{}', 'insurance_policy': '/hr/insurance/{}', 'review_cycle': '/hr/reviews/{}',
         'tenant_case': '/hr/tenants/{}', 'tenant_allotment': '/hr/allotments/{}', 'parking_allocation': '/hr/parking/{}'}
NON_RECORD = {'attendance', 'hr_mis'}
RESOURCES = set(PATHS) | NON_RECORD
# doc type: (name, [(stage name, roles, action)])
TEMPLATES = {'EMP': ('Employee activation', [('HR verification', ['HR_ADMIN'], 'approve')]),
             'ECH': ('Employee change (effective dated)', [('HR approval', ['HR_ADMIN'], 'approve')]),
             'SEP': ('Exit / offboarding', [('Reporting manager', ['LINE_MANAGER', 'PROJECT_MANAGER'], 'approve'), ('HR approval', ['HR_ADMIN'], 'approve_hr')]),
             'EDC': ('HR document verification', [('HR verification', ['HR_ADMIN'], 'approve')]),
             'TRF': ('Transfer / deputation', [('Releasing manager', ['LINE_MANAGER', 'PROJECT_MANAGER'], 'approve'),
                                               ('Receiving manager', ['LINE_MANAGER', 'PROJECT_MANAGER'], 'receive'),
                                               ('HR approval', ['HR_ADMIN'], 'approve_hr')]),
             'VAC': ('Manpower requisition', [('HR approval', ['HR_ADMIN'], 'approve')]),
             'OFR': ('Offer approval', [('HR approval', ['HR_ADMIN'], 'approve')]),
             'ARG': ('Attendance regularisation', [('Supervisor review', ['SITE_ENGINEER', 'LINE_MANAGER', 'PROJECT_MANAGER', 'HR_ADMIN'], 'approve')]),
             'ATP': ('Monthly attendance freeze', [('Freeze approval', ['HR_ADMIN', 'PAYROLL_CHECKER'], 'approve')]),
             # second stage only when the leave exceeds the balance (amount = shortfall days)
             'LVR': ('Leave', [('Reporting manager', ['LINE_MANAGER', 'PROJECT_MANAGER', 'HR_ADMIN'], 'approve'),
                               ('HR — balance exception', ['HR_ADMIN'], 'approve_hr', '0.1')]),
             'OTC': ('Overtime / comp-off', [('Supervisor', ['SITE_ENGINEER', 'LINE_MANAGER', 'PROJECT_MANAGER', 'HR_ADMIN'], 'approve'),
                                             ('HR approval', ['HR_ADMIN'], 'approve_hr')]),
             # ---- HR-05 / 08 / 12 payroll ----
             'PSC': ('Statutory payroll rules sign-off', [('Payroll checker', ['PAYROLL_CHECKER'], 'approve')]),
             'LON': ('Loan / advance', [('HR review', ['HR_ADMIN'], 'approve'), ('Finance approval', ['FINANCE_CHECKER'], 'approve')]),
             'LRV': ('Loan revision (pause / reschedule / settle)', [('Payroll / finance checker', ['PAYROLL_CHECKER', 'FINANCE_CHECKER'], 'approve')]),
             'PRN': ('Payroll run', [('Payroll checker', ['PAYROLL_CHECKER'], 'approve')]),
             # ---- HR-03 / 06 claims, HR-07 insurance, HR-09 evaluation ----
             'CLM': ('Travel / expense claim', [('Reporting manager', ['LINE_MANAGER', 'PROJECT_MANAGER', 'HR_ADMIN'], 'approve'),
                                                ('Finance verification', ['FINANCE_CHECKER'], 'approve_finance')]),
             'INS': ('Insurance policy', [('HR approval', ['HR_ADMIN'], 'approve')]),
             'EVC': ('Performance review cycle launch', [('HR approval', ['HR_ADMIN'], 'approve')]),
             # ---- HR-17 R&R tenants, HR-18 parking ----
             'TNC': ('R&R case verification & entitlement', [('Project verification', ['PROJECT_MANAGER'], 'approve')]),
             # second stage only for an override of an active final allotment (amount = 1)
             'ALT': ('Rehab unit allotment', [('Project approval', ['PROJECT_MANAGER'], 'approve'), ('Override authority', ['ORG_ADMIN'], 'approve_override', '0.5')]),
             'PRK': ('Parking allocation', [('Admin approval', ['HR_ADMIN'], 'approve')])}

VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # HR admin: whole company master, changes, exits, documents, transfers, recruitment; sees personal and pay sections.
    grant('HR_ADMIN', 'employee', 'entity', DRAFT + ['approve', 'view_personal', 'view_pay', 'link_user', 'delete'])
    for r in ['employee_change', 'employee_document', 'vacancy']: grant('HR_ADMIN', r, 'entity', DRAFT + ['approve'])
    grant('HR_ADMIN', 'employee_separation', 'entity', DRAFT + ['approve_hr'])
    grant('HR_ADMIN', 'employee_transfer', 'entity', DRAFT + ['approve_hr'])
    grant('HR_ADMIN', 'vacancy', 'entity', ['manage'])
    grant('HR_ADMIN', 'candidate', 'entity', DRAFT + ['approve', 'manage', 'convert'])
    # Payroll: pay section only (bank, UAN, salary) — no personal identity section.
    for code in ['PAYROLL_MAKER', 'PAYROLL_CHECKER']:
        grant(code, 'employee', 'entity', VIEW + ['view_pay'])
        grant(code, 'employee_change', 'entity', VIEW)
        grant(code, 'employee_separation', 'entity', VIEW)
    grant('BENEFITS_ADMIN', 'employee', 'entity', VIEW + ['view_personal'])
    # Line manager / PM / site engineer: roster of their projects; managers approve transfers & exits and raise requisitions.
    for code in ['LINE_MANAGER', 'PROJECT_MANAGER']:
        grant(code, 'employee', 'project', VIEW)
        grant(code, 'employee_transfer', 'project', VIEW + ['approve', 'receive'])
        grant(code, 'employee_separation', 'project', VIEW + ['approve'])
        grant(code, 'vacancy', 'project', DRAFT)
    grant('SITE_ENGINEER', 'employee', 'project', VIEW)
    # Employee self-service: own record, own documents upload, personal / bank change request, resignation.
    grant('EMPLOYEE_SELF', 'employee', 'self', ['view'])
    grant('EMPLOYEE_SELF', 'employee_document', 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    grant('EMPLOYEE_SELF', 'employee_change', 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    grant('EMPLOYEE_SELF', 'employee_separation', 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    grant('EMPLOYEE_SELF', 'employee_transfer', 'self', ['view', 'list'])
    # ---- HR-10 / 11 / 13 time ----
    grant('HR_ADMIN', 'attendance', 'entity', VIEW + ['mark', 'manage'])
    grant('HR_ADMIN', 'attendance_regularization', 'entity', DRAFT + ['approve'])
    grant('HR_ADMIN', 'attendance_period', 'entity', DRAFT + ['approve'])
    grant('HR_ADMIN', 'leave_request', 'entity', DRAFT + ['approve', 'approve_hr', 'withdraw', 'manage'])
    grant('HR_ADMIN', 'overtime', 'entity', DRAFT + ['approve', 'approve_hr'])
    for code in ['PAYROLL_MAKER', 'PAYROLL_CHECKER']:
        for r in ['attendance', 'attendance_regularization', 'attendance_period', 'leave_request', 'overtime']: grant(code, r, 'entity', VIEW)
    grant('PAYROLL_CHECKER', 'attendance_period', 'entity', ['approve'])
    for code in ['LINE_MANAGER', 'PROJECT_MANAGER', 'SITE_ENGINEER']:
        grant(code, 'attendance', 'project', VIEW + ['mark'])
        grant(code, 'attendance_regularization', 'project', DRAFT + ['approve'])
        grant(code, 'overtime', 'project', DRAFT + ['approve'])
    for code in ['LINE_MANAGER', 'PROJECT_MANAGER']: grant(code, 'leave_request', 'project', VIEW + ['approve'])
    grant('EMPLOYEE_SELF', 'attendance', 'self', ['view', 'list', 'punch'])
    for r in ['attendance_regularization', 'leave_request', 'overtime']:
        grant('EMPLOYEE_SELF', r, 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    grant('EMPLOYEE_SELF', 'leave_request', 'self', ['withdraw'])
    # ---- HR-05 / 08 / 12 payroll: maker builds, checker signs off, finance approves loans / posts journals ----
    grant('PAYROLL_MAKER', 'payroll_config', 'entity', DRAFT)
    grant('PAYROLL_CHECKER', 'payroll_config', 'entity', VIEW + ['approve'])
    grant('PAYROLL_MAKER', 'payroll_run', 'entity', DRAFT + ['publish'])
    grant('PAYROLL_CHECKER', 'payroll_run', 'entity', VIEW + ['approve', 'publish'])
    grant('FINANCE_CHECKER', 'payroll_run', 'entity', VIEW + ['post', 'reverse'])
    grant('FINANCE_CHECKER', 'payroll_config', 'entity', VIEW)
    grant('HR_ADMIN', 'payroll_config', 'entity', VIEW)
    grant('HR_ADMIN', 'employee_loan', 'entity', DRAFT + ['approve'])
    grant('HR_ADMIN', 'loan_revision', 'entity', DRAFT)
    for code in ['PAYROLL_MAKER', 'PAYROLL_CHECKER']:
        grant(code, 'employee_loan', 'entity', DRAFT if code == 'PAYROLL_MAKER' else VIEW)
        grant(code, 'loan_revision', 'entity', DRAFT if code == 'PAYROLL_MAKER' else VIEW + ['approve'])
    grant('FINANCE_CHECKER', 'employee_loan', 'entity', VIEW + ['approve', 'disburse'])
    grant('FINANCE_CHECKER', 'loan_revision', 'entity', VIEW + ['approve'])
    grant('EMPLOYEE_SELF', 'employee_loan', 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    grant('EMPLOYEE_SELF', 'loan_revision', 'self', ['view', 'list'])
    # ---- HR-03 / 06 claims: employee claims, manager approves, finance decides line amounts and settles ----
    grant('EMPLOYEE_SELF', 'expense_claim', 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    for code in ['LINE_MANAGER', 'PROJECT_MANAGER']: grant(code, 'expense_claim', 'project', VIEW + ['approve'])
    grant('HR_ADMIN', 'expense_claim', 'entity', DRAFT + ['approve', 'configure'])
    grant('FINANCE_CHECKER', 'expense_claim', 'entity', VIEW + ['approve_finance', 'settle'])
    for code in ['PAYROLL_MAKER', 'PAYROLL_CHECKER']: grant(code, 'expense_claim', 'entity', VIEW)
    # ---- HR-07 insurance: benefits admin keeps members & dependants (restricted); HR approves the policy ----
    grant('BENEFITS_ADMIN', 'insurance_policy', 'entity', DRAFT + ['enroll', 'view_dependants'])
    grant('HR_ADMIN', 'insurance_policy', 'entity', DRAFT + ['approve', 'enroll', 'view_dependants'])
    grant('FINANCE_CHECKER', 'insurance_policy', 'entity', VIEW)
    # ---- HR-09 evaluation: HR runs cycles & calibration; reviewers act through the evaluation itself ----
    grant('HR_ADMIN', 'review_cycle', 'entity', DRAFT + ['approve'])
    # ---- HR-15 / 16 MIS: entity-level roles only; payroll figures need view_payroll ----
    grant('HR_ADMIN', 'hr_mis', 'entity', VIEW + ['view_payroll'])
    grant('PAYROLL_CHECKER', 'hr_mis', 'entity', VIEW + ['view_payroll'])
    grant('MANAGEMENT_VIEWER', 'hr_mis', 'entity', ['view_payroll'])
    # ---- HR-17 R&R: case officer registers & tracks; PM verifies & approves allotments; org admin authorises overrides ----
    grant('REDEVELOPMENT_OFFICER', 'tenant_case', 'project', DRAFT + ['manage', 'view_pii'])
    grant('REDEVELOPMENT_OFFICER', 'tenant_allotment', 'project', DRAFT + ['handover'])
    grant('PROJECT_MANAGER', 'tenant_case', 'project', VIEW + ['approve', 'view_pii'])
    grant('PROJECT_MANAGER', 'tenant_allotment', 'project', VIEW + ['approve', 'revoke'])
    grant('ORG_ADMIN', 'tenant_allotment', 'entity', VIEW + ['approve_override'])
    grant('ORG_ADMIN', 'tenant_case', 'entity', VIEW)
    # ---- HR-18 parking: property admin keeps bays & requests; admin (HR) confirms / extends; staff request their own ----
    grant('PARKING_OPERATOR', 'parking_allocation', 'entity', DRAFT + ['manage', 'release'])
    grant('REDEVELOPMENT_OFFICER', 'parking_allocation', 'project', DRAFT)  # E2E-06: bay request for an allotted R&R household
    grant('HR_ADMIN', 'parking_allocation', 'entity', DRAFT + ['approve', 'manage', 'release'])
    grant('EMPLOYEE_SELF', 'parking_allocation', 'self', ['view', 'list', 'create_draft', 'edit_draft', 'submit'])
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES - {'candidate', 'insurance_policy'}: grant(code, r, 'entity', VIEW)


def register(router):
    from .api import EmployeeViewSet, ChangeViewSet, SeparationViewSet, DocumentViewSet, TransferViewSet, VacancyViewSet, CandidateViewSet
    router.register('employees', EmployeeViewSet, basename='employee')
    router.register('employee-changes', ChangeViewSet, basename='employee-change')
    router.register('employee-exits', SeparationViewSet, basename='employee-exit')
    router.register('employee-documents', DocumentViewSet, basename='employee-document')
    router.register('employee-transfers', TransferViewSet, basename='employee-transfer')
    router.register('vacancies', VacancyViewSet, basename='vacancy')
    router.register('candidates', CandidateViewSet, basename='candidate')
    from .time_api import (AttendanceViewSet, RegularizationViewSet, PeriodViewSet, LeaveViewSet, LeaveBalanceViewSet, OvertimeViewSet, TimeSetupViewSet)
    router.register('attendance', AttendanceViewSet, basename='attendance')
    router.register('attendance-regularizations', RegularizationViewSet, basename='attendance-regularization')
    router.register('attendance-periods', PeriodViewSet, basename='attendance-period')
    router.register('leave-requests', LeaveViewSet, basename='leave-request')
    router.register('leave-balances', LeaveBalanceViewSet, basename='leave-balance')
    router.register('overtime-claims', OvertimeViewSet, basename='overtime-claim')
    router.register('hr-time-setup', TimeSetupViewSet, basename='hr-time-setup')
    from .payroll_api import PayrollConfigViewSet, LoanViewSet, LoanRevisionViewSet, PayrollRunViewSet, PayslipViewSet
    router.register('payroll-configs', PayrollConfigViewSet, basename='payroll-config')
    router.register('employee-loans', LoanViewSet, basename='employee-loan')
    router.register('loan-revisions', LoanRevisionViewSet, basename='loan-revision')
    router.register('payroll-runs', PayrollRunViewSet, basename='payroll-run')
    router.register('payslips', PayslipViewSet, basename='payslip')
    from .benefits_api import ExpenseClaimViewSet, InsurancePolicyViewSet, ReviewCycleViewSet, EvaluationViewSet
    router.register('expense-claims', ExpenseClaimViewSet, basename='expense-claim')
    router.register('insurance-policies', InsurancePolicyViewSet, basename='insurance-policy')
    router.register('review-cycles', ReviewCycleViewSet, basename='review-cycle')
    router.register('evaluations', EvaluationViewSet, basename='evaluation')
    from .property_api import TenantCaseViewSet, RehabUnitViewSet, AllotmentViewSet, ParkingViewSet
    from .insights import HrMisViewSet, HrDashboardViewSet
    router.register('tenant-cases', TenantCaseViewSet, basename='tenant-case')
    router.register('rehab-units', RehabUnitViewSet, basename='rehab-unit')
    router.register('tenant-allotments', AllotmentViewSet, basename='tenant-allotment')
    router.register('parking', ParkingViewSet, basename='parking')
    router.register('hr-mis', HrMisViewSet, basename='hr-mis')
    router.register('hr-dashboard', HrDashboardViewSet, basename='hr-dashboard')
    from .workreport_api import WorkReportViewSet
    router.register('work-reports', WorkReportViewSet, basename='work-report')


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
        for r, a in RoleGrant.objects.filter(resource__in=RESOURCES).exclude(scope='self').values_list('resource', 'action').distinct():
            RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN', resource=r, action=a, defaults={'scope': 'entity'})
        for org in Organisation.objects.all():
            for dtype, (name, stages) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org, doc_type=dtype).exists(): continue
                t = ApprovalTemplate.objects.create(org=org, doc_type=dtype, version=1, name=name)
                for i, (sname, roles, act, *rest) in enumerate(stages, start=1):
                    ApprovalStage.objects.create(template=t, sequence=i, name=sname, roles=roles, action=act, sla_hours=48,
                                                 min_amount=rest[0] if rest else None)
        # one QR, every module (QR-05): the site QR opens attendance check-in
        from qr.models import QrActionRoute
        QrActionRoute.objects.get_or_create(key='hr_punch', defaults={'label': 'Attendance check-in', 'label_hi': 'हाज़िरी', 'icon': 'clock',
                                                                      'web_route': '/hr/attendance/punch?qr={qr}', 'resource': 'attendance',
                                                                      'action': 'punch', 'sort': 3})
