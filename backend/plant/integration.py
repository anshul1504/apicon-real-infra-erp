"""Explicit Plant & Machinery integration points (roles, routes, approval templates, attachments)."""
from .models import Machine, MachineSpec, MachineBooking, MeterReset, MachineLog, MachineDowntime, FuelIssue, RepairJob, ServiceRecord, MachineWorkOrder

EDIT = {'draft', 'returned', 'rejected'}
# Attachments: hire agreement / RC / insurance / load-test & fitness certificates; spec sheet & load chart; meter photo; job card & invoices.
OWNERS = {'plant.machine': (Machine, EDIT | {'active'}), 'plant.machinespec': (MachineSpec, EDIT),
          'plant.machinebooking': (MachineBooking, EDIT | {'confirmed', 'in_review'}), 'plant.meterreset': (MeterReset, EDIT),
          'plant.machinelog': (MachineLog, EDIT), 'plant.machinedowntime': (MachineDowntime, {'open'}), 'plant.fuelissue': (FuelIssue, EDIT),
          'plant.repairjob': (RepairJob, EDIT | {'approved', 'in_progress', 'completed'}), 'plant.servicerecord': (ServiceRecord, EDIT),
          'plant.machineworkorder': (MachineWorkOrder, EDIT | {'approved', 'dispatched'})}
PATHS = {'machine': '/plant/machines/{}', 'machine_spec': '/plant/specs/{}', 'machine_booking': '/plant/schedule/{}', 'machine_meter': '/plant/meter-resets/{}',
         'machine_log': '/plant/fuel/{}', 'machine_downtime': '/plant/downtime/{}', 'machine_fuel': '/plant/fuel-issue/{}', 'machine_repair': '/plant/repairs/{}',
         'machine_service': '/plant/servicing/{}', 'machine_work_order': '/plant/work-orders/{}'}
RESOURCES = set(PATHS)
TEMPLATES = {'MCH': ('Machine activation (ownership / hire evidence)', ['PROJECT_MANAGER'], 'approve'),
             'MSP': ('Machine specification verification', ['MAINTENANCE_CHECKER'], 'approve'),
             'MBK': ('Booking outside hire agreement (exception)', ['PROJECT_MANAGER'], 'approve'),
             'MMR': ('Meter reset / correction review', ['MAINTENANCE_CHECKER'], 'approve'),
             'MLG': ('Machine daily log verification', ['SITE_ENGINEER'], 'approve'),
             'MDT': ('Return to service', ['MAINTENANCE_CHECKER'], 'approve'),
             'MFI': ('Fuel issue approval', ['STORE_CHECKER'], 'approve'),
             'MRJ': ('Repair estimate approval', ['PROJECT_MANAGER'], 'approve'),
             'MSV': ('Service completion verification', ['MAINTENANCE_CHECKER'], 'approve'),
             'MWO': ('Machine work order approval', ['PROJECT_MANAGER'], 'approve')}

VIEW = ['list', 'view', 'export']
DRAFT = VIEW + ['create_draft', 'edit_draft', 'submit']


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # Plant dispatcher = SRS plant admin / dispatcher / coordinator: fleet master, specs, scheduling, work orders, repairs, services.
    grant('PLANT_DISPATCHER', 'machine', 'project', DRAFT + ['maintain', 'renew', 'retire'])
    grant('PLANT_DISPATCHER', 'machine_spec', 'project', DRAFT)
    grant('PLANT_DISPATCHER', 'machine_booking', 'project', DRAFT + ['confirm', 'dispatch'])
    grant('PLANT_DISPATCHER', 'machine_work_order', 'project', DRAFT + ['dispatch', 'close'])
    grant('PLANT_DISPATCHER', 'machine_repair', 'project', DRAFT + ['work'])
    grant('PLANT_DISPATCHER', 'machine_service', 'project', DRAFT)
    for r in ['machine_log', 'machine_meter', 'machine_downtime']: grant('PLANT_DISPATCHER', r, 'project', DRAFT)
    grant('PLANT_DISPATCHER', 'machine_fuel', 'project', VIEW)
    # Machine operator: daily log, meter reset request, breakdown report; sees own machine, bookings and fuel.
    grant('MACHINE_OPERATOR', 'machine_log', 'project', DRAFT)
    grant('MACHINE_OPERATOR', 'machine_meter', 'project', DRAFT)
    grant('MACHINE_OPERATOR', 'machine_downtime', 'project', DRAFT)
    for r in ['machine', 'machine_spec', 'machine_booking', 'machine_fuel', 'machine_work_order', 'machine_service']: grant('MACHINE_OPERATOR', r, 'project', VIEW)
    # Maintenance checker (plant engineer): verifies specs, meter resets, return to service, services; closes repairs.
    grant('MAINTENANCE_CHECKER', 'machine_spec', 'project', VIEW + ['approve'])
    grant('MAINTENANCE_CHECKER', 'machine_meter', 'project', VIEW + ['approve'])
    grant('MAINTENANCE_CHECKER', 'machine_downtime', 'project', DRAFT + ['approve'])
    grant('MAINTENANCE_CHECKER', 'machine_service', 'project', VIEW + ['approve'])
    grant('MAINTENANCE_CHECKER', 'machine_repair', 'project', DRAFT + ['work', 'verify'])
    for r in ['machine', 'machine_booking', 'machine_log', 'machine_fuel', 'machine_work_order']: grant('MAINTENANCE_CHECKER', r, 'project', VIEW)
    # Site engineer (supervisor): verifies daily logs, requests machines, reports breakdowns.
    grant('SITE_ENGINEER', 'machine_log', 'project', VIEW + ['approve'])
    grant('SITE_ENGINEER', 'machine_booking', 'project', DRAFT)
    grant('SITE_ENGINEER', 'machine_downtime', 'project', DRAFT)
    for r in ['machine', 'machine_spec', 'machine_work_order', 'machine_fuel', 'machine_repair', 'machine_service']: grant('SITE_ENGINEER', r, 'project', VIEW)
    # PM: activates machines, approves rental exceptions, repair estimates and work orders.
    for r in ['machine', 'machine_booking', 'machine_repair', 'machine_work_order']: grant('PROJECT_MANAGER', r, 'project', VIEW + ['approve'])
    for r in ['machine_spec', 'machine_log', 'machine_meter', 'machine_downtime', 'machine_fuel', 'machine_service']: grant('PROJECT_MANAGER', r, 'project', VIEW)
    # Stores: fuel issue (keeper drafts, checker approves = single inventory debit); keeper issues spares to repairs.
    grant('STORE_KEEPER', 'machine_fuel', 'project', DRAFT)
    grant('STORE_KEEPER', 'machine_repair', 'project', VIEW + ['issue_parts'])
    grant('STORE_KEEPER', 'machine', 'project', VIEW)
    grant('STORE_CHECKER', 'machine_fuel', 'project', VIEW + ['approve'])
    grant('STORE_CHECKER', 'machine', 'project', VIEW)
    for code in ['FINANCE_CHECKER', 'ACCOUNTANT', 'AP_AR_MAKER']:
        for r in ['machine', 'machine_work_order', 'machine_fuel', 'machine_repair', 'machine_service']: grant(code, r, 'entity', VIEW)
    for code in ['MANAGEMENT_VIEWER', 'AUDITOR']:
        for r in RESOURCES: grant(code, r, 'entity', VIEW)


def register(router):
    from .api import (MachineViewSet, SpecViewSet, BookingViewSet, ResetViewSet, LogViewSet, DowntimeViewSet, FuelViewSet, RepairViewSet, ServiceViewSet,
                      WorkOrderViewSet)
    router.register('machines', MachineViewSet, basename='machine')
    router.register('machine-specs', SpecViewSet, basename='machine-spec')
    router.register('machine-bookings', BookingViewSet, basename='machine-booking')
    router.register('machine-meter-resets', ResetViewSet, basename='machine-meter-reset')
    router.register('machine-logs', LogViewSet, basename='machine-log')
    router.register('machine-downtime', DowntimeViewSet, basename='machine-downtime')
    router.register('machine-fuel', FuelViewSet, basename='machine-fuel')
    router.register('machine-repairs', RepairViewSet, basename='machine-repair')
    router.register('machine-services', ServiceViewSet, basename='machine-service')
    router.register('machine-work-orders', WorkOrderViewSet, basename='machine-work-order')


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
