"""AUTO-01..05 acceptance: provenance + reasons, recent / templates, import dry run + rerun, OCR candidates + review, voice drafts, metrics."""
import io
import uuid
from datetime import timedelta

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone

from autofill import ocr
from autofill.models import DocumentExtraction, FieldProvenance, ImportRow
from core.models import Project
from files.models import FileObject
from iam.models import User
from labour.models import LabourWorker
from masters.models import Item
from procurement.tests.test_material_request import _create
from projects.tests.test_dpr import body as dpr_body, plan
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def U(n): return User.objects.get(username=n)
def sky(): return Project.objects.get(code='SKY')


def test_auto01_provenance_preserves_original_and_needs_reason_for_measured_baseline_override(client_for):
    eng = client_for('eng.sky')
    mr = _create(eng).data
    url = '/api/v1/field-provenance'
    base = {'resource': 'material_request', 'recordId': mr['id']}
    # measured qty came from an approved upstream record and was changed without reason → rejected
    r = eng.post(url, {**base, 'fields': [{'field': 'lines[0].qty', 'origin': 'upstream', 'originRef': 'PO/1', 'original': '10', 'value': '12'}]}, format='json')
    assert r.status_code == 422 and r.data['code'] == 'REASON_REQUIRED'
    r = eng.post(url, {**base, 'fields': [
        {'field': 'lines[0].qty', 'origin': 'upstream', 'originRef': 'PO/1', 'original': '10', 'value': '12', 'reason': 'Extra for wastage'},
        {'field': 'needBy', 'origin': 'master_default', 'original': '2026-12-14', 'value': '2026-12-14'},
        {'field': 'purpose', 'origin': 'assistant', 'original': 'Slab', 'value': 'Slab casting'},  # suggestion edited: no reason needed
        {'field': 'notes', 'origin': 'user', 'value': 'Call before delivery'}]}, format='json')
    assert r.status_code == 201, r.data
    rows = {x['field']: x for x in eng.get(f"{url}?resource=material_request&record={mr['id']}").data['items']}
    assert rows['lines[0].qty']['overridden'] and rows['lines[0].qty']['original'] == '10' and rows['lines[0].qty']['source'] == 'user'
    assert rows['needBy']['source'] == 'master_default' and not rows['needBy']['overridden'] and rows['purpose']['origin'] == 'assistant'
    # a later save keeps the first original; another project's engineer cannot read it
    eng.post(url, {**base, 'fields': [{'field': 'purpose', 'origin': 'user', 'value': 'Deck slab'}]}, format='json')
    assert FieldProvenance.objects.get(record_id=mr['id'], field='purpose').original_value == 'Slab'
    assert client_for('eng.met').get(f"{url}?resource=material_request&record={mr['id']}").status_code == 404
    # only drafts accept overrides
    from procurement.models import MaterialRequest
    MaterialRequest.objects.filter(pk=mr['id']).update(status='approved')
    assert eng.post(url, {**base, 'fields': [{'field': 'notes', 'origin': 'user', 'value': 'x'}]}, format='json').data['code'] == 'NOT_DRAFT'


def test_auto02_recent_selections_and_templates(client_for):
    eng, met = client_for('eng.sky'), client_for('eng.met')
    cem, tmt = Item.objects.get(code='CEM-OPC53'), Item.objects.get(code='STL-TMT12')
    assert eng.post('/api/v1/recent-selections', {'kind': 'item', 'ids': [str(cem.pk), str(tmt.pk)]}, format='json').status_code == 201
    eng.post('/api/v1/recent-selections', {'kind': 'item', 'ids': [str(cem.pk)]}, format='json')
    rec = eng.get('/api/v1/recent-selections?kind=item').data['items']
    assert rec[0]['id'] == str(cem.pk) and rec[0]['uses'] == 2 and rec[0]['label'].startswith('CEM-OPC53')
    tmt.is_active = False; tmt.save()
    assert [r['id'] for r in eng.get('/api/v1/recent-selections?kind=item').data['items']] == [str(cem.pk)]  # archived items drop out
    assert met.get('/api/v1/recent-selections?kind=item').data['items'] == []  # per user
    # templates: payload allowlist, shared with the project team, stale items removed on use
    p = sky()
    wbs = p.wbs.filter(is_active=True, children__isnull=True).first()
    payload = {'purpose': 'Pier cap pour', 'status': 'approved', 'lines': [{'itemId': str(cem.pk), 'wbsId': str(wbs.pk), 'qty': '50', 'documentNo': 'X'},
                                                                          {'itemId': str(tmt.pk), 'wbsId': str(wbs.pk), 'qty': '2'}]}
    r = eng.post('/api/v1/form-templates', {'form': 'material_request', 'name': 'Pier cap', 'payload': payload, 'projectId': str(p.pk), 'shared': True}, format='json')
    assert r.status_code == 201 and r.data['lines'] == 2
    t = r.data
    assert eng.post('/api/v1/form-templates', {'form': 'material_request', 'name': 'pier cap', 'payload': payload}, format='json').data['code'] == 'DUPLICATE_TEMPLATE'
    pm = client_for('pm.sky')
    assert [x['name'] for x in pm.get(f'/api/v1/form-templates?form=material_request&project={p.pk}').data['items']] == ['Pier cap']
    assert met.get(f'/api/v1/form-templates?form=material_request').data['items'] == []
    used = pm.post(f"/api/v1/form-templates/{t['id']}/use").data
    assert 'status' not in used['payload'] and [l['itemId'] for l in used['payload']['lines']] == [str(cem.pk)] and used['warnings'] and used['uses'] == 1
    assert 'documentNo' not in used['payload']['lines'][0]
    assert pm.delete(f"/api/v1/form-templates/{t['id']}").status_code == 403
    assert eng.delete(f"/api/v1/form-templates/{t['id']}").status_code == 204
    assert pm.get(f'/api/v1/form-templates?form=material_request&project={p.pk}').data['items'] == []


def _csv(rows):
    return io.BytesIO('\n'.join(rows).encode())


def _up(c, url, name, content, **data):
    f = io.BytesIO(content); f.name = name
    return c.post(url, {'file': f, **data}, format='multipart')


def test_auto02_item_import_dry_run_writes_nothing_then_partial_commit_and_rerun_skips_created_rows(client_for):
    admin, eng = client_for('superadmin'), client_for('eng.sky')
    assert _up(client_for('admin'), '/api/v1/import-jobs', 'i.csv', b'code,name,uom\nA,B,BAG\n', kind='items').status_code == 403  # company admin: corporate master is super-admin only
    good = 'code,name,uom,category,hsn,lotTracked\nPLT-18,Shuttering Plywood 18mm,SQM,,4412,no\nBND-WIRE,Binding Wire 18G,KG,Steel,7217,yes\n'
    bad = good + 'X,,LBS,,12,\nCEM-OPC53,Duplicate cement,BAG,,,\nPLT-18,Shuttering Plywood 18mm,SQM,,4412,no\n'
    assert _up(eng, '/api/v1/import-jobs', 'items.csv', bad.encode(), kind='items').status_code == 403  # site engineer cannot change the catalogue
    r = _up(admin, '/api/v1/import-jobs', 'items.csv', bad.encode(), kind='items')
    assert r.status_code == 201, r.data
    j = r.data
    st = {x['row']: x for x in j['rows']}
    assert j['status'] == 'validated' and (j['valid'], j['errors'], j['duplicates']) == (2, 2, 1)
    assert {e['field'] for e in st[4]['errors']} == {'name', 'uom', 'hsn'} and st[5]['errors'][0]['message'].startswith('An item with this code')
    assert st[6]['status'] == 'duplicate' and not Item.objects.filter(code='PLT-18').exists()  # dry run wrote nothing
    assert _up(admin, f"/api/v1/import-jobs/{j['id']}/commit", 'items.csv', good.encode()).data['code'] == 'FILE_CHANGED'
    c = _up(admin, f"/api/v1/import-jobs/{j['id']}/commit", 'items.csv', bad.encode()).data
    assert (c['status'], c['created'], c['errors']) == ('committed', 2, 2) and Item.objects.get(code='BND-WIRE').lot_tracked
    assert _up(admin, f"/api/v1/import-jobs/{j['id']}/commit", 'items.csv', bad.encode()).data['code'] == 'ALREADY_COMMITTED'
    # corrected file re-run: successful rows are skipped as duplicates, the fixed row is created once
    fixed = good + 'ANCHOR-16,Anchor bolt 16mm,NOS,,7318,\n'
    r2 = _up(admin, '/api/v1/import-jobs', 'fixed.csv', fixed.encode(), kind='items').data
    assert [x['status'] for x in r2['rows']] == ['duplicate', 'duplicate', 'valid'] and r2['rows'][0]['recordRef'] == 'PLT-18'
    c2 = _up(admin, f"/api/v1/import-jobs/{r2['id']}/commit", 'fixed.csv', fixed.encode()).data
    assert c2['created'] == 1 and Item.objects.filter(code__in=['PLT-18', 'BND-WIRE', 'ANCHOR-16']).count() == 3
    assert _up(admin, '/api/v1/import-jobs', 'x.csv', b'name,uom\nA,BAG\n', kind='items').data['code'] == 'MISSING_COLUMNS'
    assert b'code,name,uom' in admin.get('/api/v1/import-jobs/template?kind=items').content


def test_auto02_worker_import_masks_identity_and_uses_real_worker_rules(client_for):
    from labour.tests.test_labour import trade
    trade(client_for, code='MSN', name='Mason')
    sup, p = client_for('labour.sky'), sky()
    konkan = Vendor.objects.get(legal_name='Konkan Piling Works Pvt Ltd')
    head = 'name,idType,idNumber,trade,contractor,site,gender,birthYear,mobile,payMode,inductionOn\n'
    rows = (f'Ramesh Yadav,aadhaar,123412341234,MSN,{konkan.document_no},S1,male,1990,9876543210,cash,{timezone.localdate()}\n'
            'Suresh Pal,aadhaar,123412341234,MSN,,S1,male,1991,,cash,\n'  # same identity as row 2 → duplicate worker
            'Child Worker,aadhaar,999988887777,MSN,,,male,2015,,cash,\n')
    r = _up(sup, '/api/v1/import-jobs', 'workers.csv', (head + rows).encode(), kind='labour_workers', projectId=str(p.pk)).data
    assert [x['status'] for x in r['rows']] == ['valid', 'error', 'error'], r['rows']
    assert 'already registered' in r['rows'][1]['errors'][0]['message'] and '18–65' in r['rows'][2]['errors'][0]['message']
    assert r['rows'][0]['data']['idnumber'] == 'XXXX1234' and '123412341234' not in str(ImportRow.objects.filter(job_id=r['id']).values_list('data', flat=True))
    assert LabourWorker.objects.filter(name='Ramesh Yadav').count() == 0
    assert _up(client_for('labour.sky'), '/api/v1/import-jobs', 'w.csv', (head + rows).encode(), kind='labour_workers').data['code'] == 'VALIDATION_FAILED'
    assert _up(client_for('eng.met'), '/api/v1/import-jobs', 'w.csv', (head + rows).encode(), kind='labour_workers', projectId=str(p.pk)).status_code == 403
    c = _up(sup, f"/api/v1/import-jobs/{r['id']}/commit", 'workers.csv', (head + rows).encode()).data
    w = LabourWorker.objects.get(name='Ramesh Yadav')
    assert c['created'] == 1 and w.document_no == c['rows'][0]['recordRef'] and w.id_last4 == '1234' and w.status == 'draft'


def _file(user, owner, name='challan.png', ctype='image/png'):
    key = default_storage.save(f'test/{uuid.uuid4()}-{name}', ContentFile(b'\x89PNG fake'))
    return FileObject.objects.create(org_id=user.org_id, entity_id=owner.entity_id, owner_type='procurement.materialrequest', owner_id=owner.pk, filename=name,
                                     content_type=ctype, size=9, checksum_sha256='0' * 64, storage_key=key, status='complete', uploaded_by=user)


PAGE = [{'page': 1, 'lines': [
    {'text': 'Shree Ganesh Steel Traders GSTIN 27AAKFS1234K1Z3', 'conf': 0.93},
    {'text': 'Tax Invoice No: SGT/2026/0457 Date: 08/12/2026', 'conf': 0.91},
    {'text': 'Vehicle No MH 12 AB 4321', 'conf': 0.88},
    {'text': '1 STL-TMT12 TMT Bar Fe500D 12mm 4.250 MT 58,000.00 2,46,500.00', 'conf': 0.86},
    {'text': '2 Cement 50 BAG 380.00 19,000.00', 'conf': 0.62},
    {'text': 'CGST 9% 23,895.00', 'conf': 0.9}, {'text': 'SGST 9% 23,895.00', 'conf': 0.9},
    {'text': 'Grand Total 3,13,290.00', 'conf': 0.95}]}]


def test_auto03_ocr_candidates_match_masters_and_review_keeps_corrections(client_for, monkeypatch):
    mr = _create(client_for('eng.sky')).data
    from procurement.models import MaterialRequest
    f = _file(U('eng.sky'), MaterialRequest.objects.get(pk=mr['id']))
    monkeypatch.setattr(ocr, 'read_pages', lambda _f: PAGE)
    # supplier matches respect vendor visibility: a site engineer without vendor access gets no supplier candidate
    site = client_for('eng.sky').post('/api/v1/document-extractions', {'fileId': str(f.pk), 'docType': 'invoice'}, format='json').data
    assert 'supplier' not in {c['field'] for c in site['header']} and any('supplier' in w for w in site['warnings'])
    eng = client_for('buyer')  # procurement buyer: sees the request and the vendor master
    r = eng.post('/api/v1/document-extractions', {'fileId': str(f.pk), 'docType': 'invoice'}, format='json')
    assert r.status_code == 201, r.data
    x = r.data
    h = {c['field']: c for c in x['header']}
    sgt = Vendor.objects.get(gstin='27AAKFS1234K1Z3')
    assert h['supplier']['value'] == str(sgt.pk) and h['supplier']['page'] == 1 and h['supplier']['confidence'] == 0.93
    assert h['documentNo']['value'] == 'SGT/2026/0457' and h['taxAmount']['value'] == '47790.00' and h['totalAmount']['value'] == '313290.00'
    assert h['vehicleNo']['value'] == 'MH12AB4321' and h['documentDate']['value'] == '08/12/2026' and h['supplier']['needsReview']
    l1, l2 = x['lines']
    assert l1['itemId'] == str(Item.objects.get(code='STL-TMT12').pk) and l1['qty'] == '4.250' and l1['rate'] == '58000.00' and l1['uom'] == 'MT'
    assert l2['ambiguous'] and l2['itemId'] is None and len(l2['matches']) == 2 and l2['confidence'] < 0.7  # two cements → user must pick
    assert any(w.startswith('Low confidence') for w in x['warnings'])
    # review: every required field confirmed; corrections recorded; original file untouched
    bad = eng.post(f"/api/v1/document-extractions/{x['id']}/review", {'expectedVersion': 1, 'documentNo': 'SGT/2026/0457'}, format='json')
    assert bad.data['code'] == 'REVIEW_REQUIRED' and {'supplierId', 'taxAmount', 'lines'} <= set(bad.data['field_errors'] if 'field_errors' in bad.data else bad.data['fieldErrors'])
    cem = Item.objects.get(code='CEM-OPC53')
    ok = eng.post(f"/api/v1/document-extractions/{x['id']}/review", {'expectedVersion': 1, 'supplierId': str(sgt.pk), 'documentNo': 'SGT/2026/0457',
                                                                     'taxAmount': '47790.00', 'lines': [{'lineNo': 1, 'itemId': l1['itemId'], 'qty': '4.25', 'rate': '58000'},
                                                                                                        {'lineNo': 2, 'itemId': str(cem.pk), 'qty': '48'}]}, format='json')
    assert ok.status_code == 200, ok.data
    fields = {c['field'] for c in ok.data['correctionList']}
    assert fields == {'lines[1].itemId', 'lines[1].qty'} and ok.data['status'] == 'reviewed' and ok.data['reviewedBy']
    assert eng.post(f"/api/v1/document-extractions/{x['id']}/review", {'expectedVersion': 2}, format='json').data['code'] == 'NOT_REVIEWABLE'
    # re-read = new revision; history kept; other project cannot read
    r2 = eng.post('/api/v1/document-extractions', {'fileId': str(f.pk), 'docType': 'invoice'}, format='json').data
    assert r2['revision'] == 3 and [h['revision'] for h in eng.get(f'/api/v1/document-extractions?file={f.pk}').data['items']] == [3, 2, 1]
    assert DocumentExtraction.objects.get(pk=x['id']).status == 'reviewed'
    assert client_for('eng.met').post('/api/v1/document-extractions', {'fileId': str(f.pk), 'docType': 'invoice'}, format='json').status_code == 404
    assert eng.post('/api/v1/document-extractions', {'fileId': str(f.pk), 'docType': 'salary_slip'}, format='json').status_code == 422


def test_auto03_tesseract_tsv_lines_and_unavailable_engine_falls_back_to_manual(client_for, monkeypatch):
    tsv = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n' \
          '5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t90\tChallan\n5\t1\t1\t1\t1\t2\t0\t0\t1\t1\t80\tNo\n5\t1\t1\t1\t2\t1\t0\t0\t1\t1\t-1\t \n5\t1\t1\t1\t2\t2\t0\t0\t1\t1\t70\tAGG-20\n'
    assert ocr._tsv_lines(tsv) == [{'text': 'Challan No', 'conf': 0.85}, {'text': 'AGG-20', 'conf': 0.7}]
    eng = client_for('eng.sky')
    mr = _create(eng).data
    from procurement.models import MaterialRequest
    f = _file(U('eng.sky'), MaterialRequest.objects.get(pk=mr['id']))

    def boom(args): raise FileNotFoundError
    monkeypatch.setattr(ocr.subprocess, 'run', lambda *a, **k: boom(a))
    r = eng.post('/api/v1/document-extractions', {'fileId': str(f.pk), 'docType': 'challan'}, format='json')
    assert r.status_code == 503 and r.data['code'] == 'OCR_UNAVAILABLE'


def test_auto03_voice_drafts_hindi_and_english_ask_only_missing(client_for):
    eng, p = client_for('eng.sky'), sky()
    leaf = p.wbs.filter(is_active=True, children__isnull=True).order_by('code').first()
    r = eng.post('/api/v1/voice-drafts', {'kind': 'material_request', 'lang': 'hi', 'projectId': str(p.pk),
                                          'text': f'कल २० बैग सीमेंट OPC और 2 टन सरिया 12mm {leaf.code} के लिए'}, format='json')
    assert r.status_code == 200, r.data
    f = r.data['fields']
    assert f['needBy'] == str(timezone.localdate() + timedelta(days=1))
    assert [l.get('item', '').split(' — ')[0] for l in f['lines']] == ['CEM-OPC53', 'STL-TMT12'] and [l['qty'] for l in f['lines']] == ['20', '2']
    assert all(l['wbsId'] == str(leaf.pk) for l in f['lines']) and r.data['missing'] == []
    r = eng.post('/api/v1/voice-drafts', {'kind': 'material_request', 'lang': 'en', 'projectId': str(p.pk), 'text': '10 bags cement'}, format='json').data
    assert {m['field'] for m in r['missing']} == {'lines[0].item'} and len(r['missing'][0]['choices']) == 2  # OPC or PPC? asked, nothing else
    s = eng.post('/api/v1/voice-drafts', {'kind': 'quality_snag', 'projectId': str(p.pk), 'text': 'Honeycombing on P3 pier cap, urgent. Cover blocks missing.'}, format='json').data
    assert s['fields']['location'] == 'P3 pier cap' and s['fields']['severity'] == 'critical' and s['fields']['category'] == 'workmanship' and s['missing'] == []
    assert eng.post('/api/v1/voice-drafts', {'kind': 'quality_snag', 'projectId': str(Project.objects.get(code='MET').pk), 'text': 'crack'}, format='json').status_code == 404


def test_auto02_copy_previous_dpr_and_voice_dpr(seeded, client_for):
    s, site = plan(client_for)
    eng = client_for('eng.sky')
    assert eng.post(f'/api/v1/project-dprs/{s.pk}/reports', dpr_body(site, 'cp-1'), format='json').status_code == 201
    pre = eng.get(f'/api/v1/project-dprs/{s.pk}/prefill?site={site.pk}&date=2026-12-02').data
    prev = pre['previous']
    assert prev['reportDate'].isoformat() if hasattr(prev['reportDate'], 'isoformat') else prev['reportDate'] == '2026-12-01'
    assert prev['lines'] == [{'activityKey': 'A10', 'qty': '30', 'constraintNote': 'Rig breakdown 2 h'}] and len(prev['resources']) == 2 and prev['weather'] == 'Clear'
    assert prev['delays'][0]['category'] == 'equipment'
    v = eng.post('/api/v1/voice-drafts', {'kind': 'dpr', 'projectId': str(s.pk), 'siteId': str(site.pk), 'date': '2026-12-02',
                                          'text': 'aaj pile concreting 12 cum hua, 8 mistri aur 20 majdoor, barish se 2 ghante kaam ruka'}, format='json').data
    f = v['fields']
    assert f['lines'] == [{'activityKey': 'A10', 'name': 'Pile concreting', 'qty': '12'}]
    assert {(r['category'], r['count']) for r in f['resources']} == {('Skilled — mason', 8), ('Unskilled — helper', 20)}
    assert f['delays'][0]['category'] == 'weather' and f['delays'][0]['hoursLost'] == '2' and f['weather'] == 'Rain' and v['missing'] == []


def test_auto05_form_metrics_idempotent_summary_against_targets(client_for):
    eng, now = client_for('eng.sky'), timezone.now()
    p = sky()
    sid = str(uuid.uuid4())
    for i, (secs, outcome) in enumerate([(40, 'saved'), (50, 'saved'), (80, 'saved'), (30, 'failed'), (20, 'duplicate_blocked')]):
        b = {'sessionId': sid if i == 0 else str(uuid.uuid4()), 'form': 'material_request', 'startedAt': (now - timedelta(seconds=secs)).isoformat(), 'finishedAt': now.isoformat(),
             'fieldsTotal': 10, 'fieldsPrefilled': 6, 'fieldsCorrected': 1 if outcome == 'saved' else 0, 'outcome': outcome, 'projectId': str(p.pk), 'device': 'mobile',
             'sources': ['template', 'bogus']}
        assert eng.post('/api/v1/form-metrics', b, format='json').status_code == 201
    retry = eng.post('/api/v1/form-metrics', {**b, 'sessionId': sid, 'outcome': 'saved'}, format='json')
    assert retry.status_code == 200 and retry.data['recorded'] is False
    assert eng.get('/api/v1/form-metrics/summary').status_code == 403  # site engineers record, management reads
    s = client_for('mgmt').get('/api/v1/form-metrics/summary?days=7').data
    mr = next(x for x in s['forms'] if x['form'] == 'material_request')
    assert (mr['sessions'], mr['saved'], mr['medianSeconds'], mr['targetSeconds'], mr['meetsTarget']) == (5, 3, 50.0, 60, True)
    assert mr['prefilledPct'] == 60.0 and mr['correctionPct'] == round(100 * 3 / 18, 1) and mr['failurePct'] == 20.0 and mr['duplicatesPrevented'] == 1
    assert next(x for x in s['forms'] if x['form'] == 'dpr')['targetSeconds'] == 90 and client_for('admin').get('/api/v1/form-metrics/summary').status_code == 200
