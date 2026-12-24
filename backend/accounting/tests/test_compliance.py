"""⭐ Compliance & payment calendar: statutory due dates, mark done with ack no., undo, and reminders to Accounts."""
from datetime import date

import pytest

from accounting import compliance as cmp
from notify.models import Notification
from .test_ledger import ent
from .test_payments import ready

pytestmark = pytest.mark.django_db


def test_statutory_due_dates_follow_the_indian_calendar():
    due = {(f, lbl): d for f, _, lbl, d in cmp.due_items(date(2027, 3, 1), date(2027, 7, 31))}
    assert due[('tds_challan', 'Mar 2027')] == date(2027, 4, 30)  # March TDS → 30 April
    assert due[('tds_challan', 'Apr 2027')] == date(2027, 5, 7)
    assert due[('gstr1', 'Apr 2027')] == date(2027, 5, 11) and due[('gstr3b', 'Apr 2027')] == date(2027, 5, 20)
    assert due[('pf_ecr', 'Apr 2027')] == date(2027, 5, 15) and due[('esi', 'Apr 2027')] == date(2027, 5, 15)
    assert due[('q26', 'Q4 FY 2026-27')] == date(2027, 5, 31) and due[('f16a', 'Q4 FY 2026-27')] == date(2027, 6, 15)
    assert due[('adv_tax', 'Q1 FY 2027-28')] == date(2027, 6, 15) and due[('f16', 'FY 2026-27')] == date(2027, 6, 15)
    assert due[('q24', 'Q1 FY 2027-28')] == date(2027, 7, 31)


def test_mark_done_undo_and_reminders(client_for):
    acc, fin = ready(client_for)
    e = ent()
    d = acc.get('/api/v1/tax-working/compliance', {'entity': str(e.pk), 'months': 3}).data
    assert d['canMark'] and d['items']
    row = next(r for r in d['items'] if r['form'] == 'gstr3b' and r['state'] != 'overdue')
    r = acc.post('/api/v1/tax-working/compliance', {'entityId': str(e.pk), 'form': 'gstr3b', 'period': str(row['period']), 'filedOn': str(date.today()), 'ackNo': 'AA0712270000001'}, format='json')
    assert r.status_code == 201, r.data
    d = acc.get('/api/v1/tax-working/compliance', {'entity': str(e.pk), 'months': 3}).data
    done = next(x for x in d['items'] if x['form'] == 'gstr3b' and str(x['period']) == str(row['period']))
    assert done['state'] == 'filed' and done['filing']['ackNo'] == 'AA0712270000001'
    assert acc.delete(f"/api/v1/tax-working/compliance?entity={e.pk}&form=gstr3b&period={row['period']}").status_code == 204
    # reminders: overdue items go to Accounts once per day
    n = cmp.send_reminders()
    assert n > 0 and Notification.objects.filter(source_key__startswith=f'compliance:{e.pk}:').exists()
    assert cmp.send_reminders() == 0
