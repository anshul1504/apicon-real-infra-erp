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


def test_gstr2b_json_and_csv_parse_and_reconcile(client_for):
    import json as _j
    from django.core.files.uploadedfile import SimpleUploadedFile
    from accounting import gstr2b
    js = {'data': {'docdata': {'b2b': [{'ctin': '27AAACB1234C1Z5', 'trdnm': 'Steel Traders', 'inv': [
        {'inum': 'ST/0042', 'dt': '05-11-2026', 'val': 118000, 'itcavl': 'Y', 'rev': 'N', 'items': [{'txval': 100000, 'igst': 0, 'cgst': 9000, 'sgst': 9000}]}]}]}}}
    rows = gstr2b.parse(SimpleUploadedFile('2b.json', _j.dumps(js).encode()))
    assert rows[0]['gstin'] == '27AAACB1234C1Z5' and rows[0]['cgst'] == 9000 and rows[0]['date'] == date(2026, 11, 5)
    csv_text = ('Goods and Services Tax - GSTR 2B\n\nGSTIN of supplier,Trade/Legal name,Invoice number,Invoice type,Invoice Date,Invoice Value,Place of supply,'
                'Supply Attract Reverse Charge,Taxable Value,Integrated Tax,Central Tax,State/UT Tax,Cess,ITC Availability\n'
                '27AAACB1234C1Z5,Steel Traders,ST/0042,Regular,05-11-2026,118000,Maharashtra,No,100000,0,9000,9000,0,Yes\n')
    rows = gstr2b.parse(SimpleUploadedFile('2b.csv', csv_text.encode()))
    assert len(rows) == 1 and rows[0]['taxable'] == 100000 and rows[0]['sgst'] == 9000
    assert gstr2b.key('27aaacb1234c1z5', 'st/0042') == gstr2b.key('27AAACB1234C1Z5', 'ST-042')
    acc, fin = ready(client_for)
    r = acc.post('/api/v1/tax-working/gstr2b', {'entityId': str(ent().pk), 'month': '2026-11', 'file': SimpleUploadedFile('2b.json', _j.dumps(js).encode())}, format='multipart')
    assert r.status_code == 200, r.data
    assert r.data['summary']['portalInvoices'] == 1 and any(x['state'] == 'only_2b' and x['invoiceNo'] == 'ST/0042' for x in r.data['rows'])


def test_rcm_self_invoice_split_and_gst_summary(client_for):
    acc, fin = ready(client_for)
    e = ent(); e.gstin = '08AABCA1234F1Z5'; e.save(update_fields=['gstin'])
    m = date.today().replace(day=1)
    r = acc.post('/api/v1/tax-working/rcm', {'entityId': str(e.pk), 'supplyDate': str(m), 'category': 'gta', 'supplier': 'Shree Roadlines', 'supplierState': '08', 'taxable': '20000'}, format='json')
    assert r.status_code == 201, r.data
    assert r.data['selfInvoiceNo'].startswith(f'RCM/{e.code}/') and r.data['cgst'] == '500.00' and r.data['igst'] == '0.00' and not r.data['itcEligible']
    r2 = acc.post('/api/v1/tax-working/rcm', {'entityId': str(e.pk), 'supplyDate': str(m), 'category': 'legal', 'supplier': 'Adv. Mehta', 'supplierState': '27', 'taxable': '10000'}, format='json')
    assert r2.data['igst'] == '1800.00' and r2.data['selfInvoiceNo'].endswith('0002')
    d = acc.get('/api/v1/tax-working/rcm', {'entity': str(e.pk), 'month': m.strftime('%Y-%m')}).data
    assert d['summary']['liability'] == '2800.00' and d['summary']['itc'] == '1800.00' and d['summary']['unpaid'] == 2
    assert acc.patch(f"/api/v1/tax-working/rcm?id={r.data['id']}&entity={e.pk}", {'paidChallan': 'CPIN123'}, format='json').status_code == 200
    assert acc.delete(f"/api/v1/tax-working/rcm?id={r.data['id']}&entity={e.pk}").status_code == 409
    from accounting import tax
    g = tax.gst(e, m)
    assert g['gstr3b']['rcm']['liability'] == '2800.00' and len(g['rcm']) == 2
