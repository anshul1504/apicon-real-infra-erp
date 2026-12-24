"""⭐ TDS on salary (Income-tax, sec 192 / Income-tax Act 2025): projected annual income → annual tax → this month's TDS.

New regime (default) FY 2025-26 onwards: 0–4 L nil · 4–8 L 5% · 8–12 L 10% · 12–16 L 15% · 16–20 L 20% · 20–24 L 25% · > 24 L 30%;
standard deduction ₹75,000; rebate up to ₹12 L taxable (with marginal relief).
Old regime: 0–2.5 L nil · 2.5–5 L 5% · 5–10 L 20% · > 10 L 30%; standard deduction ₹50,000; rebate up to ₹5 L taxable;
HRA exemption, 80C (₹1.5 L), 80D, 80CCD(1B) (₹50,000), home-loan interest 24(b) (₹2 L), profession tax.
Surcharge 10% > 50 L, 15% > 1 Cr, 25% > 2 Cr (old regime 37% > 5 Cr); health & education cess 4%.
Monthly TDS = (annual tax − TDS already deducted this FY, incl. previous employer) ÷ months left in the FY (this month included).
"""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import models
from django.db.models import Sum

Z, ONE = Decimal('0'), Decimal('1')
L = Decimal('100000')
NEW = [(4 * L, Z), (8 * L, Decimal('0.05')), (12 * L, Decimal('0.10')), (16 * L, Decimal('0.15')), (20 * L, Decimal('0.20')), (24 * L, Decimal('0.25')), (None, Decimal('0.30'))]
OLD = [(Decimal('250000'), Z), (5 * L, Decimal('0.05')), (10 * L, Decimal('0.20')), (None, Decimal('0.30'))]
CAPS = {'sec80c': Decimal('150000'), 'sec80ccd1b': Decimal('50000'), 'sec80d': Decimal('100000'), 'home_loan_interest': Decimal('200000')}
METRO = ('mumbai', 'delhi', 'kolkata', 'chennai', 'new delhi')


def r(v): return Decimal(v or 0).quantize(ONE, rounding=ROUND_HALF_UP)
def fy_start(d): return date(d.year if d.month >= 4 else d.year - 1, 4, 1)
def months_left(d): return (3 - d.month) % 12 + 1  # April → 12, March → 1


def slab_tax(income, slabs):
    tax, lo = Z, Z
    for hi, rate in slabs:
        top = income if hi is None else min(income, hi)
        if top > lo: tax += (top - lo) * rate
        if hi is None or income <= hi: break
        lo = hi
    return tax


def annual_tax(taxable, regime='new'):
    """Tax on annual taxable income incl. rebate (marginal relief), surcharge and 4% cess."""
    taxable = max(r(taxable), Z)
    if regime == 'old':
        tax = slab_tax(taxable, OLD)
        if taxable <= 5 * L: tax = Z
    else:
        tax = slab_tax(taxable, NEW)
        if taxable <= 12 * L: tax = Z
        else: tax = min(tax, taxable - 12 * L)  # marginal relief just above ₹12 L
    sur = Decimal('0.37') if regime == 'old' and taxable > 500 * L else Decimal('0.25') if taxable > 200 * L else Decimal('0.15') if taxable > 100 * L \
        else Decimal('0.10') if taxable > 50 * L else Z
    tax = tax * (ONE + sur)
    return r(tax * Decimal('1.04'))


class TaxDeclaration(models.Model):
    """Employee's regime choice and investment / rent declaration for one financial year (annual ₹ amounts)."""
    employee = models.ForeignKey('hr.Employee', on_delete=models.CASCADE, related_name='tax_declarations')
    fy_start = models.DateField()
    regime = models.CharField(max_length=3, default='new')  # new / old
    rent_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    metro = models.BooleanField(default=False)
    sec80c = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sec80d = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sec80ccd1b = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    home_loan_interest = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    other_deductions = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    prev_employer_income = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    prev_employer_tds = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    updated_by = models.ForeignKey('iam.User', on_delete=models.PROTECT, null=True, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'hr'
        constraints = [models.UniqueConstraint(fields=['employee', 'fy_start'], name='unique_tax_declaration_fy')]


DECL_FIELDS = ['regime', 'rent_paid', 'metro', 'sec80c', 'sec80d', 'sec80ccd1b', 'home_loan_interest', 'other_deductions', 'prev_employer_income', 'prev_employer_tds']


def declaration(emp, fy):
    return TaxDeclaration.objects.filter(employee=emp, fy_start=fy).first() or TaxDeclaration(employee=emp, fy_start=fy)


def _ytd(emp, fy, before, exclude_run=None):
    """Salary (excl. reimbursements) and TDS already processed this FY in approved / posted runs before this month."""
    from .payroll_models import PayrollLine
    qs = PayrollLine.objects.filter(employee=emp, run__status__in=['approved', 'posted', 'published'], run__period_start__gte=fy, run__period_start__lt=before)
    if exclude_run: qs = qs.exclude(run=exclude_run)
    income = tds = pt = Z
    for line in qs.only('earnings', 'deductions'):
        income += sum((Decimal(x['amount']) for x in line.earnings if x.get('code') != 'reimbursement'), Z)
        tds += sum((Decimal(x['amount']) for x in line.deductions if x.get('code') == 'tds'), Z)
        pt += sum((Decimal(x['amount']) for x in line.deductions if x.get('code') == 'pt'), Z)
    return income, tds, pt


def compute(emp, month_start, this_month_income, this_month_pt=Z, run=None, regime=None):
    """Projection for the FY of month_start. Returns a dict with the working and the TDS for this month."""
    fy = fy_start(month_start)
    d = declaration(emp, fy)
    if regime: d.regime = regime
    left = months_left(month_start)
    ytd_income, ytd_tds, ytd_pt = _ytd(emp, fy, month_start, run)
    future = Decimal(emp.gross_monthly or 0) * (left - 1)
    gross = ytd_income + Decimal(this_month_income) + future + d.prev_employer_income
    ded = {}
    if d.regime == 'old':
        ded['standardDeduction'] = Decimal('50000')
        basic_year = Decimal(emp.basic_monthly or 0) * 12
        hra_year = Decimal(emp.hra_monthly or 0) * 12
        if d.rent_paid and hra_year:
            ded['hraExemption'] = max(min(hra_year, d.rent_paid - basic_year / 10, basic_year * (Decimal('0.5') if d.metro else Decimal('0.4'))), Z)
        ded['professionTax'] = ytd_pt + Decimal(this_month_pt) + Decimal(this_month_pt) * (left - 1)
        for k in ('sec80c', 'sec80d', 'sec80ccd1b', 'home_loan_interest'):
            v = min(getattr(d, k), CAPS[k])
            if v: ded[k] = v
        if d.other_deductions: ded['otherDeductions'] = d.other_deductions
    else:
        ded['standardDeduction'] = Decimal('75000')
    taxable = max(gross - sum(ded.values(), Z), Z)
    tax = annual_tax(taxable, d.regime)
    already = ytd_tds + d.prev_employer_tds
    month_tds = r(max(tax - already, Z) / left)
    s = lambda v: f'{r(v)}'
    return {'fy': f'{fy.year}-{str(fy.year + 1)[2:]}', 'regime': d.regime, 'declared': bool(d.pk), 'projectedGross': s(gross), 'ytdIncome': s(ytd_income),
            'deductions': {k: s(v) for k, v in ded.items()}, 'taxable': s(taxable), 'annualTax': s(tax), 'tdsSoFar': s(already),
            'monthsLeft': left, 'thisMonth': s(month_tds)}


def monthly_tds(emp, run, this_month_income, this_month_pt=Z):
    w = compute(emp, run.period_start, this_month_income, this_month_pt, run)
    return Decimal(w['thisMonth']), w
