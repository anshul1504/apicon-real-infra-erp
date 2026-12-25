"""Explicit Security & Guards integration points (roles, routes, attachments). No approval workflow: gate logs are
operational; incidents close with the action taken by the security officer or project manager."""
from .models import CourierEntry, Incident, VehicleEntry, VisitorEntry

# Attachments: visitor photo / ID, challan & load photos at the gate, incident photos / FIR copy.
OWNERS = {'security.visitorentry': (VisitorEntry, {'expected', 'in', 'out'}), 'security.courierentry': (CourierEntry, {'received', 'dispatched', 'handed_over', 'delivered'}), 'security.vehicleentry': (VehicleEntry, {'in', 'out'}),
          'security.incident': (Incident, {'open', 'investigating', 'closed'})}
PATHS = {'visitor_entry': '/security/visitors?id={}', 'vehicle_entry': '/security/vehicles?id={}', 'security_incident': '/security/incidents/{}', 'courier_entry': '/security/courier?id={}'}
RESOURCES = {'security_post', 'security_guard', 'guard_duty', 'visitor_entry', 'vehicle_entry', 'patrol_round', 'security_incident', 'security_mis', 'courier_entry'}

VIEW = ['list', 'view', 'export']
GATE = ['create', 'checkout', 'edit', 'edit_draft']  # edit_draft = may attach photos / challans


def extend_roles(roles):
    roles.setdefault('SECURITY_OFFICER', ('Security officer', False, False,
                                          'Runs site security: posts, guards, duty roster, gate registers, patrols and incidents.', {}))
    roles.setdefault('SECURITY_GUARD', ('Security guard', False, False,
                                        'Gate duty: visitor and vehicle in/out, patrol scans, reports incidents.', {}))

    roles.setdefault('RECEPTIONIST', ('Receptionist', False, False,
                                      'Front desk: expected and walk-in visitors, visitor pass, courier / dak inward and outward.', {}))

    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # Security officer / supervisor: everything for the projects given.
    for r in ['security_post', 'security_guard']: grant('SECURITY_OFFICER', r, 'project', VIEW + ['create', 'edit'])
    grant('SECURITY_OFFICER', 'guard_duty', 'project', VIEW + ['create', 'edit', 'mark'])
    for r in ['visitor_entry', 'vehicle_entry']: grant('SECURITY_OFFICER', r, 'project', VIEW + GATE)
    grant('SECURITY_OFFICER', 'patrol_round', 'project', VIEW + ['create'])
    grant('SECURITY_OFFICER', 'security_incident', 'project', VIEW + ['create', 'edit', 'edit_draft', 'investigate', 'close'])
    grant('SECURITY_OFFICER', 'security_mis', 'project', VIEW)
    # Guard at the gate: logs in/out, scans patrol points, marks own duty, reports incidents.
    for r in ['security_post', 'security_guard']: grant('SECURITY_GUARD', r, 'project', ['list', 'view'])
    grant('SECURITY_GUARD', 'guard_duty', 'project', ['list', 'view', 'mark'])
    for r in ['visitor_entry', 'vehicle_entry']: grant('SECURITY_GUARD', r, 'project', ['list', 'view', 'create', 'checkout', 'edit_draft'])
    grant('SECURITY_GUARD', 'patrol_round', 'project', ['list', 'view', 'create'])
    grant('SECURITY_GUARD', 'security_incident', 'project', ['list', 'view', 'create', 'edit_draft'])
    # Receptionist (head office, company-wide): visitors and courier; sees posts for the gate list.
    grant('RECEPTIONIST', 'visitor_entry', 'entity', VIEW + GATE)
    grant('RECEPTIONIST', 'courier_entry', 'entity', VIEW + ['create', 'edit', 'edit_draft', 'handover'])
    grant('RECEPTIONIST', 'security_post', 'entity', ['list', 'view'])
    grant('RECEPTIONIST', 'security_mis', 'entity', ['list', 'view'])
    grant('SECURITY_OFFICER', 'courier_entry', 'project', VIEW + ['create', 'edit', 'edit_draft', 'handover'])
    # Project manager: sees the site's security and closes incidents; store keeper sees vehicles for material.
    for r in RESOURCES: grant('PROJECT_MANAGER', r, 'project', VIEW)
    grant('PROJECT_MANAGER', 'security_incident', 'project', ['create', 'edit_draft', 'investigate', 'close'])
    grant('STORE_KEEPER', 'vehicle_entry', 'project', VIEW)
    # Company admin sets up posts and guards company-wide; management reads everything.
    for r in RESOURCES:
        grant('ORG_ADMIN', r, 'entity', VIEW)
        grant('MANAGEMENT_VIEWER', r, 'entity', VIEW)
    for r in ['security_post', 'security_guard']: grant('ORG_ADMIN', r, 'entity', ['create', 'edit'])
    grant('ORG_ADMIN', 'guard_duty', 'entity', ['create', 'edit', 'mark'])


def register(router):
    from . import api
    router.register('security/posts', api.PostViewSet, basename='security-post')
    router.register('security/guards', api.GuardViewSet, basename='security-guard')
    router.register('security/duties', api.DutyViewSet, basename='guard-duty')
    router.register('security/visitors', api.VisitorViewSet, basename='visitor-entry')
    router.register('security/vehicles', api.VehicleViewSet, basename='vehicle-entry')
    router.register('security/patrols', api.PatrolViewSet, basename='patrol-round')
    router.register('security/incidents', api.IncidentViewSet, basename='security-incident')
    router.register('security/couriers', api.CourierViewSet, basename='courier-entry')
    router.register('security/dashboard', api.DashboardViewSet, basename='security-dashboard')
