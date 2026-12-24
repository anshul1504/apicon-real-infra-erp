"""⭐ TDS on salary: slab maths for both regimes, rebate / marginal relief, cess, and the monthly spread."""
from datetime import date
from decimal import Decimal as D

from hr.income_tax import annual_tax, months_left, fy_start


def test_new_regime_rebate_marginal_relief_and_slabs():
    assert annual_tax(D('1200000')) == 0                      # rebate up to ₹12 L
    assert annual_tax(D('1210000')) == D('10400')             # marginal relief: tax capped at income above 12 L, + 4% cess
    assert annual_tax(D('1500000')) == D('109200')            # 20k + 40k + 45k = 1,05,000 + cess
    assert annual_tax(D('2500000')) == D('343200')


def test_old_regime_slabs_and_rebate():
    assert annual_tax(D('500000'), 'old') == 0
    assert annual_tax(D('800000'), 'old') == D('75400')        # 12,500 + 60,000 + cess
    assert annual_tax(D('1200000'), 'old') == D('179400')


def test_fy_months_left():
    assert fy_start(date(2027, 2, 1)) == date(2026, 4, 1) and months_left(date(2026, 4, 1)) == 12 and months_left(date(2027, 3, 1)) == 1
