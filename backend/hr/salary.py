"""HR-01f salary structure from CTC (Indian, Code on Wages 2019 friendly).

CTC (annual) = 12 × (gross + employer PF + employer ESI). Gross is split:
  Basic 50 % of gross (wage-code 50 % rule) · HRA 40 % of basic (non-metro) · Conveyance up to ₹1,600 · Special = balance.
PF: member by default, contribution on the ₹15,000 ceiling. ESI: only when gross ≤ the ESI wage limit (₹21,000).
Rates come from the company's approved payroll rules (HR-08) when present, else statutory defaults.
"""
from decimal import Decimal, ROUND_HALF_UP

from core.services import business_date

D = Decimal
BASIC_PCT, HRA_PCT, CONVEYANCE = D('0.50'), D('0.40'), D('1600')


def _rates(entity_id):
    r = dict(pf=D('12.00'), pf_emp=D('12.00'), ceiling=D('15000'), esi=D('3.25'), esi_emp=D('0.75'), esi_limit=D('21000'))
    if entity_id:
        from .payroll_services import active_config
        c = active_config(entity_id, business_date())
        if c: r.update(pf=c.pf_employer_pct, pf_emp=c.pf_employee_pct, ceiling=c.pf_ceiling, esi=c.esi_employer_pct, esi_emp=c.esi_employee_pct, esi_limit=c.esi_wage_limit)
    return r


def rup(x): return D(x).quantize(D('1'), rounding=ROUND_HALF_UP)


def split(ctc_annual, entity_id=None, pf=True):
    ctc = D(str(ctc_annual or 0))
    if ctc <= 0: return None
    r = _rates(entity_id); m = ctc / 12
    pf_r, esi_r = (r['pf'] / 100 if pf else D(0)), r['esi'] / 100

    def employer(g, esi):
        b = g * BASIC_PCT
        return (min(b, r['ceiling']) * pf_r) + (g * esi_r if esi else 0)

    def solve(esi):  # gross such that gross + employer cost = monthly CTC (employer cost is piecewise linear in gross)
        lo, hi = D(0), m
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if mid + employer(mid, esi) < m else (lo, mid)
        return lo
    g = solve(True)
    esi = g <= r['esi_limit']
    if not esi: g = solve(False)
    return _parts(rup(g), r, pf, ctc)


def from_gross(gross_monthly, entity_id=None, pf=True):
    """Same structure when the monthly gross is known (e.g. the employee's current salary); CTC = 12 × (gross + employer PF + ESI)."""
    g = rup(D(str(gross_monthly or 0)))
    if g <= 0: return None
    return _parts(g, _rates(entity_id), pf, None)


def _parts(gross, r, pf, ctc):
    pf_r, esi_r = (r['pf'] / 100 if pf else D(0)), r['esi'] / 100
    esi = gross <= r['esi_limit']
    basic = rup(gross * BASIC_PCT); hra = rup(basic * HRA_PCT)
    conv = min(CONVEYANCE, max(gross - basic - hra, D(0)))
    special = gross - basic - hra - conv
    pf_base = min(basic, r['ceiling'])
    er_pf, er_esi = rup(pf_base * pf_r), (rup(gross * esi_r) if esi else D(0))
    ee_pf, ee_esi = rup(pf_base * r['pf_emp'] / 100) if pf else D(0), (rup(gross * r['esi_emp'] / 100) if esi else D(0))
    if ctc is None: ctc = (gross + er_pf + er_esi) * 12
    s = lambda v: str(D(v).quantize(D('0.01')))
    return {'ctcAnnual': s(ctc), 'grossMonthly': s(gross), 'basicMonthly': s(basic), 'hraMonthly': s(hra), 'conveyanceMonthly': s(conv),
            'specialMonthly': s(special), 'otherMonthly': '0.00', 'pfApplicable': bool(pf), 'pfWageCeiling': True, 'esiApplicable': esi,
            'employerPf': s(er_pf), 'employerEsi': s(er_esi), 'employeePf': s(ee_pf), 'employeeEsi': s(ee_esi),
            'netMonthly': s(gross - ee_pf - ee_esi), 'note': 'Before professional tax / TDS'}
