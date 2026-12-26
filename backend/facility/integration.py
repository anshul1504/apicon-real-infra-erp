"""Facility O&M roles and routes. Records are company (entity) wide: a facility team is small and shares one counter / lift."""
RESOURCES = {'facility', 'lift_log', 'lift_breakdown', 'ticket_shift', 'ticket_check', 'mess_entry'}
VIEW = ['list', 'view', 'export']


def extend_roles(roles):
    roles.setdefault('LIFT_OPERATOR', ('Lift operator', False, False, 'Lift logbook: shift start with safety checklist, trips, close; reports breakdowns.', {}))
    roles.setdefault('TICKET_COLLECTOR', ('Ticket collector', False, False, 'Ticket counter: opens a shift with the first ticket no., closes with cash and UPI.', {}))
    roles.setdefault('TICKET_CHECKER', ('Ticket checker', False, False, 'Checks tickets on the facility, records passengers without ticket and fines.', {}))
    roles.setdefault('MAINTENANCE_TECH', ('Maintenance technician', False, False, 'Attends and fixes lift / facility breakdowns; sees the lift logbook.', {}))
    roles.setdefault('MESS_INCHARGE', ('Mess / kitchen in-charge', False, False, 'Daily menu, headcount and kitchen cost per meal.', {}))
    roles.setdefault('FACILITY_MANAGER', ('Facility manager', False, False, 'Sets up facilities and lifts, verifies ticket cash, sees everything in Facility O&M.', {}))

    def grant(code, resource, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = ('entity', sorted(set((cur[1] if cur else []) + actions)))

    grant('LIFT_OPERATOR', 'facility', ['list', 'view'])
    grant('LIFT_OPERATOR', 'lift_log', ['list', 'view', 'create', 'close'])
    grant('LIFT_OPERATOR', 'lift_breakdown', ['list', 'view', 'create'])
    grant('TICKET_COLLECTOR', 'facility', ['list', 'view'])
    grant('TICKET_COLLECTOR', 'ticket_shift', ['list', 'view', 'create', 'close'])
    grant('TICKET_CHECKER', 'facility', ['list', 'view'])
    grant('TICKET_CHECKER', 'ticket_check', ['list', 'view', 'create'])
    grant('TICKET_CHECKER', 'ticket_shift', ['list', 'view'])
    grant('MAINTENANCE_TECH', 'facility', ['list', 'view'])
    grant('MAINTENANCE_TECH', 'lift_log', ['list', 'view'])
    grant('MAINTENANCE_TECH', 'lift_breakdown', ['list', 'view', 'create', 'attend', 'fix'])
    grant('MESS_INCHARGE', 'mess_entry', ['list', 'view', 'create', 'edit'])
    grant('MESS_INCHARGE', 'facility', ['list', 'view'])
    for r in RESOURCES:
        grant('FACILITY_MANAGER', r, VIEW)
        grant('MANAGEMENT_VIEWER', r, VIEW)
        grant('ORG_ADMIN', r, VIEW)
    for code in ['FACILITY_MANAGER', 'ORG_ADMIN']:
        grant(code, 'facility', ['create', 'edit'])
        grant(code, 'ticket_shift', ['verify'])
        grant(code, 'lift_breakdown', ['attend', 'fix'])
        grant(code, 'mess_entry', ['create', 'edit'])


def register(router):
    from . import api
    router.register('facility', api.FacilityViewSet, basename='facility')
