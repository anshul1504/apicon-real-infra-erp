"""External logins (vendor / contractor / client) cannot read internal pick-lists or go-live data; employees don't see the people list of job profiles."""
import pytest
from iam.models import User

pytestmark = pytest.mark.django_db


def test_external_party_kept_out_of_internal_lists(seeded, client_for):
    staff = client_for('pm.sky')
    assert staff.get('/api/v1/machines/choices').status_code == 200
    ext = User.objects.filter(party_id__isnull=False, is_active=True).first()
    assert ext is not None
    from rest_framework.test import APIClient
    c = APIClient(); c.force_authenticate(ext)
    for p in ['/api/v1/machines/choices', '/api/v1/employees/choices', '/api/v1/it-tickets/choices', '/api/v1/go-live-data/status']:
        assert c.get(p).status_code == 404, p
    assert c.get('/api/v1/portal/rfqs').status_code == 200


def test_employee_does_not_see_people_in_job_profiles(seeded, client_for):
    emp = client_for('emp.sky')
    r = emp.get('/api/v1/access/job-profiles')
    assert r.status_code == 200 and all(not p['people'] for p in r.data['items'])
