"""HR-02 website link: only vacancies HR switched on are public (without budget), an application becomes one candidate with its
resume, resends and repeat applications never duplicate, and the endpoints are closed without the shared key."""
import io
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from files.models import FileObject
from hr.models import Candidate
from iam.models import User
from notify.models import Notification

from .test_hr import go, key, sky

pytestmark = pytest.mark.django_db
KEY = {'HTTP_X_CAREERS_KEY': 'test-key'}
JOBS, APPLY = '/api/v1/public/careers/vacancies', '/api/v1/public/careers/applications'


@pytest.fixture(autouse=True)
def switched_on(settings): settings.CAREERS_API_KEY = 'test-key'


def resume(color='white'):
    b = io.BytesIO(); Image.new('RGB', (20, 20), color).save(b, format='PNG')
    return SimpleUploadedFile('resume.png', b.getvalue(), content_type='image/png')


def send(ref=None, **extra):
    return APIClient().post(APPLY, {'ref': str(ref or uuid.uuid4()), 'name': 'Meera Joshi', 'email': 'meera.joshi@example.com', 'mobile': '+91 98111 22244',
                                    'experienceYears': '4', 'message': 'PSC girder work', 'resume': resume(), **extra}, format='multipart', **KEY)


def open_vacancy(client_for):
    line, hr, p = client_for('line.sky'), client_for('hr.admin'), sky()
    v = line.post('/api/v1/vacancies', {'entityId': str(p.entity_id), 'projectId': str(p.pk), 'title': 'Bridge engineer', 'designation': 'Engineer', 'positions': 2,
                                        'budgetCtc': '900000', 'justification': 'Internal note', 'websiteText': 'Girder erection'}, format='json', **key()).data
    go(line, 'vacancies', v, 'submit'); go(hr, 'vacancies', v, 'approve')
    return v


def test_closed_without_key(client_for, settings):
    assert APIClient().get(JOBS).status_code in (401, 403)
    assert APIClient().get(JOBS, HTTP_X_CAREERS_KEY='wrong').status_code in (401, 403)
    settings.CAREERS_API_KEY = ''
    assert APIClient().get(JOBS, HTTP_X_CAREERS_KEY='').status_code in (401, 403)


def test_vacancy_public_only_when_hr_shows_it(client_for):
    v = open_vacancy(client_for); hr = client_for('hr.admin')
    ids = lambda: [x['id'] for x in APIClient().get(JOBS, **KEY).data['results']]
    assert v['id'] not in ids()
    assert 'publish' not in client_for('line.sky').get(f"/api/v1/vacancies/{v['id']}").data['permittedTransitions']
    go(client_for('line.sky'), 'vacancies', v, 'publish', expect=403)
    assert go(hr, 'vacancies', v, 'publish')['onWebsite'] is True
    row = next(x for x in APIClient().get(JOBS, **KEY).data['results'] if x['id'] == v['id'])
    assert row['about'] == 'Girder erection' and '900000' not in str(row) and 'Internal note' not in str(row)
    go(hr, 'vacancies', v, 'hold', 'Paused')
    assert v['id'] not in ids()


def test_application_becomes_one_candidate_with_resume(client_for):
    v = open_vacancy(client_for); hr = client_for('hr.admin'); go(hr, 'vacancies', v, 'publish')
    ref = uuid.uuid4()
    r = send(ref, vacancyId=v['id'])
    assert r.status_code == 201, r.data
    again = send(ref, vacancyId=v['id'])
    assert again.status_code == 200 and again.data['documentNo'] == r.data['documentNo']
    c = Candidate.objects.get(website_ref=ref)
    assert (c.first_name, c.last_name, c.mobile, c.source, c.stage) == ('Meera', 'Joshi', '9811122244', 'website', 'applied')
    d = hr.get(f'/api/v1/candidates/{c.pk}').data
    assert d['vacancy']['id'] == v['id'] and d['notes'] == 'PSC girder work'
    f = FileObject.objects.get(owner_type='hr.candidate', owner_id=c.pk)
    assert hr.get(f'/api/v1/files/{f.pk}/download').status_code == 200
    assert client_for('line.met').get(f'/api/v1/files/{f.pk}/download').status_code == 404
    assert Notification.objects.filter(user__username='hr.admin', link=f'/hr/candidates/{c.pk}').exists()
    assert not User.objects.get(username='website.careers').is_active
    # same person, same role again: one record, the new resume is added, and a resend of that too changes nothing
    ref2 = uuid.uuid4()
    for _ in range(2): assert send(ref2, vacancyId=v['id'], resume=resume('blue')).status_code == 200
    assert Candidate.objects.filter(email='meera.joshi@example.com').count() == 1
    assert FileObject.objects.filter(owner_type='hr.candidate', owner_id=c.pk).count() == 2


def test_application_never_lost(client_for):
    # unknown / closed vacancy, bad phone and an unusable resume still reach HR, with a note
    r = send(vacancyId=str(uuid.uuid4()), appliedFor='Welder', mobile='12345', resume=SimpleUploadedFile('cv.pdf', b'not a pdf'))
    assert r.status_code == 201, r.data
    c = Candidate.objects.get(document_no=r.data['documentNo'])
    assert c.vacancy is None and c.applied_for == 'Welder' and 'not accepted' in c.notes and '12345' in c.notes
    assert send(email='not-an-email').status_code in (400, 422)
