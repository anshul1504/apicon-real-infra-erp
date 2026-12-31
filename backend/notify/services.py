"""Notification centre sync + email delivery.

`sync(user)` turns what the user can act on right now into idempotent Notification rows: approval tasks
(engine.inbox, so only tasks the user is eligible to decide), repeat reminders every `reminder_every_hours`
while a task stays pending, and alerts (QC escalations / snag notices addressed to them, security and vendor
document expiries in their scope, their own helpdesk tickets). Tasks no longer pending are marked resolved.
`deliver(user)` emails what the user's preferences allow, outside quiet hours; `digest(user)` sends one daily
summary at the chosen time. Nothing here decides or changes a business record.
"""
import datetime as dt
import logging
from html import escape

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Notification, Preference

log = logging.getLogger(__name__)

def ist(t=None):
    """Display time (Asia/Kolkata): server stores UTC (TIME_ZONE='UTC'), so wall-clock rules must convert first."""
    from zoneinfo import ZoneInfo
    return (t or timezone.now()).astimezone(ZoneInfo(settings.DISPLAY_TIME_ZONE))

SECURITY_ROLES = {'PROJECT_MANAGER', 'CONTRACTS_MAKER', 'FINANCE_CHECKER', 'ACCOUNTANT', 'SUPER_ADMIN'}
VENDOR_DOC_ROLES = {'VENDOR_ADMIN', 'PROCUREMENT_APPROVER', 'SUPER_ADMIN'}
EMAIL_FLAG = {'task': 'email_approvals', 'approval': 'email_approvals', 'reminder': 'email_reminders', 'alert': 'email_alerts', 'helpdesk': 'email_alerts'}


NO_MAIL_DOMAINS = ('.demo', '.local', '.test', '.invalid', '.example', 'example.com', 'example.org')


def mailable(user):
    """Real inboxes only: demo / reserved domains get in-app notifications but never SMTP mail (no bounces from the live sender)."""
    e = (user.email or '').strip().lower()
    return bool(e) and '@' in e and not e.endswith(NO_MAIL_DOMAINS)


def prefs(user):
    p, _ = Preference.objects.get_or_create(user=user)
    return p


def _add(user, key, category, title, body='', link='', severity='info'):
    if Notification.objects.filter(user=user, source_key=key).exists():
        return None
    try:
        with transaction.atomic():
            return Notification.objects.create(user=user, source_key=key[:200], category=category, title=title[:200], body=body[:500], link=link[:300], severity=severity)
    except IntegrityError:  # a concurrent sweep created it first
        return None


def _task_start(task):
    inst = task.instance
    if inst.submitted_at: return inst.submitted_at
    if task.due_at and task.sla_hours: return task.due_at - dt.timedelta(hours=task.sla_hours)
    return timezone.now()


def sync(user):
    """Create / resolve this user's notifications. Returns the number created."""
    from workflow import engine
    from iam.authz import Authz
    if not user.is_active or getattr(user, 'party_id', None): return 0
    p, now, made = prefs(user), timezone.now(), 0
    live = set()
    for task, doc in engine.inbox(user):
        key = f'task:{task.pk}'
        live.add(key)
        label = doc._meta.verbose_name.title()
        no = getattr(doc, 'document_no', '') or 'Draft'
        link = engine.record_link(task.instance.resource, doc.pk)
        by = getattr(task.instance.submitted_by, 'get_full_name', lambda: '')() if task.instance.submitted_by_id else ''
        overdue = bool(task.due_at and task.due_at < now)
        made += bool(_add(user, key, 'approval', f'{no} needs your approval', f'{label} · {task.stage_name}' + (f' · from {by}' if by else '') + (f' · due {ist(task.due_at):%d %b %H:%M}' if task.due_at else ''), link, 'warning' if overdue else 'info'))
        age_h = (now - _task_start(task)).total_seconds() / 3600
        n = int(age_h // max(1, p.reminder_every_hours))
        if n >= 1:
            rk = f'remind:{task.pk}:{n}'
            live.add(rk)
            made += bool(_add(user, rk, 'reminder', f'Reminder: {no} is still waiting for you', f'{label} · {task.stage_name} · pending {int(age_h)} h' + (' · OVERDUE' if overdue else ''), link, 'danger' if overdue else 'warning'))
    from worktasks.services import reminders as task_reminders
    made += task_reminders(user, live)  # assigned work: due-soon / overdue reminders
    # decided / withdrawn tasks: their approval + reminder notifications are resolved (kept for history)
    Notification.objects.filter(user=user, category__in=['approval', 'reminder'], resolved_at__isnull=True).exclude(source_key__in=live).update(resolved_at=now)

    from core.api.quality_alerts import alerts_for
    for a in alerts_for(user):
        sev = 'danger' if any(w in a['title'].lower() for w in ('overdue', 'critical', 'escalation')) else 'warning'
        made += bool(_add(user, f"qc:{a['id']}", 'alert', f"{a['documentNo']} · {a['title']}", a.get('note') or '', a['link'], sev))
    authz = Authz(user)
    roles = authz.roles()
    today = ist().date()
    if roles & SECURITY_ROLES:
        from projects.models import ContractSecurity
        for s in ContractSecurity.objects.filter(authz.scope_q('contract_security', 'view'), status='active', expiry_date__lte=today + dt.timedelta(days=30)).order_by('expiry_date')[:20]:
            days = (s.expiry_date - today).days
            made += bool(_add(user, f'sec:{s.pk}:{s.expiry_date}', 'alert', f'{s.document_no} · {s.kind.upper()} {"expired" if days < 0 else f"expires in {days} days"}',
                              f'{s.bank} · ₹{s.amount:,.0f} · expiry {s.expiry_date:%d %b %Y}', f'/projects/securities/{s.pk}', 'danger' if days <= 7 else 'warning'))
    if roles & VENDOR_DOC_ROLES:
        from vendors.models import VendorComplianceDocument
        for d in VendorComplianceDocument.objects.filter(authz.scope_q('vendor_document', 'view'), status='approved', expires_on__lte=today + dt.timedelta(days=15)).select_related('vendor')[:20]:
            made += bool(_add(user, f'vdoc:{d.pk}:{d.expires_on}', 'alert', f'Vendor document expiring · {d.vendor}', f'{str(d.document_type).replace("_", " ").title()} · expires {d.expires_on:%d %b %Y}', f'/vendors/documents', 'warning'))
    from helpdesk.models import Ticket
    for t in Ticket.objects.filter(created_by=user, status='resolved', resolved_at__gte=now - dt.timedelta(days=7))[:10]:
        made += bool(_add(user, f'ticket:{t.pk}:resolved:{t.reopen_count}', 'helpdesk', f'{t.document_no} resolved — please confirm', t.summary, f'/helpdesk/tickets/{t.pk}', 'info'))
    return made


def in_quiet(p, now=None):
    if not (p.quiet_start and p.quiet_end): return False
    t = ist(now or timezone.now()).time()
    a, b = p.quiet_start, p.quiet_end
    return (a <= t < b) if a < b else (t >= a or t < b)


def _url(link):
    return settings.WEB_APP_URL.rstrip('/') + (link or '/inbox')


STYLE = {'approval': ('#465AA3', '#EEF1FA', 'Approval'), 'reminder': ('#C98500', '#FFF6E5', 'Reminder'), 'alert': ('#DC3545', '#FDECEE', 'Alert'),
         'helpdesk': ('#367A3F', '#E9F4EB', 'IT helpdesk'), 'task': ('#465AA3', '#EEF1FA', 'Task'), 'system': ('#4D5765', '#F3F4F6', 'Notice')}


def _mail(user, subject, intro, rows, footer='', *, eyebrow='Notification', heading='', stats=None, cta=('Open BridgeLink', '/inbox')):
    """Branded HTML email (same design as the sign-in OTP mail: inline logo, accent bar, card rows) + plain-text twin.
    rows: (title, body, link[, category[, severity]])."""
    send_branded(user.email, user.first_name or user.username, subject, intro, rows, footer or 'You get this because of your BridgeLink notification settings.',
                 eyebrow=eyebrow, heading=heading, stats=stats, cta=cta, settings_link=True)


def send_branded(to, name, subject, intro, rows, footer, *, eyebrow='Notification', heading='', stats=None, cta=('Open BridgeLink', '/inbox'), settings_link=False, from_name='', attachments=None):
    """Low-level branded mail to any address (staff or external party such as a vendor). Links may be paths or absolute URLs."""
    from email.mime.image import MIMEImage
    from django.template.loader import render_to_string
    from iam.otp import LOGO_PATH
    url = lambda l: l if str(l or '').startswith('http') else _url(l)
    out = []
    for r in rows[:15]:
        cat = r[3] if len(r) > 3 else 'approval'
        color, soft, badge = STYLE.get(cat, STYLE['system'])
        sev = r[4] if len(r) > 4 else 'info'
        if (cat == 'approval' and sev == 'warning') or (cat == 'reminder' and sev == 'danger'): color, soft, badge = '#DC3545', '#FDECEE', 'Overdue'
        elif sev == 'danger': color, soft = '#DC3545', '#FDECEE'
        out.append({'title': r[0], 'body': r[1], 'url': url(r[2]) if r[2] else '', 'color': color, 'soft': soft, 'badge': badge})
    ctx = {'subject': subject, 'eyebrow': eyebrow, 'heading': heading or subject.replace('[BridgeLink] ', ''), 'name': name,
           'intro': intro, 'rows': out, 'more': max(0, len(rows) - 15), 'stats': stats or [], 'stats_width': int(100 / max(1, len(stats or [1]))),
           'cta_label': cta[0] if cta else '', 'cta_url': url(cta[1]) if cta else '', 'settings_url': _url('/me/notifications') if settings_link else '',
           'footer': footer, 'preheader': intro[:140]}
    text = f'Namaste {name},\n\n{intro}\n\n' + '\n'.join(f'- {r[0]}: {r[1]}' + (f'\n  {url(r[2])}' if r[2] else '') for r in rows) + (f'\n\n{cta[0]}: {url(cta[1])}' if cta else '') + '\n\n— BridgeLink · Apicon Real Infra'
    sender = settings.DEFAULT_FROM_EMAIL
    if from_name:  # e.g. "HR · Apicon Real Infra" <same mailbox>
        from email.utils import formataddr, parseaddr
        sender = formataddr((from_name, parseaddr(sender)[1]))
    msg = EmailMultiAlternatives(subject, text, sender, [to])
    msg.mixed_subtype = 'related'
    msg.attach_alternative(render_to_string('notify/email.html', ctx), 'text/html')
    with open(LOGO_PATH, 'rb') as fh:
        img = MIMEImage(fh.read(), 'png')
    img.add_header('Content-ID', '<apicon-logo>')
    img.add_header('Content-Disposition', 'inline', filename='apicon-logo.png')
    msg.attach(img)
    for fn, data, mime in (attachments or []):  # e.g. the bank payment screenshot sent to the vendor
        msg.attach(fn, data, mime)
    msg.send()


def mailable_address(email):
    e = (email or '').strip().lower()
    return bool(e) and '@' in e and not e.endswith(NO_MAIL_DOMAINS)


def deliver(user, now=None):
    """Email pending (un-emailed, < 24 h old, unresolved) notifications the preferences allow. Returns mails sent."""
    p, now = prefs(user), now or timezone.now()
    if not (p.email_enabled and mailable(user)) or in_quiet(p, now): return 0
    cats = [c for c, flag in EMAIL_FLAG.items() if getattr(p, flag)]
    due = list(Notification.objects.filter(user=user, emailed_at__isnull=True, resolved_at__isnull=True, read_at__isnull=True, category__in=cats,
                                           created_at__gte=now - dt.timedelta(hours=24)).order_by('created_at')[:25])
    if not due: return 0
    n = len(due)
    subject = due[0].title if n == 1 else f'{n} items need your attention'
    _mail(user, f'[BridgeLink] {subject}', 'This needs your attention in BridgeLink.' if n == 1 else f'{n} items need your attention in BridgeLink.',
          [(x.title, x.body, x.link, x.category, x.severity) for x in due], eyebrow='Action needed' if any(x.category in ('approval', 'reminder') for x in due) else 'Alert',
          heading=due[0].title if n == 1 else f'{n} updates need your attention', cta=('Open my tasks', '/tasks') if all(x.category == 'task' or x.link.startswith('/tasks') for x in due) else ('Open approvals', '/inbox') if any(x.category in ('approval', 'reminder') for x in due) else ('Open notifications', '/notifications'))
    Notification.objects.filter(pk__in=[x.pk for x in due]).update(emailed_at=now)
    return 1


def digest(user, now=None, force=False):
    """One daily summary at the user's digest time on their chosen days."""
    p, now = prefs(user), now or timezone.now()
    local = ist(now)
    if not force:
        if not (p.email_enabled and p.email_digest and mailable(user)): return 0
        if str(local.weekday()) not in p.digest_days or local.time() < p.digest_time or p.last_digest_on == local.date(): return 0
    pending = list(Notification.objects.filter(user=user, category='approval', resolved_at__isnull=True).order_by('created_at')[:15])
    alerts = list(Notification.objects.filter(user=user, category__in=['alert', 'helpdesk'], read_at__isnull=True, created_at__gte=now - dt.timedelta(days=7))[:10])
    if not (pending or alerts) and not force:
        p.last_digest_on = local.date(); p.save(update_fields=['last_digest_on']); return 0
    rows = [(x.title, x.body, x.link, x.category, x.severity) for x in pending] + [(x.title, x.body, x.link, x.category, x.severity) for x in alerts]
    overdue = Notification.objects.filter(user=user, category='approval', resolved_at__isnull=True, severity='warning').count()
    _mail(user, f'[BridgeLink] Daily summary · {len(pending)} approvals, {len(alerts)} alerts · {local:%d %b}',
          f'Your summary for {local:%A %d %B}: {len(pending)} approvals waiting on you and {len(alerts)} unread alerts.' if rows else 'Nothing is waiting on you today.', rows,
          f'Daily summary at {p.digest_time:%H:%M} IST on your chosen days.', eyebrow='Daily summary', heading=f'Your day in BridgeLink · {local:%d %b %Y}',
          stats=[{'label': 'Approvals waiting', 'value': len(pending), 'color': '#465AA3'}, {'label': 'Overdue', 'value': overdue, 'color': '#DC3545' if overdue else '#0E121D'},
                 {'label': 'Unread alerts', 'value': len(alerts), 'color': '#C98500' if alerts else '#0E121D'}])
    if not force: p.last_digest_on = local.date(); p.save(update_fields=['last_digest_on'])
    return 1


def sweep():
    from iam.models import User
    stats = {'users': 0, 'created': 0, 'mails': 0, 'digests': 0}
    for u in User.objects.filter(is_active=True, party_id__isnull=True):
        try:
            stats['created'] += sync(u)
            stats['mails'] += deliver(u)
            stats['digests'] += digest(u)
            stats['users'] += 1
        except Exception:  # one user's failure (e.g. SMTP down) must not stop everyone else's reminders
            log.exception('notify sweep failed for %s', u.pk)
    return stats


def on_task_opened(payload, **_):
    """Outbox `workflow.task_opened`: the approvers of the new stage get the bell notice and email within seconds,
    not at the next 5-minute sweep (which a deploy / worker restart can push back)."""
    from iam.models import RoleAssignment, User
    from workflow.models import WorkflowTask
    roles = set()
    from workflow.engine import task_roles
    for t in WorkflowTask.objects.filter(instance_id=payload.get('instance'), status=WorkflowTask.Status.PENDING): roles |= set(task_roles(t))
    if not roles: return
    ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=roles).values_list('user_id', flat=True))
    for u in User.objects.filter(pk__in=ids, is_active=True, party_id__isnull=True):
        try:
            sync(u); deliver(u)
        except Exception:  # one approver's mail failure must not block the event
            log.exception('approval notice failed for %s', u.pk)
