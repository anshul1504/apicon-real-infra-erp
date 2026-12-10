"""Explicit HR integration points (roles, routes, approval templates, attachments)."""
from .models import Employee, EmployeeChange, Separation, EmployeeDocument, Transfer, Vacancy, Candidate

EDIT = {'draft', 'returned', 'rejected'}
# Attachments: employee photo / joining kit; change evidence; resignation letter & no-dues; scanned HR documents; resumes & offer letters.
OWNERS = {'hr.employee': (Employee, EDIT | {'active', 'notice'}), 'hr.employeechange': (EmployeeChange, EDIT),
          'hr.separation': (Separation, EDIT | {'in_review'}), 'hr.employeedocument': (EmployeeDocument, EDIT),
          'hr.transfer': (Transfer, EDIT), 'hr.vacancy': (Vacancy, EDIT), 'hr.candidate': (Candidate, EDIT)}
PATHS = {'employee': '/hr/employees/{}', 'employee_change': '/hr/changes/{}', 'employee_separation': '/hr/exits/{}',
         'employee_document': '/hr/documents/{}', 'employee_transfer': '/hr/transfers/{}', 'vacancy': '/hr/vacancies/{}', 'candidate': '/hr/candidates/{}'}
RESOURCES = set(PATHS)
# doc type: (name, [(stage name, roles, action)])
TEMPLATES = {'EMP': ('Employee activation', [('HR verification', ['HR_ADMIN'], 'approve')]),
             'ECH': ('Employee change (effective dated)', [('HR approval', ['HR_ADMIN'], 'approve')]),
             'SEP': ('Exit / offboarding', [('Reporting manager', ['LINE_MANAGER', 'PROJECT_MANAGER'], 'approve'), ('HR approval', ['HR_ADMIN'], 'approve_hr')]),
             'EDC': ('HR document verification', [('HR verification', ['HR_ADMIN'], 'approve')]),
             'TRF': ('Transfer / deputation', [('Releasing manager', ['LINE_MANAGER', 'PROJECT_MANAGER'], 'approve'),
                                               ('Receiving manager', ['LINE_MANAGER', 'PROJECT_MANAGER'], 'receive'),
                                               ('HR approval', ['HR_ADMIN'], 'approve_hr')]),
             'VAC': ('Manpower requisition', [('HR approval', ['HR_ADMIN'], 'approve')]),
             'OFR': ('Offer approval', [('HR approval', ['HR_ADMIN'], 'approve')])}

VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # HR admin: whole company master, changes, exits, documents, transfers, recruitment; sees personal and pay sections.
    grant('HR_ADMIN', 'employee', 'entity', DRAFT + ['approve', 'view_personal', 'view_pay', 'link_user'])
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
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES - {'candidate'}: grant(code, r, 'entity', VIEW)


def register(router):
    from .api import EmployeeViewSet, ChangeViewSet, SeparationViewSet, DocumentViewSet, TransferViewSet, VacancyViewSet, CandidateViewSet
    router.register('employees', EmployeeViewSet, basename='employee')
    router.register('employee-changes', ChangeViewSet, basename='employee-change')
    router.register('employee-exits', SeparationViewSet, basename='employee-exit')
    router.register('employee-documents', DocumentViewSet, basename='employee-document')
    router.register('employee-transfers', TransferViewSet, basename='employee-transfer')
    router.register('vacancies', VacancyViewSet, basename='vacancy')
    router.register('candidates', CandidateViewSet, basename='candidate')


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
                for i, (sname, roles, act) in enumerate(stages, start=1):
                    ApprovalStage.objects.create(template=t, sequence=i, name=sname, roles=roles, action=act, sla_hours=48)
