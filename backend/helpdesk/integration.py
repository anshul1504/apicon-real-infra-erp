"""Explicit IT helpdesk integration points (roles, routes, approval template, attachments)."""
from .models import Ticket

VIEW = ['list', 'view']
OWNERS = {'helpdesk.ticket': (Ticket, {'open', 'in_progress', 'resolved'})}  # screenshots / logs while the ticket is being worked
PATHS = {'it_ticket': '/helpdesk/tickets/{}', 'access_request': '/helpdesk/access/{}'}
NON_RECORD = {'system_health'}
RESOURCES = set(PATHS) | NON_RECORD
# Access is granted only by a company administrator through the IAM dated-assignment rules (never by IT support).
TEMPLATES = {'ACR': ('Access request', [('Company administrator', ['ORG_ADMIN'], 'approve')])}


def extend_roles(roles):
    def grant(code, resource, scope, actions):
        cur = roles[code][4].get(resource)
        roles[code][4][resource] = (scope, sorted(set((cur[1] if cur else []) + actions)))

    # IT support: every ticket of the company, health telemetry, SLA settings; no business resources at all (IT-06).
    grant('IT_SUPPORT', 'it_ticket', 'entity', VIEW + ['export', 'work', 'assign', 'configure'])
    grant('IT_SUPPORT', 'system_health', 'entity', ['view', 'convert'])
    grant('IT_SUPPORT', 'access_request', 'entity', VIEW)
    # Company administrator approves access and can read the desk and health.
    grant('ORG_ADMIN', 'access_request', 'entity', VIEW + ['approve'])
    grant('ORG_ADMIN', 'it_ticket', 'entity', VIEW + ['export'])
    grant('ORG_ADMIN', 'system_health', 'entity', ['view'])


def register(router):
    from .api import TicketViewSet, AccessRequestViewSet, HealthViewSet
    router.register('it-tickets', TicketViewSet, basename='it-ticket')
    router.register('access-requests', AccessRequestViewSet, basename='access-request')
    router.register('system-health', HealthViewSet, basename='system-health')


def sync():
    """Idempotent role + grant + approval-template sync for existing databases; never touches tickets or assignments."""
    from django.db import transaction
    from iam.catalogue import ROLES
    from iam.models import Role, RoleGrant
    from core.models import Organisation
    from workflow.models import ApprovalTemplate, ApprovalStage
    with transaction.atomic():
        name, priv, ext, desc, _ = ROLES['IT_SUPPORT']
        Role.objects.update_or_create(code='IT_SUPPORT', defaults={'name': name, 'is_privileged': priv, 'is_external': ext, 'description': desc})
        for code, (_, _, _, _, grants) in ROLES.items():
            for resource, (scope, actions) in grants.items():
                if resource not in RESOURCES: continue
                for act in actions: RoleGrant.objects.update_or_create(role_id=code, resource=resource, action=act, defaults={'scope': scope})
        for r, a in RoleGrant.objects.filter(resource__in=RESOURCES).values_list('resource', 'action').distinct():
            RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN', resource=r, action=a, defaults={'scope': 'entity'})
        for org in Organisation.objects.all():
            for dtype, (tname, stages) in TEMPLATES.items():
                if ApprovalTemplate.objects.filter(org=org, doc_type=dtype).exists(): continue
                t = ApprovalTemplate.objects.create(org=org, doc_type=dtype, version=1, name=tname)
                for i, (sname, sroles, act, *rest) in enumerate(stages, start=1):
                    ApprovalStage.objects.create(template=t, sequence=i, name=sname, roles=sroles, action=act, sla_hours=48,
                                                 min_amount=rest[0] if rest else None)
