"""E2E-06 Tenant / parking: R&R household verified (proof + PM approval) → entitlement → final unit allotment → handover with
proof → optional parking bay for the household (party = R&R case, shown by case no. only) against an available bay → HR confirms
→ audit trail. Competing allotment of the same unit and competing confirmation of the same bay are refused; a user cannot request
parking for a case they are not assigned to (impersonation); once the officer's case assignment is revoked they lose the case."""
from datetime import timedelta

import pytest

from core.models import AuditEvent
from core.services import business_date
from iam.models import RoleAssignment
from hr.tests.test_hr import attach, go, key, sky
from hr.tests.test_property import allot, verified

pytestmark = pytest.mark.django_db
TODAY = business_date()


def test_e2e06_tenant_verified_allotted_handed_over_then_parking_with_conflicts_and_scope(client_for):
    redev, pm, hr = client_for('redev.sky'), client_for('pm.sky'), client_for('hr.admin')
    case = verified(client_for)
    assert case['status'] == 'approved' and case['milestones']['entitlement_approved']
    unit = redev.post('/api/v1/rehab-units', {'projectId': str(sky().pk), 'building': 'R-2', 'unitNo': '101', 'floor': '1', 'usage': 'residential', 'carpetArea': '27.88'},
                      format='json').data
    # parking before any allotment is refused
    op = client_for('parking')
    bay = op.post('/api/v1/parking/bay', {'entityId': case['entityId'], 'projectId': str(sky().pk), 'building': 'R-2', 'level': 'G', 'code': 'R2-G01', 'category': 'car'},
                  format='json')
    assert bay.status_code == 201, bay.data
    bay = bay.data
    body = {'bayId': bay['id'], 'partyKind': 'tenant', 'tenantCaseId': case['id'], 'vehicleNo': 'MH 14 TN 4321', 'vehicleKind': 'car',
            'startDate': str(TODAY), 'endDate': str(TODAY + timedelta(days=180)), 'purpose': 'Rehab household parking'}
    early = redev.post('/api/v1/parking', body, format='json', **key())
    assert early.status_code == 422 and 'tenantCaseId' in early.data['fieldErrors']
    a = allot(redev, case, unit)
    go(redev, 'tenant-allotments', a, 'submit'); a = go(pm, 'tenant-allotments', a, 'approve')
    # competing allotment of the same unit needs an override (not silently allowed)
    other = verified(client_for, surveyRef='PAH-P4-061', headName='Kiran More', originStructure='S-161')
    assert allot(redev, other, unit, expect=409)['code'] == 'ALLOTMENT_CONFLICT'
    attach(redev, a, 'hr.tenantallotment')
    assert go(redev, 'tenant-allotments', a, 'handover', note='Key receipt KR-E2E')['status'] == 'handed_over'
    # parking for the household: the R&R officer requests, HR confirms; the bay shows the case no., never the household name
    r = redev.post('/api/v1/parking', body, format='json', **key())
    assert r.status_code == 201, r.data
    p = r.data
    assert p['partyName'].startswith('R&R ') and 'Bhosale' not in p['partyName'] and p['tenantCase']['id'] == case['id'] and p['vehicleNo'] == 'MH14TN4321'
    go(redev, 'parking', p, 'submit')
    assert go(redev, 'parking', p, 'approve', expect=403)
    assert go(hr, 'parking', p, 'approve')['status'] == 'approved'
    assert 'Bhosale' not in str(op.get(f"/api/v1/parking/{p['id']}").data)
    # competing confirmation of the same bay is refused
    rival = op.post('/api/v1/parking', {**body, 'partyKind': 'contractor', 'partyName': 'Crane operator', 'tenantCaseId': None, 'vehicleNo': 'MH04CR0001',
                                        'startDate': str(TODAY + timedelta(days=10)), 'endDate': str(TODAY + timedelta(days=20))}, format='json', **key()).data
    go(op, 'parking', rival, 'submit')
    assert go(hr, 'parking', rival, 'approve', expect=409)['code'] == 'BAY_OVERLAP'
    # impersonation: someone not assigned to the case cannot request parking in its name
    met_officer = client_for('emp.sky')
    bad = met_officer.post('/api/v1/parking', body, format='json', **key())
    assert bad.status_code in (403, 404, 422) and (bad.status_code != 422 or 'tenantCaseId' in bad.data.get('fieldErrors', {}))
    # audit trail of the journey
    for oid in (case['id'], a['id'], p['id']):
        assert AuditEvent.objects.filter(object_id=oid).count() >= 2, oid
    # revoked case assignment: the officer no longer sees the case
    RoleAssignment.objects.filter(user__username='redev.sky', role_id='REDEVELOPMENT_OFFICER').delete()
    assert client_for('redev.sky').get(f"/api/v1/tenant-cases/{case['id']}").status_code in (403, 404)
