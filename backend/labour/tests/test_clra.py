"""⭐ CLRA (Contract Labour Regulation & Abolition Act): a contractor with 20+ workmen on a project on any day needs a valid labour
licence (Form VI) — the roster is refused at submit / confirm without it; below 20 it is not required. Form XII register of
contractors lists nature of work, licence and the 30-day peak headcount."""
from datetime import timedelta

import pytest

from iam.models import User
from labour.tests.test_labour import TODAY, go, key, konkan, sky, trade
from vendors.models import VendorComplianceDocument

pytestmark = pytest.mark.django_db


def crew(client_for, t, n, on):
    p = sky(); c = client_for('labour.sky')
    r = c.post('/api/v1/labour-attendance', {'projectId': str(p.pk), 'siteId': str(p.sites.get(code='S1').pk), 'contractorId': str(konkan().pk), 'workDate': str(on),
                                             'shift': 'day', 'prefill': False,
                                             'lines': [{'basis': 'aggregate', 'tradeId': t['id'], 'headcount': n, 'correctionReason': 'Muster roll at pier P5'}]},
               format='json', **key())
    assert r.status_code == 201, r.data
    return r.data


def test_clra_licence_required_at_20_workmen_and_contractors_register(client_for):
    t = trade(client_for, 'MZD', 'Mazdoor', 'unskilled')
    c, eng = client_for('labour.sky'), client_for('eng.sky')
    small = crew(client_for, t, 12, TODAY - timedelta(days=3))  # below the CLRA threshold: no licence needed
    go(c, 'labour-attendance', small, 'submit'); assert go(eng, 'labour-attendance', small, 'approve')['status'] == 'approved'
    big = crew(client_for, t, 25, TODAY - timedelta(days=2))
    assert go(c, 'labour-attendance', big, 'submit', expect=409)['code'] == 'CLRA_LICENCE_REQUIRED'
    reg = client_for('pm.sky').get('/api/v1/labour-count/contractors-register', {'project': str(sky().pk)}).data
    row = next(x for x in reg['rows'] if x['contractor']['id'] == str(konkan().pk))
    assert row['licence'] is None and row['peakWorkmen30d'] == 12 and row['state'] == 'below_threshold' and 'Mazdoor' in row['natureOfWork']
    # an expired licence does not count; a valid approved one does
    v, u = konkan(), User.objects.get(username='buyer')
    kw = dict(org=v.org, entity=v.entity, vendor=v, document_type='labour_license', created_by=u, updated_by=u)
    VendorComplianceDocument.objects.create(reference='ALC/PUNE/CLRA/OLD', valid_from=TODAY - timedelta(days=400), expires_on=TODAY - timedelta(days=30),
                                            status='expired', **kw)
    assert go(c, 'labour-attendance', big, 'submit', expect=409)['code'] == 'CLRA_LICENCE_REQUIRED'
    VendorComplianceDocument.objects.create(reference='ALC/PUNE/CLRA/2026/118', valid_from=TODAY - timedelta(days=60), expires_on=TODAY + timedelta(days=300),
                                            status='approved', **kw)
    go(c, 'labour-attendance', big, 'submit'); assert go(eng, 'labour-attendance', big, 'approve')['status'] == 'approved'
    reg = client_for('pm.sky').get('/api/v1/labour-count/contractors-register', {'project': str(sky().pk)}).data
    row = next(x for x in reg['rows'] if x['contractor']['id'] == str(konkan().pk))
    assert row['state'] == 'licensed' and row['licence']['reference'] == 'ALC/PUNE/CLRA/2026/118' and row['peakWorkmen30d'] == 25 and reg['threshold'] == 20
    # another project's user cannot read this project's register
    assert client_for('pm.met').get('/api/v1/labour-count/contractors-register', {'project': str(sky().pk)}).status_code == 404
