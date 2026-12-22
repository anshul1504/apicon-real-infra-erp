"""Hiring flow: resume match against the job, automatic shortlist / regret mail, planned rounds on the calendar, offer letter
accepted on the candidate's own link within 7 days (else it lapses), joining letter + document upload (BGV), HR review and the
joining confirmation mail."""
import io
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from freezegun import freeze_time
from PIL import Image
from rest_framework.test import APIClient

from hr import hiring
from hr.models import Candidate
from hr.resume_match import extract_text
from meetings.models import Event

from .test_careers import APPLY, KEY, open_vacancy
from .test_hr import TODAY, go, key, uid

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def switched_on(settings): settings.CAREERS_API_KEY = 'test-key'


def pdf(text):
    """Tiny one-page PDF with a real text layer."""
    lines = ''.join(f'({t}) Tj 0 -16 Td ' for t in text.split('\n'))
    stream = f'BT /F1 11 Tf 40 780 Td {lines}ET'.encode()
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
            b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offs = bytearray(b'%PDF-1.4\n'), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += f'{i} 0 obj\n'.encode() + o + b'\nendobj\n'
    x = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode() + b''.join(f'{o:010d} 00000 n \n'.encode() for o in offs)
    out += f'trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF'.encode()
    return bytes(out)


GOOD = 'Ravi Kulkarni\nB.E. Civil Engineering 2014\n9 years in bridge construction\nPSC girders, segment launching, MIDAS Civil\nBridge engineer at L and T'
POOR = 'Sunil Verma\nB.Com 2019\nSales executive, 2 years\nRetail billing and customer service'


def png():
    b = io.BytesIO(); Image.new('RGB', (30, 30), 'white').save(b, format='PNG'); return b.getvalue()


def apply(v, name, email, data, filename='resume.pdf'):
    up = SimpleUploadedFile(filename, data, content_type='application/pdf' if filename.endswith('.pdf') else 'image/png')
    r = APIClient().post(APPLY, {'ref': str(uuid.uuid4()), 'vacancyId': v['id'], 'name': name, 'email': email, 'mobile': '9876501234',
                                 'experienceYears': '0', 'resume': up}, format='multipart', **KEY)
    assert r.status_code == 201, r.data
    return Candidate.objects.get(document_no=r.data['documentNo'])


def screening_job(client_for, match_min=60):
    v = open_vacancy(client_for); hr = client_for('hr.admin')
    go(hr, 'vacancies', v, 'publish')
    cur = hr.get(f"/api/v1/vacancies/{v['id']}").data
    r = hr.post(f"/api/v1/vacancies/{v['id']}/screening", {'expectedVersion': cur['version'], 'skills': 'PSC girders, segment launching, MIDAS',
                                                          'matchMin': match_min, 'roundPlan': ['Screening', 'Technical', 'HR']}, format='json')
    assert r.status_code == 200 and r.data['matchMin'] == match_min, r.data
    v = r.data
    from hr.models import Vacancy
    Vacancy.objects.filter(pk=v['id']).update(min_experience=5, qualification='B.E. Civil')
    return v


def test_resume_text_and_score():
    assert 'segment launching' in extract_text(pdf(GOOD)).lower()
    assert extract_text(b'not a resume') == ''


def test_website_resume_auto_shortlist_and_regret(client_for):
    v = screening_job(client_for)
    mail.outbox.clear()
    good = apply(v, 'Ravi Kulkarni', 'ravi.k@mailbox.in', pdf(GOOD))
    assert good.match_score >= 90 and good.stage == 'screening', (good.match_score, good.match_detail)
    assert good.match_detail['skills']['missing'] == [] and good.match_detail['experienceFromResume']
    assert any('shortlisted' in m.subject.lower() and m.to == ['ravi.k@mailbox.in'] for m in mail.outbox)
    poor = apply(v, 'Sunil Verma', 'sunil.v@mailbox.in', pdf(POOR))
    assert poor.stage == 'rejected' and poor.match_score < 60 and 'automatic' in poor.rejected_reason
    assert any('update on your application' in m.subject.lower() and m.to == ['sunil.v@mailbox.in'] for m in mail.outbox)
    scan = apply(v, 'Asha Rane', 'asha.r@mailbox.in', png(), 'resume.png')
    assert scan.stage == 'applied'  # picture-only resume: left for HR
    row = client_for('hr.admin').get(f'/api/v1/candidates/{good.pk}').data
    assert row['matchScore'] == good.match_score and row['matchMin'] == 60 and row['roundPlan'] == ['Screening', 'Technical', 'HR']


def offer_ready(client_for):
    v = screening_job(client_for)
    c = apply(v, 'Ravi Kulkarni', 'ravi.k@mailbox.in', pdf(GOOD))
    hr, cid = client_for('hr.admin'), str(c.pk)
    r = hr.post(f'/api/v1/candidates/{cid}/plan-rounds', {'names': ['Screening', 'Technical', 'HR', 'Management']}, format='json')
    assert r.status_code == 200 and [x['name'] for x in r.data['rounds']] == ['Screening', 'Technical', 'HR', 'Management']
    assert r.data['rounds'][0]['canRecord'] is False  # planned, not scheduled
    mail.outbox.clear()
    for i, rd in enumerate(r.data['rounds'][:3]):
        s = hr.post(f'/api/v1/candidates/{cid}/schedule-round', {'roundId': rd['id'], 'scheduledAt': (timezone.now() + timedelta(days=1, hours=i)).isoformat(),
                                                                 'interviewerId': uid('line.met'), 'mode': 'video' if i == 1 else 'in_person'}, format='json')
        assert s.status_code == 200, s.data
    tech = s.data['rounds'][1]
    assert tech['joinUrl'].startswith('https://meet.jit.si/BridgeLink-') and Event.objects.get(pk=tech['eventId']).online
    assert len([m for m in mail.outbox if 'Interview scheduled' in m.subject]) == 3
    # Management not needed: HR removes it by recording "no show"? no — it is simply left out by not planning; here it is closed as selected by HR
    for rd in s.data['rounds']:
        if rd['name'] == 'Management':
            hr.post(f'/api/v1/candidates/{cid}/schedule-round', {'roundId': rd['id'], 'scheduledAt': (timezone.now() + timedelta(days=2)).isoformat(),
                                                                 'interviewerId': uid('hr.head')}, format='json')
    for rd in hr.get(f'/api/v1/candidates/{cid}').data['rounds']:
        ok = hr.post(f'/api/v1/candidates/{cid}/round-result', {'roundId': rd['id'], 'result': 'selected', 'score': 8, 'feedback': 'Good'}, format='json')
        assert ok.status_code == 200, ok.data
    cur = hr.get(f'/api/v1/candidates/{cid}').data
    assert cur['roundsDone']
    up = hr.patch(f'/api/v1/candidates/{cid}', {'expectedVersion': cur['version'], 'offerDesignation': 'Engineer (Structures)', 'offerGrade': 'E2',
                                                'offerCtc': '880000', 'offerBasic': '30000', 'joiningDate': str(TODAY + timedelta(days=20))}, format='json')
    assert up.status_code == 200, up.data
    go(hr, 'candidates', up.data, 'submit')
    go(client_for('hr.head'), 'candidates', up.data, 'approve')
    return hr, cid


def test_offer_letter_accept_documents_and_confirmation(client_for):
    hr, cid = offer_ready(client_for)
    d = hr.get(f'/api/v1/candidates/{cid}').data
    assert d['canSendOffer']
    pv = hr.post(f'/api/v1/candidates/{cid}/letter-preview', {'kind': 'offer'}, format='json').data
    assert pv['templateName'] == 'Site engineering staff' and '8,80,000' in pv['text'] and 'Ravi Kulkarni' in pv['text']
    mail.outbox.clear()
    sent = hr.post(f'/api/v1/candidates/{cid}/send-offer', {'expectedVersion': d['version']}, format='json')
    assert sent.status_code == 200 and sent.data['mail']['sent'], sent.data
    url = sent.data['mail']['link']
    assert url in mail.outbox[-1].body or url in mail.outbox[-1].alternatives[0][0]
    token = url.rsplit('/join/', 1)[1]
    anon = APIClient()
    st = anon.get(f'/api/v1/public/join/{token}').data
    assert st['step'] == 'offer' and st['offer']['open'] and 'Engineer (Structures)' in st['offer']['letter'] and 'expectedCtc' not in str(st)
    assert anon.post(f'/api/v1/public/join/{token}/offer', {'accept': True, 'name': ''}, format='json').status_code == 422
    ok = anon.post(f'/api/v1/public/join/{token}/offer', {'accept': True, 'name': 'Ravi Kulkarni'}, format='json')
    assert ok.status_code == 200 and ok.data['step'] == 'accepted'
    assert anon.post(f'/api/v1/public/join/{token}/offer', {'accept': False}, format='json').status_code == 409
    # joining letter + documents
    d = hr.get(f'/api/v1/candidates/{cid}').data
    j = hr.post(f'/api/v1/candidates/{cid}/send-joining', {'expectedVersion': d['version'], 'joiningDate': str(TODAY + timedelta(days=15)),
                                                           'items': ['photo', 'pan', 'education', 'experience', 'edu_check']}, format='json')
    assert j.status_code == 200, j.data
    assert anon.get(f'/api/v1/public/join/{token}').status_code == 404  # the old link stopped working
    token = j.data['mail']['link'].rsplit('/join/', 1)[1]
    st = anon.get(f'/api/v1/public/join/{token}').data
    assert st['step'] == 'documents' and [x['code'] for x in st['joining']['documents']] == ['photo', 'pan', 'education', 'experience']
    for code in ('photo', 'pan', 'education'):
        u = anon.post(f'/api/v1/public/join/{token}/documents', {'code': code, 'file': SimpleUploadedFile(f'{code}.png', png(), content_type='image/png')}, format='multipart')
        assert u.status_code == 201, u.data
    bad = anon.post(f'/api/v1/public/join/{token}/documents', {'code': 'pan', 'file': SimpleUploadedFile('x.exe', b'MZ\x90\x00', content_type='application/octet-stream')}, format='multipart')
    assert bad.status_code == 422
    d = hr.get(f'/api/v1/candidates/{cid}').data
    assert d['bgvStatus'] == 'submitted'
    items = {i['code']: i for i in d['bgvItems']}
    assert hr.post(f'/api/v1/candidates/{cid}/bgv-decision', {'result': 'cleared'}, format='json').data['code'] == 'BGV_INCOMPLETE'
    mail.outbox.clear()
    assert hr.post(f'/api/v1/candidates/{cid}/bgv-review', {'itemId': items['pan']['id'], 'status': 'rejected'}, format='json').status_code == 422
    assert hr.post(f'/api/v1/candidates/{cid}/bgv-review', {'itemId': items['pan']['id'], 'status': 'rejected', 'note': 'Photo is blurred'}, format='json').status_code == 200
    assert 'upload a document again' in mail.outbox[-1].subject.lower()
    st = anon.get(f'/api/v1/public/join/{token}').data
    assert next(x for x in st['joining']['documents'] if x['code'] == 'pan')['note'] == 'Photo is blurred'
    anon.post(f'/api/v1/public/join/{token}/documents', {'code': 'pan', 'file': SimpleUploadedFile('pan2.png', png(), content_type='image/png')}, format='multipart')
    for code in ('photo', 'pan', 'education', 'edu_check'):
        r = hr.post(f'/api/v1/candidates/{cid}/bgv-review', {'itemId': items[code]['id'], 'status': 'verified'}, format='json')
        assert r.status_code == 200, r.data
    mail.outbox.clear()
    done = hr.post(f'/api/v1/candidates/{cid}/bgv-decision', {'result': 'cleared'}, format='json')
    assert done.status_code == 200 and done.data['bgvStatus'] == 'cleared'
    assert 'joining confirmed' in mail.outbox[-1].subject.lower()
    assert anon.get(f'/api/v1/public/join/{token}').data['step'] == 'confirmed'
    assert anon.post(f'/api/v1/public/join/{token}/documents', {'code': 'experience', 'file': SimpleUploadedFile('e.png', png(), content_type='image/png')}, format='multipart').status_code == 410


def test_offer_lapses_after_7_days_and_decline(client_for):
    hr, cid = offer_ready(client_for)
    d = hr.get(f'/api/v1/candidates/{cid}').data
    link = hr.post(f'/api/v1/candidates/{cid}/send-offer', {'expectedVersion': d['version']}, format='json').data['mail']['link']
    token = link.rsplit('/join/', 1)[1]
    with freeze_time(timezone.now() + timedelta(days=7, hours=1)):
        assert hiring.expire_offers() == 1
        st = APIClient().get(f'/api/v1/public/join/{token}').data
        assert st['step'] == 'lapsed'
    c = Candidate.objects.get(pk=cid)
    assert c.stage == 'withdrawn' and '7 days' in c.rejected_reason
    # a second candidate declines
    c.stage, c.offer_answered_at, c.offer_expires_at = 'offer', None, timezone.now() + timedelta(days=7)
    c.save()
    r = APIClient().post(f'/api/v1/public/join/{token}/offer', {'accept': False, 'reason': 'Got another offer'}, format='json')
    assert r.status_code == 200 and r.data['step'] == 'declined'
    assert 'Got another offer' in Candidate.objects.get(pk=cid).rejected_reason


def test_letter_templates_hr_only(client_for):
    hr = client_for('hr.admin')
    r = hr.get('/api/v1/letter-templates')
    assert r.status_code == 200 and {t['kind'] for t in r.data['results']} == {'offer', 'joining'} and 'ctc' in r.data['placeholders']
    t = r.data['results'][0]
    assert hr.patch(f"/api/v1/letter-templates/{t['id']}", {'expectedVersion': t['version'], 'name': 'Site staff v2'}, format='json').data['version'] == 2
    assert hr.patch(f"/api/v1/letter-templates/{t['id']}", {'expectedVersion': t['version'], 'name': 'x'}, format='json').status_code == 409
    new = hr.post('/api/v1/letter-templates', {'kind': 'offer', 'name': 'Surveyor', 'designation': 'Surveyor', 'body': 'Dear {name}, we offer you {designation} at Rs. {ctc} a year.'}, format='json')
    assert new.status_code == 201
    assert client_for('eng.sky').get('/api/v1/letter-templates').status_code == 403
