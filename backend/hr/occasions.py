"""HR-19 birthdays & work anniversaries: shown on everyone's calendar and greeted by mail from HR on the day.

Only active employees (active / notice). The calendar shows the day and the person (never the birth year or age).
Greeting mail goes to the official email, else the personal email, once per person per occasion (cache-locked)."""
import datetime as dt
import logging

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)
ACTIVE = ('active', 'notice')
SEND_FROM_HOUR = 9  # IST: greetings go out from 9 am


def _on(d, year):
    """Same day in another year; 29 Feb falls on 28 Feb in other years."""
    try: return d.replace(year=year)
    except ValueError: return d.replace(year=year, day=28)


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def occasions(org_id, d0, d1):
    """Birthdays and work anniversaries of active employees with d0 <= date < d1."""
    from .models import Employee
    out = []
    qs = Employee.objects.filter(org_id=org_id, status__in=ACTIVE).only('id', 'first_name', 'last_name', 'date_of_birth', 'date_of_joining', 'designation')
    for e in qs:
        for y in range(d0.year, d1.year + 1):
            if e.date_of_birth:
                d = _on(e.date_of_birth, y)
                if d0 <= d < d1: out.append({'type': 'birthday', 'date': d, 'employee': e, 'years': None})
            if e.date_of_joining and y > e.date_of_joining.year:
                d = _on(e.date_of_joining, y)
                if d0 <= d < d1: out.append({'type': 'anniversary', 'date': d, 'employee': e, 'years': y - e.date_of_joining.year})
    return sorted(out, key=lambda o: (o['date'], o['employee'].first_name))


def title(o):
    n = o['employee'].name
    return f"🎂 {n} — Birthday" if o['type'] == 'birthday' else f"🎉 {n} — {o['years']} year{'s' if o['years'] > 1 else ''} at Apicon"


def calendar_items(org_id, d0, d1):
    return [{'id': f"{o['employee'].pk}:{o['type']}", 'kind': 'occasion', 'key': f"occ:{o['employee'].pk}:{o['type']}:{o['date']}", 'title': title(o),
             'start': o['date'].isoformat(), 'end': o['date'].isoformat(), 'allDay': True, 'occasion': o['type'],
             'designation': o['employee'].designation} for o in occasions(org_id, d0, d1)]


def _address(e):
    from notify.services import mailable_address
    for a in (e.official_email, e.personal_email, getattr(e.user, 'email', '') if e.user_id else ''):
        if mailable_address(a): return a
    return ''


def greet(o):
    """Branded greeting mail from HR. Returns the address mailed, or '' when the person has no usable email."""
    from notify.services import send_branded
    e = o['employee']
    to = _address(e)
    if not to: return ''
    company = getattr(settings, 'GREETING_COMPANY', 'Apicon Real Infra')
    if o['type'] == 'birthday':
        subject = f"Happy Birthday, {e.first_name}! 🎂"
        intro = (f"Everyone at {company} wishes you a very happy birthday. Thank you for all you do for our projects — "
                 f"have a wonderful year ahead!")
        heading, eyebrow = f"Happy Birthday, {e.first_name}!", 'Birthday wishes'
    else:
        yrs = o['years']
        subject = f"Happy {_ordinal(yrs)} work anniversary, {e.first_name}! 🎉"
        intro = (f"Today you complete {yrs} year{'s' if yrs > 1 else ''} with {company}. Thank you for your hard work and commitment — "
                 f"we are proud to build with you.")
        heading, eyebrow = f"{yrs} year{'s' if yrs > 1 else ''} with {company}", 'Work anniversary'
    send_branded(to, e.first_name, subject, intro, [], f"With best wishes — HR, {company}", eyebrow=eyebrow, heading=heading,
                 cta=('Open BridgeLink', '/'), from_name=f"HR · {company}")
    return to


def send_due(now=None):
    """Hourly (from 9 am IST): mail today's birthday / anniversary greetings once. Returns the number of mails sent."""
    from core.models import Organisation
    from notify.services import ist
    from django.utils import timezone
    if not getattr(settings, 'HR_GREETINGS', True): return 0
    local = ist(now or timezone.now())
    if local.hour < SEND_FROM_HOUR: return 0
    today, sent = local.date(), 0
    for org_id in Organisation.objects.values_list('pk', flat=True):
        for o in occasions(org_id, today, today + dt.timedelta(days=1)):
            key = f"hr-greet:{o['employee'].pk}:{o['type']}:{today}"
            if not cache.add(key, 1, 3 * 86400): continue
            try:
                to = greet(o)
                if to:
                    sent += 1
                    from core.services import audit
                    audit('hr.greeting_sent', o['employee'], data={'type': o['type'], 'date': str(today)}, reason='Automatic greeting',
                          object_type='hr.employee', object_id=str(o['employee'].pk), org_id=org_id)
            except Exception:  # one bad address must not stop the rest; retry next hour
                cache.delete(key)
                log.exception('Greeting mail failed for %s', o['employee'].pk)
    return sent
