"""⭐ POL-02 policy renewal reminders + calendar.

Every running policy shows on the BridgeLink calendar on its expiry date (for people who can see the register), and the people
responsible get an in-app notification — mailed per their notification settings — at 60, 30, 15, 7, 3, 1 and 0 days before
expiry, then weekly while it stays expired (up to 8 weeks). One notification per policy per milestone.

Who is told: asset custodian, accountant, finance checker and company admin for every policy; plus HR admin and benefits admin
for employee policies (WC/EC, mediclaim, group accident, gratuity); plus plant dispatcher for vehicles / machines; plus the
project's PM when the policy is tied to a project. If nobody holds those roles, the super admin is told."""
import datetime as dt

MILESTONES = (60, 30, 15, 7, 3, 1, 0)
EMPLOYEE_KINDS = {'employees_compensation', 'group_mediclaim', 'group_accident', 'gratuity'}
BASE_ROLES = ['ASSET_CUSTODIAN', 'ACCOUNTANT', 'FINANCE_CHECKER', 'ORG_ADMIN']


def bucket(days_left):
    if days_left in MILESTONES: return f'{days_left}d'
    if days_left < 0 and -days_left % 7 == 0 and -days_left <= 56: return f'over{-days_left}d'
    return None


def roles_for(p):
    roles = list(BASE_ROLES)
    if p.kind in EMPLOYEE_KINDS: roles += ['HR_ADMIN', 'BENEFITS_ADMIN']
    if p.kind == 'motor': roles += ['PLANT_DISPATCHER']
    return roles


def recipients(p, on):
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    from iam.models import RoleAssignment
    active = RoleAssignment.objects.filter(RoleAssignment.active_q(on), entity_id=p.entity_id)
    ids = set(active.filter(role_id__in=roles_for(p)).values_list('user_id', flat=True))
    if p.project_id:
        ids |= set(active.filter(role_id='PROJECT_MANAGER').filter(Q(all_projects=True) | Q(projects=p.project_id)).values_list('user_id', flat=True))
    users = list(get_user_model().objects.filter(pk__in=ids, is_active=True, party_id__isnull=True))
    if not users:
        sa = active.filter(role_id='SUPER_ADMIN').values_list('user_id', flat=True)
        users = list(get_user_model().objects.filter(Q(pk__in=set(sa)) | Q(is_superuser=True), org_id=p.org_id, is_active=True))
    return users


def message(p, days_left):
    when = ('expires today' if days_left == 0 else f'expires in {days_left} day{"s" if days_left > 1 else ""}' if days_left > 0
            else f'expired {-days_left} days ago — not renewed')
    title = f'Policy {when}: {p.title}'
    bits = [p.get_kind_display(), p.policy_no or 'policy no. not entered', p.insurer, f'expiry {p.end_date:%d %b %Y}']
    if p.agent_name: bits.append(f'agent {p.agent_name}{" " + p.agent_phone if p.agent_phone else ""}')
    return title, ' · '.join(b for b in bits if b)


def send_reminders(today=None):
    """Runs every 6 h. Returns the number of notifications created."""
    from django.utils import timezone
    from notify.services import _add
    from .models import CompanyPolicy
    today = today or timezone.localdate()
    sent = 0
    for p in CompanyPolicy.objects.filter(status='active', end_date__isnull=False, end_date__gte=today - dt.timedelta(days=56),
                                          end_date__lte=today + dt.timedelta(days=max(MILESTONES))).select_related('entity'):
        b = bucket((p.end_date - today).days)
        if not b: continue
        title, body = message(p, (p.end_date - today).days)
        sev = 'warning' if (p.end_date - today).days <= 7 else 'info'
        for u in recipients(p, today):
            if _add(u, f'policy:{p.pk}:{p.end_date}:{b}', 'alert', title, body, f'/assets/policies?open={p.pk}', sev): sent += 1
    return sent


def calendar_items(user, d0, d1):
    """Running policies expiring in [d0, d1) for a user who can see the register (entities where a role grants company_policy)."""
    from iam.authz import Authz
    from .models import CompanyPolicy
    az = Authz(user)
    if not any(r == 'company_policy' and a in ('list', 'view') for (_ro, r, a) in az.grants): return []
    ents = {g.entity_id for g in az.grantables if any(r == 'company_policy' and ro == g.role for (ro, r, _a) in az.grants)}
    return [{'id': str(p.pk), 'kind': 'policy', 'key': f'policy:{p.pk}', 'title': f'🛡️ Policy expiry — {p.title}', 'start': p.end_date.isoformat(),
             'end': p.end_date.isoformat(), 'allDay': True, 'link': f'/assets/policies?open={p.pk}', 'policyKind': p.kind,
             'overdue': False}
            for p in CompanyPolicy.objects.filter(org=user.org, entity_id__in=ents, status='active', end_date__gte=d0, end_date__lt=d1)[:300]]
