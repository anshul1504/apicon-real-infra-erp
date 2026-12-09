"""Explicit Sales & Client Billing integration points (roles, routes, approval templates, inbox links)."""
from .models import SalesOrder, ClientMeasurement, RaBill, ClientCertificate, ClientReceipt

EDIT = {'draft', 'returned', 'rejected'}
# Attachment owners: approved bills still take the forwarding letter / supporting annexures until dispatched (then frozen in the packet).
OWNERS = {'sales.salesorder': (SalesOrder, EDIT), 'sales.clientmeasurement': (ClientMeasurement, EDIT), 'sales.rabill': (RaBill, EDIT | {'approved'}),
          'sales.clientcertificate': (ClientCertificate, EDIT), 'sales.clientreceipt': (ClientReceipt, EDIT)}
PATHS = {'sales_order': '/sales/orders/{}', 'client_measurement': '/sales/measurements/{}', 'ra_bill': '/sales/running-bills/{}',
         'client_certificate': '/sales/certified/{}', 'client_receipt': '/sales/collections/{}'}
RESOURCES = {'sales_order', 'client_measurement', 'ra_bill', 'client_certificate', 'client_receipt', 'sales_mis'}
TEMPLATES = {'SO': ('Sales order approval', ['PROJECT_MANAGER'], 'approve'),
             'JMR': ('Joint measurement verification', ['MEASUREMENT_CHECKER', 'PROJECT_MANAGER'], 'approve'),
             'RAB': ('RA bill review', ['PROJECT_MANAGER'], 'approve'),
             'CCB': ('Client certificate confirmation', ['FINANCE_CHECKER'], 'approve'),
             'CRC': ('Receipt posting', ['FINANCE_CHECKER'], 'approve'),
             'CRV': ('Receipt reversal', ['FINANCE_CHECKER'], 'approve')}

VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # Billing engineer: orders, joint measurements, RA bills, submission packets and certificate entry.
    for r in ['sales_order', 'client_measurement', 'ra_bill', 'client_certificate']: grant('BILLING_ENGINEER', r, 'project', DRAFT)
    grant('BILLING_ENGINEER', 'ra_bill', 'project', ['dispatch'])
    grant('BILLING_ENGINEER', 'client_receipt', 'project', VIEW)
    grant('BILLING_ENGINEER', 'sales_mis', 'project', VIEW)
    # Sales executive: order punching and follow-up visibility.
    grant('SALES_EXECUTIVE', 'sales_order', 'project', DRAFT)
    for r in ['client_measurement', 'ra_bill', 'client_certificate', 'sales_mis']: grant('SALES_EXECUTIVE', r, 'project', VIEW)
    # Project manager approves orders, verifies measurements and reviews bills; dispatches when the billing engineer is absent.
    for r in ['sales_order', 'client_measurement', 'ra_bill']: grant('PROJECT_MANAGER', r, 'project', VIEW + ['approve'])
    grant('PROJECT_MANAGER', 'client_measurement', 'project', ['create_draft', 'edit_draft', 'submit'])
    grant('PROJECT_MANAGER', 'ra_bill', 'project', ['dispatch'])
    for r in ['client_certificate', 'client_receipt', 'sales_mis']: grant('PROJECT_MANAGER', r, 'project', VIEW)
    grant('MEASUREMENT_CHECKER', 'client_measurement', 'project', VIEW + ['approve'])
    grant('MEASUREMENT_CHECKER', 'ra_bill', 'project', VIEW)
    grant('SITE_ENGINEER', 'client_measurement', 'project', DRAFT)
    grant('SITE_ENGINEER', 'sales_order', 'project', ['list', 'view'])
    # AR maker records receipts and reversal requests; finance checker confirms certificates, posts, reconciles and applies credit.
    grant('AP_AR_MAKER', 'client_receipt', 'entity', DRAFT)
    for r in ['sales_order', 'ra_bill', 'client_certificate', 'sales_mis']: grant('AP_AR_MAKER', r, 'entity', VIEW)
    grant('FINANCE_CHECKER', 'client_certificate', 'entity', VIEW + ['approve'])
    grant('FINANCE_CHECKER', 'client_receipt', 'entity', VIEW + ['approve', 'reconcile', 'credit'])
    for r in ['sales_order', 'client_measurement', 'ra_bill', 'sales_mis']: grant('FINANCE_CHECKER', r, 'entity', VIEW)
    grant('PMO_PLANNER', 'sales_mis', 'project', VIEW)
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR', 'ACCOUNTANT']:
        for r in RESOURCES: grant(code, r, 'entity', VIEW)


def register(router):
    from .api import SalesOrderViewSet, MeasurementViewSet, RaBillViewSet, CertificateViewSet, ReceiptViewSet, SalesMisViewSet
    router.register('sales-orders', SalesOrderViewSet, basename='sales-order')
    router.register('client-measurements', MeasurementViewSet, basename='client-measurement')
    router.register('ra-bills', RaBillViewSet, basename='ra-bill')
    router.register('client-certificates', CertificateViewSet, basename='client-certificate')
    router.register('client-receipts', ReceiptViewSet, basename='client-receipt')
    router.register('sales-mis', SalesMisViewSet, basename='sales-mis')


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
