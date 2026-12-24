"""⭐ Defect Liability Period (govt works): completion → DLP end; retention held and performance guarantees that must stay valid till then."""
import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

Z = Decimal('0')


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    y += d.year; m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def position(p, today=None):
    from core.services import business_date
    from .models import ContractTerms, ContractSecurity, ProjectCompletion
    from sales.models import ClientCertificate
    today = today or business_date()
    t = ContractTerms.objects.filter(project=p, status='approved').order_by('-approved_at').first()
    months = t.dlp_months if t else None
    c = ProjectCompletion.objects.filter(project=p).first()
    end = add_months(c.completed_on, months) if c and months is not None else None
    held = ClientCertificate.objects.filter(project=p, status='approved').aggregate(s=Sum('retention_held'))['s'] or Z
    released = c.retention_released if c else Z
    bgs = []
    for s in ContractSecurity.objects.filter(project=p, status='active').exclude(kind='emd'):
        exposure = s.amount - s.released_amount - s.invoked_amount
        short = bool(end and s.expiry_date and s.expiry_date < end)
        bgs.append({'id': str(s.pk), 'documentNo': s.document_no, 'kind': s.kind, 'instrumentNo': s.instrument_no, 'bank': s.bank, 'amount': f'{exposure}',
                    'expiry': s.expiry_date, 'expiresBeforeDlpEnd': short, 'link': f'/projects/securities/{s.pk}'})
    state = ('not_completed' if not c else 'closed' if c.dlp_closed_on else 'no_terms' if months is None else
             'ended' if end < today else 'ending_soon' if (end - today).days <= 90 else 'running')
    return {'state': state, 'dlpMonths': months, 'completedOn': c.completed_on if c else None, 'certificateRef': c.certificate_ref if c else '',
            'issuedBy': c.issued_by if c else '', 'dlpEnd': end, 'daysLeft': (end - today).days if end else None, 'closedOn': c.dlp_closed_on if c else None,
            'retentionHeld': f'{held}', 'retentionReleased': f'{released}', 'retentionDue': f'{max(held - released, Z)}',
            'guarantees': bgs, 'bgShortfall': any(b['expiresBeforeDlpEnd'] for b in bgs),
            'actions': ([f'Extend {b["instrumentNo"]} till {end:%d %b %Y} (+ claim period)' for b in bgs if b['expiresBeforeDlpEnd']] +
                        (['DLP over — apply for retention release and return of performance guarantee / security deposit'] if state == 'ended' else []))}


def alerts(today=None):
    """Daily: PM / contracts / finance get reminders 90, 30 and 0 days before DLP end, and when a guarantee would lapse before it."""
    from django.contrib.auth import get_user_model
    from core.models import Project
    from core.services import business_date
    from iam.models import RoleAssignment
    from notify.services import _add
    from .models import ProjectCompletion
    today = today or business_date()
    sent = 0
    for c in ProjectCompletion.objects.filter(dlp_closed_on__isnull=True).select_related('project'):
        p = c.project
        pos = position(p, today)
        if not pos['dlpEnd']: continue
        left = pos['daysLeft']
        msgs = []
        if left in (90, 30, 0) or (left < 0 and left % 7 == 0): msgs.append((f'DLP {"ended" if left <= 0 else f"ends in {left} days"} — {p.code}', f'DLP end {pos["dlpEnd"]:%d %b %Y} · retention due ₹{pos["retentionDue"]}', f'dlp:{p.pk}:{left}'))
        if pos['bgShortfall'] and today.weekday() == 0: msgs.append((f'Guarantee expires before DLP end — {p.code}', '; '.join(pos['actions'])[:400], f'dlp-bg:{p.pk}:{today}'))
        if not msgs: continue
        ids = (RoleAssignment.objects.filter(RoleAssignment.active_q(today), entity_id=p.entity_id, role_id__in=['PROJECT_MANAGER', 'CONTRACTS_MAKER', 'FINANCE_CHECKER'])
               .values_list('user_id', flat=True))
        for u in get_user_model().objects.filter(pk__in=set(ids), is_active=True):
            for title, body, key in msgs:
                if _add(u, key, 'reminder', title, body, f'/projects/contract-admin?project={p.pk}', 'warning'): sent += 1
    return sent
