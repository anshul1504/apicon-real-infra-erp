"""⭐ Defect Liability Period dates."""
from datetime import date

from projects.dlp import add_months


def test_dlp_end_adds_calendar_months():
    assert add_months(date(2026, 3, 31), 24) == date(2028, 3, 31)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 15), 60) == date(2031, 11, 15)
