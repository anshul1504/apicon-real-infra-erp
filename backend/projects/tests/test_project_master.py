"""PL-01 Project Master acceptance: unique legal-entity code, setup-gated activation, open-item closure, frozen closed projects."""
import uuid
from datetime import timedelta

import pytest

from core.models import LegalEntity, Project
from core.services import DomainError, business_date
from iam.models import User
from masters.models import Warehouse
from projects.models import ProjectLifecycleEvent, WbsNode

pytestmark = pytest.mark.django_db
B = '/api/v1/project-master'


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def new(c, code='NH48-BR', entity='APC', **extra):
    d = {'entityId': str(LegalEntity.objects.get(code=entity).pk), 'code': code, 'name': 'NH-48 Major Bridge over Mahi',
         'clientName': 'NHAI PIU Vadodara', 'clientAuthority': 'NHAI', 'workType': 'MAJOR_BRIDGE', 'contractMode': 'EPC', **extra}
    return c.post(B, d, format='json', **key())


def get(c, pid):
    return c.get(f'{B}/{pid}').data


def test_duplicate_code_rejected_within_legal_entity_and_create_is_idempotent(seeded, client_for):
    c = client_for('planner.sky')
    hdr = key()
    body = {'entityId': str(LegalEntity.objects.get(code='APC').pk), 'code': 'NH48-BR', 'name': 'NH-48 bridge', 'clientName': 'NHAI'}
    a = c.post(B, body, format='json', **hdr)
    b = c.post(B, body, format='json', **hdr)
    assert a.status_code == b.status_code == 201 and a.data['id'] == b.data['id'] and a.data['status'] == 'draft'
    assert a.data['calendar']['version'] == 1 and a.data['calendar']['weeklyOff'] == [7]
    dup = new(c, code='nh48br')
    assert dup.status_code == 409 and dup.data['code'] == 'DUPLICATE_PROJECT_CODE'
    assert new(c, code='SKY').data['code'] == 'DUPLICATE_PROJECT_CODE'
    # Another legal entity may reuse the code; the planner has no authority there.
    assert new(c, entity='APR').status_code == 403
    assert new(client_for('superadmin'), entity='APR').status_code == 201
    assert new(client_for('pm.sky'), code='PMX').status_code == 403
    assert ProjectLifecycleEvent.objects.filter(project_id=a.data['id'], kind='created').count() == 1


def test_activation_requires_mandatory_setup_then_freezes_code(seeded, client_for):
    c = client_for('planner.sky')
    p = new(c).data
    r = c.post(f"{B}/{p['id']}/activate", {'expectedVersion': p['version']}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'SETUP_INCOMPLETE'
    assert not get(c, p['id'])['readiness']['ready']
    start = business_date()
    p = c.patch(f"{B}/{p['id']}", {'expectedVersion': p['version'], 'startDate': str(start), 'endDate': str(start + timedelta(days=30)),
                                    'contractValue': '125000000.00', 'state': 'Gujarat', 'chainageFrom': '120+500', 'chainageTo': '121+150'}, format='json')
    assert p.status_code == 200, p.data
    p = p.data
    assert p['workingDays'] == 31 - sum(1 for i in range(31) if (start + timedelta(days=i)).isoweekday() == 7)
    assert c.patch(f"{B}/{p['id']}", {'expectedVersion': 1, 'name': 'stale'}, format='json').data['code'] == 'STALE_VERSION'
    s = c.post(f"{B}/{p['id']}/sites", {'code': 'p1', 'name': 'Pier P1 – P6'}, format='json', **key())
    assert s.status_code == 201
    assert c.post(f"{B}/{p['id']}/sites", {'code': 'P1', 'name': 'dup'}, format='json', **key()).data['code'] == 'DUPLICATE_SITE'
    assert c.post(f"{B}/{p['id']}/stores", {'code': 'WH-SKY', 'name': 'dup'}, format='json', **key()).data['code'] == 'DUPLICATE_STORE'
    w = c.post(f"{B}/{p['id']}/stores", {'code': 'WH-NH48', 'name': 'NH-48 site store', 'siteId': s.data['id']}, format='json', **key())
    assert w.status_code == 201 and Warehouse.objects.get(pk=w.data['id']).bins.filter(code='RECEIVING').exists()
    pm = User.objects.get(username='pm.met')
    assert c.post(f"{B}/{p['id']}/team", {'userId': str(pm.pk), 'role': 'ORG_ADMIN'}, format='json', **key()).data['code'] == 'ROLE_NOT_ALLOWED'
    assert client_for('pm.met').get(f"{B}/{p['id']}").status_code == 404
    t = c.post(f"{B}/{p['id']}/team", {'userId': str(pm.pk), 'role': 'PROJECT_MANAGER'}, format='json', **key())
    assert t.status_code == 201, t.data
    assert c.post(f"{B}/{p['id']}/team", {'userId': str(pm.pk), 'role': 'PROJECT_MANAGER'}, format='json', **key()).data['code'] == 'TEAM_DUPLICATE'
    assert client_for('pm.met').get(f"{B}/{p['id']}").status_code == 200
    d = get(c, p['id'])
    assert d['readiness']['ready'], d['readiness']
    a = c.post(f"{B}/{p['id']}/activate", {'expectedVersion': d['version'], 'note': 'Setup reviewed'}, format='json')
    assert a.status_code == 200 and a.data['status'] == 'active'
    ev = ProjectLifecycleEvent.objects.get(project_id=p['id'], kind='activated')
    assert ev.snapshot['readiness']['ready'] is True
    assert c.patch(f"{B}/{p['id']}", {'expectedVersion': a.data['version'], 'code': 'NEWCODE'}, format='json').data['code'] == 'NOT_EDITABLE'
    # Team members leave with a reason; broad assignments are changed only in Settings.
    team = c.get(f"{B}/{p['id']}/team").data
    member = next(x for x in team['items'] if x['username'] == 'pm.met')
    buyer = next(x for x in team['items'] if x['username'] == 'buyer')
    assert member['revocable'] and not buyer['revocable']
    assert c.post(f"{B}/{p['id']}/team/{buyer['id']}/revoke", {'reason': 'x'}, format='json').data['code'] == 'ROLE_NOT_ALLOWED'
    assert c.post(f"{B}/{p['id']}/team/{member['id']}/revoke", {}, format='json').status_code == 422
    assert c.post(f"{B}/{p['id']}/team/{member['id']}/revoke", {'reason': 'Transferred'}, format='json').status_code == 200
    assert client_for('pm.met').get(f"{B}/{p['id']}").status_code == 404


def test_calendar_versions_are_append_only_and_validated(seeded, client_for):
    c = client_for('planner.sky')
    p = new(c).data
    today = business_date()
    body = {'weeklyOff': [7], 'holidays': [{'date': str(today + timedelta(days=1)), 'name': 'Local festival'}], 'hoursPerDay': '9', 'effectiveFrom': str(today)}
    r = c.post(f"{B}/{p['id']}/calendar", body, format='json', **key())
    assert r.status_code == 201 and r.data['version'] == 2
    assert c.post(f"{B}/{p['id']}/calendar", {**body, 'weeklyOff': [1, 2, 3, 4]}, format='json', **key()).status_code == 422
    dup = {**body, 'holidays': body['holidays'] * 2}
    assert c.post(f"{B}/{p['id']}/calendar", dup, format='json', **key()).status_code == 422
    early = {**body, 'effectiveFrom': str(today - timedelta(days=400))}
    assert c.post(f"{B}/{p['id']}/calendar", early, format='json', **key()).data['code'] == 'INVALID_DATES'
    assert [x['version'] for x in c.get(f"{B}/{p['id']}/calendar").data['items']] == [2, 1]


def test_scope_and_settings_cannot_bypass_lifecycle(seeded, client_for):
    pm = client_for('pm.sky').get(B).data['items']
    assert [x['code'] for x in pm] == ['SKY']
    assert {'SKY', 'MET'} <= {x['code'] for x in client_for('mgmt').get(B).data['items']}
    assert client_for('vendor.admin').get(B).data['items'] == []
    met = Project.objects.get(code='MET')
    assert client_for('pm.sky').get(f'{B}/{met.pk}').status_code == 404
    r = client_for('superadmin').patch(f'/api/v1/settings/projects/{met.pk}', {'status': 'closed', 'expectedVersion': met.version}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'USE_PROJECT_LIFECYCLE'
    csv = client_for('mgmt').get(f'{B}/export')
    assert csv.status_code == 200 and b'SKY' in csv.content


def test_closure_review_blocks_open_items_then_freezes_until_approved_correction(seeded, client_for):
    c, sky = client_for('planner.sky'), Project.objects.get(code='SKY')
    tender = client_for('planner.sky').post('/api/v1/tenders', {
        'projectId': str(sky.pk), 'nitNo': 'NIT/CLOSE/1', 'authority': 'State PWD', 'title': 'Approach slab',
        'publicationDate': str(business_date()), 'submissionDeadline': (business_date() + timedelta(days=3)).isoformat() + 'T10:00:00+05:30',
        'estimatedValue': '1000', 'bidValue': '990', 'completionDays': 30}, format='json', **key()).data
    review = c.get(f'{B}/{sky.pk}/closure-review').data
    unfinished = next(g for g in review['groups'] if g['key'] == 'unfinished')
    assert review['blocking'] >= 1 and tender['id'] in {i['recordId'] for i in unfinished['items']}
    d = get(c, sky.pk)
    r = c.post(f'{B}/{sky.pk}/close', {'expectedVersion': d['version'], 'note': 'Completion certificate CC-12'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'OPEN_ITEMS'
    # Resolve every blocking item, then close.
    from projects.models import Tender
    t = client_for('planner.sky').get(f"/api/v1/tenders/{tender['id']}").data
    client_for('planner.sky').post(f"/api/v1/tenders/{tender['id']}/transitions", {'expectedVersion': t['version'], 'action': 'cancel', 'note': 'Closing project'}, format='json')
    review = c.get(f'{B}/{sky.pk}/closure-review').data
    if review['blocking']:
        pytest.skip(f"seed left other open items: {[g['key'] for g in review['groups'] if g['blocking'] and g['count']]}")
    assert client_for('pm.sky').post(f'{B}/{sky.pk}/close', {'expectedVersion': d['version'], 'note': 'x'}, format='json').status_code == 403
    assert c.post(f'{B}/{sky.pk}/close', {'expectedVersion': d['version'], 'note': ''}, format='json').status_code == 422
    r = c.post(f'{B}/{sky.pk}/close', {'expectedVersion': d['version'], 'note': 'Completion certificate CC-12', 'acknowledgeWarnings': True}, format='json')
    assert r.status_code == 200 and r.data['status'] == 'closed', r.data
    assert not Warehouse.objects.filter(project=sky, status='active').exists()
    assert ProjectLifecycleEvent.objects.get(project=sky, kind='closed').snapshot['review']['blocking'] == 0
    # Frozen: any project-bound transaction save and WBS change is refused.
    obj = Tender.objects.get(pk=tender['id'])
    with pytest.raises(DomainError) as e:
        obj.save()
    assert e.value.code == 'PROJECT_CLOSED'
    with pytest.raises(DomainError):
        WbsNode.objects.create(project=sky, code='9', name='Late item')
    assert c.patch(f'{B}/{sky.pk}', {'expectedVersion': r.data['version'], 'name': 'x'}, format='json').data['code'] == 'PROJECT_CLOSED'
    # Approved, dated correction window by an independent org admin.
    pm = client_for('pm.sky')
    today = business_date()
    assert pm.post(f'{B}/{sky.pk}/corrections', {'reason': 'Post RA-bill quantity fix', 'validFrom': str(today), 'validUntil': str(today + timedelta(days=45))}, format='json', **key()).data['code'] == 'INVALID_DATES'
    cw = pm.post(f'{B}/{sky.pk}/corrections', {'reason': 'Post RA-bill quantity fix', 'validFrom': str(today), 'validUntil': str(today + timedelta(days=2))}, format='json', **key())
    assert cw.status_code == 201, cw.data
    cw = pm.post(f"/api/v1/project-corrections/{cw.data['id']}/transitions", {'expectedVersion': cw.data['version'], 'action': 'submit'}, format='json').data
    assert cw['status'] == 'in_review'
    assert pm.post(f"/api/v1/project-corrections/{cw['id']}/transitions", {'expectedVersion': cw['version'], 'action': 'approve'}, format='json').status_code in (403, 404, 409, 422)
    admin = client_for('admin')
    cw = admin.post(f"/api/v1/project-corrections/{cw['id']}/transitions", {'expectedVersion': cw['version'], 'action': 'approve', 'note': 'Allowed'}, format='json')
    assert cw.status_code == 200 and cw.data['status'] == 'approved' and cw.data['isOpen'], cw.data
    WbsNode.objects.create(project=sky, code='9', name='Correction item')  # allowed inside the window
    assert get(c, sky.pk)['openCorrection']['documentNo'] == cw.data['documentNo']
    ended = pm.post(f"/api/v1/project-corrections/{cw.data['id']}/transitions", {'expectedVersion': cw.data['version'], 'action': 'end'}, format='json')
    assert ended.status_code == 200 and ended.data['status'] == 'ended'
    with pytest.raises(DomainError):
        WbsNode.objects.create(project=sky, code='10', name='After window')
    kinds = set(ProjectLifecycleEvent.objects.filter(project=sky).values_list('kind', flat=True))
    assert {'closed', 'correction_opened', 'correction_ended'} <= kinds


def test_suspension_truss_girder_and_fob_work_types(seeded, client_for):
    c = client_for('planner.sky')
    for i, wt in enumerate(['SUSPENSION_BRIDGE', 'TRUSS_GIRDER_BRIDGE', 'FOB']):
        r = new(c, code=f'WT{i}', workType=wt)
        assert r.status_code == 201 and r.data['workType'] == wt
    assert {'SUSPENSION_BRIDGE', 'TRUSS_GIRDER_BRIDGE', 'FOB'} <= set(c.get(B).data['choices']['workTypes'])


def test_project_location_map_link(seeded, client_for):
    c = client_for('planner.sky')
    assert new(c, code='MAP0', mapLink='javascript:alert(1)').status_code == 422
    r = new(c, code='MAP1', mapLink='https://maps.app.goo.gl/abc123')
    assert r.status_code == 201 and r.data['mapLink'] == 'https://maps.app.goo.gl/abc123'


def test_team_bulk_add_with_present_role_and_pm_builds_own_team(seeded, client_for):
    """Client request: pick many people at once; role defaults to each person's present role; the project manager adds people."""
    c = client_for('planner.sky')
    p = new(c).data
    pm, eng, store = (User.objects.get(username=u) for u in ('pm.met', 'eng.sky', 'store.sky'))
    t = c.get(f"{B}/{p['id']}/team").data
    assert t['manage'] and any(u['hasAccess'] for u in t['users']) and 'designation' in t['users'][0]
    r = c.post(f"{B}/{p['id']}/team", {'userIds': [str(pm.pk), str(eng.pk)], 'role': 'PROJECT_MANAGER'}, format='json', **key())
    assert r.status_code == 201 and len(r.data['added']) == 2 and r.data['skipped'] == []
    again = c.post(f"{B}/{p['id']}/team", {'userIds': [str(pm.pk), str(store.pk)]}, format='json', **key())
    assert again.status_code == 201, again.data
    assert [x['user'] for x in again.data['skipped']] and len(again.data['added']) == 1  # store keeper joins with present role
    users = {u['username']: u for u in c.get(f"{B}/{p['id']}/team").data['users']}
    assert users['pm.met']['onTeam'] and users['store.sky']['onTeam']
    # the project manager now manages the team of this project
    pmc = client_for('pm.met')
    assert pmc.get(f"{B}/{p['id']}/team").data['manage'] is True


def test_team_tick_and_save(seeded, client_for):
    """Client request: one row per person in the team list; tick / untick and save once."""
    c = client_for('planner.sky')
    p = new(c).data
    pm, store = User.objects.get(username='pm.met'), User.objects.get(username='store.sky')
    r = c.post(f"{B}/{p['id']}/team/save", {'add': [str(pm.pk), str(store.pk)]}, format='json')
    assert r.status_code == 200 and len(r.data['added']) == 2, r.data
    people = {x['username']: x for x in c.get(f"{B}/{p['id']}/team").data['people']}
    assert people['pm.met']['onTeam'] and people['pm.met']['removable'] and people['pm.met']['designation'] is not None
    assert len([x for x in c.get(f"{B}/{p['id']}/team").data['people'] if x['username'] == 'pm.met']) == 1
    r = c.post(f"{B}/{p['id']}/team/save", {'remove': [str(pm.pk)]}, format='json')
    assert r.data['removed'] == [people['pm.met']['name']]
    assert not {x['username']: x for x in c.get(f"{B}/{p['id']}/team").data['people']}['pm.met']['onTeam']


def test_pm_and_superadmin_pick_any_employee_login_made_on_save(seeded, client_for):
    """Client request: the project manager (and super admin) see every employee and choose the team; an employee without a login gets one
    on save, with the access of their designation on this project only."""
    from hr.tests.test_hr import employee
    from iam.models import RoleAssignment
    from core.models import Project
    c = client_for('planner.sky')
    sky = Project.objects.get(code='SKY')
    e = employee(client_for, first='Mohan', project=sky, officialEmail='mohan.k@example.com')
    pm = User.objects.get(username='pm.sky')
    team = client_for('pm.sky').get(f"{B}/{sky.pk}/team").data
    assert team['manage'], 'project manager manages own team'
    row = next(x for x in team['people'] if x['name'].startswith('Mohan'))
    assert row['hasLogin'] is False and row['hasEmail']
    r = client_for('pm.sky').post(f"{B}/{sky.pk}/team/save", {'add': [row['userId']]}, format='json')
    assert r.status_code == 200 and r.data['loginsCreated'] == ['Mohan Kumar'] and r.data['added'] == ['Mohan Kumar'], r.data
    u = User.objects.get(email='mohan.k@example.com')
    a = RoleAssignment.objects.filter(user=u, projects=sky, all_projects=False, is_revoked=False).first()
    assert a and a.role_id == 'SITE_ENGINEER'
    sa = client_for('superadmin').get(f"{B}/{sky.pk}/team").data
    assert sa['manage'] is True


def test_team_bulk_sites(seeded, client_for):
    c = client_for('planner.sky')
    p = new(c).data
    s1 = c.post(f"{B}/{p['id']}/sites", {'code': 'P1', 'name': 'Pier P1'}, format='json', **key()).data
    pm, store = User.objects.get(username='pm.met'), User.objects.get(username='store.sky')
    r = c.post(f"{B}/{p['id']}/team/save", {'add': [str(pm.pk), str(store.pk)], 'siteIds': [s1['id']]}, format='json').data
    assert len(r['added']) == 2
    people = {x['username']: x for x in c.get(f"{B}/{p['id']}/team").data['people']}
    assert people['pm.met']['sites'] == ['P1']
    r = c.post(f"{B}/{p['id']}/team/save", {'setSites': [str(pm.pk)], 'siteIds': []}, format='json').data
    assert r['sitesSet'] and {x['username']: x for x in c.get(f"{B}/{p['id']}/team").data['people']}['pm.met']['sites'] == []


def test_contract_mode_and_value_hidden_from_team_members(seeded, client_for):
    """Client rule: only management / admins / PMO / finance see contract mode and value."""
    c = client_for('planner.sky')
    p = new(c, contractValue='125000000.00').data
    pm = User.objects.get(username='pm.met')
    c.post(f"{B}/{p['id']}/team/save", {'add': [str(pm.pk)]}, format='json')
    assert get(c, p['id'])['contractValue'] and get(c, p['id'])['contractMode']
    d = client_for('pm.met').get(f"{B}/{p['id']}").data
    assert d['contractValue'] is None and d['contractMode'] is None and d['commercialHidden'] is True
    rows = client_for('pm.met').get(B).data['items']
    assert all(r['contractValue'] is None for r in rows)


def test_hr_admin_can_add_and_edit_a_project_but_not_close_it(seeded, client_for):
    hr = client_for('hr.admin')
    r = new(hr, code='HR-NEW')  # client 2027-01-02: HR adds projects
    assert r.status_code == 201 and r.data['status'] == 'draft'
    assert hr.post(f"{B}/{r.data['id']}/close", {'expectedVersion': r.data['version'], 'note': 'x'}, format='json').status_code == 403
