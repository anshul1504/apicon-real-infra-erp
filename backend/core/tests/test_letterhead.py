"""Printed documents read the company block through /letterhead, limited to the user's own organisation."""
import uuid

import pytest

from core.models import Project

pytestmark = pytest.mark.django_db


def test_letterhead_by_entity_or_project_and_unknown_is_404(seeded, client_for):
    p = Project.objects.select_related('entity').get(code='SKY')
    c = client_for('eng.sky')
    by_entity = c.get('/api/v1/letterhead', {'entity': str(p.entity_id)})
    assert by_entity.status_code == 200 and by_entity.data['name'] == p.entity.name and set(by_entity.data) >= {'address', 'gstin', 'pan'}
    by_project = c.get('/api/v1/letterhead', {'project': str(p.pk)})
    assert by_project.status_code == 200 and by_project.data == by_entity.data
    assert c.get('/api/v1/letterhead', {'entity': str(uuid.uuid4())}).status_code == 404
    assert c.get('/api/v1/letterhead', {'entity': 'not-a-uuid'}).status_code == 404
    assert c.get('/api/v1/letterhead').status_code == 404
