"""PL-12 acceptance: a project-scope viewer sees only permitted projects; closed projects never enter totals."""
import pytest

from core.models import Project
from projects.models import ProjectProfile

pytestmark = pytest.mark.django_db


def test_portfolio_is_role_scoped_and_closed_projects_are_excluded_from_totals(seeded, client_for):
    sky, met = Project.objects.get(code='SKY'), Project.objects.get(code='MET')
    ProjectProfile.objects.update_or_create(project=sky, defaults={'contract_value': 1000})
    ProjectProfile.objects.update_or_create(project=met, defaults={'contract_value': 500})
    pm = client_for('pm.sky').get('/api/v1/projects-mis').data
    assert [r['code'] for r in pm['rows']] == ['SKY'] and pm['commercialHidden'] is True and pm['rows'][0]['contractValue'] is None  # client rule: PM does not see contract value
    mg = client_for('mgmt').get('/api/v1/projects-mis').data
    assert {'SKY', 'MET'} <= {r['code'] for r in mg['rows']} and 'GRN' not in {r['code'] for r in mg['rows']}
    assert mg['totals']['contractValue'] == '1500' and mg['rules']['scope']
    Project.objects.filter(pk=met.pk).update(status='closed')
    mg = client_for('mgmt').get('/api/v1/projects-mis').data
    assert 'MET' not in {r['code'] for r in mg['rows']}
    mg = client_for('mgmt').get('/api/v1/projects-mis?includeClosed=1').data
    assert 'MET' in {r['code'] for r in mg['rows']} and mg['totals']['contractValue'] == '1000' and mg['totals']['closedListed'] == 1
    assert client_for('vendor.admin').get('/api/v1/projects-mis').data['rows'] == []
    csv = client_for('mgmt').get('/api/v1/projects-mis/export')
    assert csv.status_code == 200 and b'SKY' in csv.content
