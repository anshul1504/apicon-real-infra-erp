"""⭐ Full & final settlement working for an exit (HR-01): gratuity, leave encashment, notice-pay recovery, open loans and claims.

Gratuity (Payment of Gratuity Act 1972 / Code on Social Security): 15/26 × last basic × completed years of service; eligible after
5 years of continuous service (4 years 240 days counts), or on death / disablement without the 5-year minimum; a part year over
6 months counts as a full year; capped at ₹20,00,000. Leave encashment: earned / privilege leave balance × basic ÷ 26.
Notice shortfall: gross ÷ 30 × shortfall days (recovery). Last month's salary for days worked runs through payroll as usual.
The statement is a working for HR / accounts review — payment is made through payroll or a vendor-style payout after approval.
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

Z, ONE = Decimal('0'), Decimal('1')
GRATUITY_CAP = Decimal('2000000')
ENCASHABLE = ('EL', 'PL', 'AL')  # earned / privilege / annual leave codes
NO_MINIMUM = ('death', 'disablement', 'disability')


def r(v): return Decimal(v or 0).quantize(ONE, rounding=ROUND_HALF_UP)


def service(doj, last):
    """(years, months, days) of continuous service and the count used for gratuity."""
    y = last.year - doj.year - ((last.month, last.day) < (doj.month, doj.day))
    anniv = date(doj.year + y, doj.month, min(doj.day, 28)) if doj.month == 2 and doj.day == 29 else date(doj.year + y, doj.month, doj.day)
    rem_days = (last - anniv).days + 1
    months = rem_days // 30
    years_for_gratuity = y + (1 if rem_days > 182 else 0)
    eligible_by_service = y >= 5 or (y == 4 and rem_days >= 240)
    return y, months, rem_days, years_for_gratuity, eligible_by_service


def statement(sep):
    from .time_services import balances
    from .payroll_services import outstanding
    from .payroll_models import EmployeeLoan
    from .benefits_models import ExpenseClaim
    e = sep.employee
    last = sep.effective_date or date.today()
    basic, gross = Decimal(e.basic_monthly or 0), Decimal(e.gross_monthly or 0)
    y, m, rem, gy, by_service = service(e.date_of_joining, last)
    exempt_min = (sep.exit_type or '').lower() in NO_MINIMUM
    eligible = by_service or exempt_min
    gratuity = min(r(basic * 15 / 26 * gy), GRATUITY_CAP) if eligible and gy else Z
    leave_rows, enc = [], Z
    for b in balances(e, last):
        if b['code'].upper() in ENCASHABLE and b['available'] and Decimal(b['available']) > 0:
            amt = r(Decimal(b['available']) * basic / 26)
            enc += amt
            leave_rows.append({'code': b['code'], 'name': b['name'], 'days': b['available'], 'amount': f'{amt}'})
    notice = r(gross / 30 * sep.notice_shortfall_days) if sep.notice_shortfall_days else Z
    loans = [{'documentNo': l.document_no, 'outstanding': f'{r(outstanding(l))}'} for l in EmployeeLoan.objects.filter(employee=e, status='active') if outstanding(l) > 0]
    loan_total = sum((Decimal(x['outstanding']) for x in loans), Z)
    claims = [{'documentNo': c.document_no, 'amount': f'{r(c.approved_total)}'} for c in ExpenseClaim.objects.filter(employee=e, status='approved')]
    claim_total = sum((Decimal(x['amount']) for x in claims), Z)
    payable = gratuity + enc + claim_total
    recover = notice + loan_total
    pending_clearance = [k for k, v in (sep.clearance or {}).items() if not v]
    return {'employee': {'id': str(e.pk), 'code': e.code, 'name': f'{e.first_name} {e.last_name}'.strip(), 'doj': e.date_of_joining},
            'lastWorkingDay': last, 'service': {'years': y, 'months': m, 'text': f'{y} years {m} months'},
            'gratuity': {'eligible': eligible, 'years': gy, 'basic': f'{r(basic)}', 'amount': f'{gratuity}',
                         'rule': ('Death / disablement — no 5-year minimum' if exempt_min and not by_service else
                                  f'15/26 × basic × {gy} years' if eligible else 'Not eligible — under 5 years of continuous service')},
            'leaveEncashment': {'rows': leave_rows, 'amount': f'{enc}'},
            'noticeRecovery': {'days': sep.notice_shortfall_days, 'amount': f'{notice}'},
            'loans': {'rows': loans, 'amount': f'{loan_total}'}, 'claims': {'rows': claims, 'amount': f'{claim_total}'},
            'totalPayable': f'{payable}', 'totalRecovery': f'{recover}', 'net': f'{payable - recover}',
            'pendingClearance': pending_clearance,
            'note': 'Last month salary for days worked is paid through payroll. Gratuity is tax-exempt up to ₹20 L; leave encashment exempt up to ₹25 L (non-govt).'}
