"""⭐ ORG-08 first-login reminders: an employee whose BridgeLink login was created but who has never signed in gets one mail a day
(from 10 am IST, Mon–Sat) until the first sign-in — daily for the first 14 days, then every 3rd day up to 45 days. HR / the login's
creator need do nothing; the reminders stop by themselves at the first sign-in or when the login is switched off."""
from django.conf import settings
from django.utils import timezone

DAILY_DAYS, MAX_DAYS = 14, 45


def due_today(age_days):
    if age_days < 1 or age_days > MAX_DAYS: return False
    return age_days <= DAILY_DAYS or (age_days - DAILY_DAYS) % 3 == 0


def send_login_reminders(now=None):
    from hr.models import Employee
    from iam import temp_password as tp
    from notify.services import _add, ist, mailable_address, send_branded
    local = ist(now or timezone.now())
    if local.hour < 10 or local.weekday() == 6: return 0
    today, sent = local.date(), 0
    url = settings.WEB_APP_URL.rstrip('/') + '/login'
    emps = Employee.objects.filter(status__in=['active', 'notice'], user__isnull=False, user__is_active=True, user__last_login__isnull=True,
                                   user__party_id__isnull=True).select_related('user')
    for e in emps:
        u = e.user
        age = (today - ist(u.date_joined).date()).days
        if not due_today(age) or not mailable_address(u.email): continue
        if not _add(u, f'login-remind:{u.pk}:{today}', 'system', 'Reminder: sign in to BridgeLink', 'You have not signed in yet.', '/'): continue
        expired = tp.expired(u) or not u.must_change_password
        pw = ('Use “Forgot password” on the login page to set your password (or ask HR for a new temporary password).' if expired
              else 'Use the temporary password from your invitation mail (or ask HR). You will set your own at first sign-in.')
        try:
            send_branded(u.email, e.name, 'Reminder: your BridgeLink login is waiting',
                         'Your BridgeLink ERP login was created but you have not signed in yet.',
                         [('Website', url, ''), ('Login email', u.email, ''), ('Password', pw, '')],
                         'This reminder stops after your first sign-in.', eyebrow='Reminder', heading='Please sign in to BridgeLink',
                         cta=('Open BridgeLink', url))
            sent += 1
        except Exception:  # noqa: BLE001 — one bad address must not stop the rest
            import logging; logging.getLogger(__name__).exception('login reminder failed')
    return sent
