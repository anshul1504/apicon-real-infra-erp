"""⭐ IT-01..06 acceptance.
IT-01: any signed-in user reports an issue with page / module / device / trace id; an exact retry (same client draft id) returns the same ticket.
IT-02: SLA snapshot by priority (configurable), start / resolve / close / reopen with reasons, internal notes hidden from the requester,
       one overdue reminder per breach per reopen cycle through the outbox; requester sees only own and watched tickets.
IT-03: access request → company administrator approval creates a dated RoleAssignment with the IAM rules (no admin roles, overlap blocked,
       self-approval blocked, privileged role bumps the security version); IT support can triage but not approve.
IT-04: health middleware records 5xx (type + location only), 401 and 403; the dashboard shows them, outbox lag and backup state; an
       event converts into a ticket with its trace id.
IT-05: a ticket references an IT asset in the requester's custody (no separate register).
IT-06: IT support sees tickets and health but no business data; Ask Span reports ticket status in the user's scope."""
import uuid
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.test import RequestFactory
from django.utils import timezone

from assistant import tools
from core.models import OutboxEvent
from core.services import business_date
from helpdesk import services as svc
from helpdesk.middleware import HealthMiddleware, route_of
from helpdesk.models import HealthEvent, Ticket, BackupRun
from iam.models import RoleAssignment, User
from hr.tests.test_hr import key, sky, uid

pytestmark = pytest.mark.django_db
API = '/api/v1/it-tickets'


def report(c, **kw):
    body = {'clientDraftId': str(uuid.uuid4()), 'summary': 'GRN save button gives error', 'description': 'Clicked save on GRN, red error shown',
            'category': 'bug', 'priority': 'high', 'pageUrl': '/procurement/grn/new', 'module': 'procurement', 'device': 'Chrome 131 · macOS · 1440×900',
            'traceId': 'abc123', **kw}
    r = c.post(API, body, format='json', **key())
    assert r.status_code in (200, 201), r.data
    return r.data, body


def act(c, t, action, note='', expect=200):
    cur = c.get(f'{API}/{t["id"]}').data
    r = c.post(f'{API}/{t["id"]}/transitions', {'expectedVersion': cur['version'], 'action': action, 'note': note}, format='json')
    assert r.status_code == expect, r.data
    return r.data


def test_report_issue_dedupe_sla_lifecycle_internal_notes_and_requester_scope(client_for):
    eng, other, it = client_for('eng.sky'), client_for('store.sky'), client_for('it.support')
    t, body = report(eng)
    assert t['documentNo'].startswith('ITK/') and t['status'] == 'open' and t['module'] == 'procurement' and t['traceId'] == 'abc123'
    assert t['slaResponseHours'] == 4 and t['slaResolveHours'] == 24  # high priority default SLA
    again = eng.post(API, body, format='json', **key())  # exact retry with a new idempotency key but the same client draft id
    assert again.status_code == 200 and again.data['id'] == t['id'] and Ticket.objects.count() == 1
    assert other.get(f'{API}/{t["id"]}').status_code == 404 and other.get(API).data['items'] == []  # requester scope
    assert [x['id'] for x in it.get(API).data['items']] == [t['id']]  # IT sees the company desk
    # requester cannot work the ticket; IT starts, adds an internal note and a public reply
    assert 'start' not in eng.get(f'{API}/{t["id"]}').data['permittedTransitions']
    assert eng.post(f'{API}/{t["id"]}/comments', {'body': 'secret', 'internal': True}, format='json').status_code == 403
    act(it, t, 'start')
    assert it.post(f'{API}/{t["id"]}/comments', {'body': 'Looks like a stale version; checking logs', 'internal': True}, format='json').status_code == 201
    assert it.post(f'{API}/{t["id"]}/comments', {'body': 'Please retry after refresh', 'internal': False}, format='json').status_code == 201
    mine = eng.get(f'{API}/{t["id"]}').data
    assert [c['body'] for c in mine['comments']] == ['Please retry after refresh'] and mine['assignee']['id'] == uid('it.support') and mine['firstResponseAt']
    # watcher gains read access
    cur = eng.get(f'{API}/{t["id"]}').data
    assert eng.post(f'{API}/{t["id"]}/watchers', {'expectedVersion': cur['version'], 'watchers': [uid('store.sky')]}, format='json').status_code == 200
    assert other.get(f'{API}/{t["id"]}').status_code == 200
    # resolve needs a note; requester closes then reopens with a reason; stale version refused
    act(it, t, 'resolve', expect=422)
    act(it, t, 'resolve', 'Cleared cached form version')
    stale = eng.post(f'{API}/{t["id"]}/transitions', {'expectedVersion': 1, 'action': 'close'}, format='json')
    assert stale.status_code == 409
    act(eng, t, 'reopen', expect=422)
    r = act(eng, t, 'reopen', 'Still failing on second GRN')
    assert r['status'] == 'in_progress' and r['reopenCount'] == 1 and r['resolvedAt'] is None
    act(it, t, 'resolve', 'Fixed validation on GRN line')
    assert act(eng, t, 'close')['status'] == 'closed'
    assert eng.post(f'{API}/{t["id"]}/comments', {'body': 'thanks'}, format='json').status_code == 409
    # bad input
    assert eng.post(API, {'clientDraftId': str(uuid.uuid4()), 'summary': 'x', 'priority': 'urgent'}, format='json').status_code == 422


def test_sla_config_overdue_reminder_once_per_cycle_assignment_and_auto_close(client_for):
    eng, it, lead = client_for('eng.sky'), client_for('it.support'), client_for('it.lead')
    assert eng.put(f'{API}/sla', {'rows': [{'priority': 'medium', 'responseHours': 2, 'resolveHours': 10}]}, format='json').status_code == 403
    bad = it.put(f'{API}/sla', {'rows': [{'priority': 'medium', 'responseHours': 10, 'resolveHours': 2}]}, format='json')
    assert bad.status_code == 422
    ok = it.put(f'{API}/sla', {'rows': [{'priority': 'medium', 'responseHours': 2, 'resolveHours': 10}]}, format='json')
    assert ok.status_code == 200 and next(r for r in ok.data['items'] if r['priority'] == 'medium')['responseHours'] == 2
    t, _ = report(eng, priority='medium')
    assert t['slaResponseHours'] == 2 and t['slaResolveHours'] == 10
    # assignment only to IT staff of the company
    cur = it.get(f'{API}/{t["id"]}').data
    assert it.post(f'{API}/{t["id"]}/assign', {'expectedVersion': cur['version'], 'assigneeId': uid('eng.sky')}, format='json').status_code == 422
    assert eng.post(f'{API}/{t["id"]}/assign', {'expectedVersion': cur['version'], 'assigneeId': uid('it.lead')}, format='json').status_code == 403
    r = it.post(f'{API}/{t["id"]}/assign', {'expectedVersion': cur['version'], 'assigneeId': uid('it.lead'), 'note': 'network'}, format='json')
    assert r.status_code == 200 and r.data['assignee']['id'] == uid('it.lead')
    # breach → exactly one reminder per breach, to the assignee
    later = timezone.now() + timedelta(hours=11)
    assert svc.sweep(later)['reminders'] == 2  # response + resolution
    assert svc.sweep(later)['reminders'] == 0
    ev = OutboxEvent.objects.filter(topic='it_ticket.overdue', source_event_id__startswith=f'it_ticket:{t["id"]}')
    assert ev.count() == 2 and all(e.payload['notify'] == [uid('it.lead')] for e in ev)
    # resolve → reopen starts a new cycle → a new resolution reminder is allowed
    act(lead, t, 'start'); act(lead, t, 'resolve', 'Switch port replaced'); act(eng, t, 'reopen', 'Drops again')
    assert svc.sweep(timezone.now() + timedelta(hours=11))['reminders'] == 1
    # auto-close 7 days after resolution
    act(lead, t, 'resolve', 'Cable replaced')
    Ticket.objects.filter(pk=t['id']).update(resolved_at=timezone.now() - timedelta(days=8))
    assert svc.sweep()['autoClosed'] == 1 and Ticket.objects.get(pk=t['id']).status == 'closed'


def test_access_request_approved_through_iam_rules_self_and_it_cannot_approve(client_for):
    eng, it, admin = client_for('eng.sky'), client_for('it.support'), client_for('admin')
    p = sky()
    A = '/api/v1/access-requests'
    base = {'entityId': str(p.entity_id), 'roleCode': 'STORE_KEEPER', 'projectIds': [str(p.pk)], 'justification': 'Covering store on night shift'}
    assert eng.post(A, {**base, 'roleCode': 'ORG_ADMIN'}, format='json', **key()).status_code == 422
    assert eng.post(A, {**base, 'roleCode': 'SITE_ENGINEER'}, format='json', **key()).status_code == 409  # already holds it (overlap)
    assert eng.post(A, {**base, 'projectIds': []}, format='json', **key()).status_code == 422
    r = eng.post(A, base, format='json', **key())
    assert r.status_code == 201 and r.data['status'] == 'in_review' and r.data['documentNo'].startswith('ACR/')
    assert eng.post(A, base, format='json', **key()).status_code == 409  # duplicate pending request
    ar = r.data
    assert 'approve' not in it.get(f'{A}/{ar["id"]}').data['permittedTransitions']
    assert it.post(f'{A}/{ar["id"]}/transitions', {'expectedVersion': ar['version'], 'action': 'approve'}, format='json').status_code == 403
    assert eng.post(f'{A}/{ar["id"]}/transitions', {'expectedVersion': ar['version'], 'action': 'approve'}, format='json').status_code == 403
    assert admin.get(f'{A}?view=to_approve').data['items'][0]['id'] == ar['id']
    before = User.objects.get(username='eng.sky').security_version
    done = admin.post(f'{A}/{ar["id"]}/transitions', {'expectedVersion': ar['version'], 'action': 'approve', 'note': 'ok'}, format='json')
    assert done.status_code == 200 and done.data['status'] == 'approved' and done.data['assignmentId']
    a = RoleAssignment.objects.get(pk=done.data['assignmentId'])
    assert a.role_id == 'STORE_KEEPER' and a.user.username == 'eng.sky' and list(a.projects.all()) == [p] and a.granted_by.username == 'admin'
    assert User.objects.get(username='eng.sky').security_version == before  # store keeper is not privileged
    # privileged role → security version bump (forces re-authentication), same as Settings
    acc = client_for('accounts')
    r2 = acc.post(A, {**base, 'roleCode': 'FINANCE_CHECKER', 'projectIds': [], 'allProjects': True}, format='json', **key())
    assert r2.status_code == 201
    before = User.objects.get(username='accounts').security_version
    admin.post(f'{A}/{r2.data["id"]}/transitions', {'expectedVersion': r2.data['version'], 'action': 'approve'}, format='json')
    assert User.objects.get(username='accounts').security_version == before + 1
    # reject needs a reason; requester may withdraw
    r3 = eng.post(A, {**base, 'roleCode': 'GATE_OPERATOR'}, format='json', **key()).data
    assert admin.post(f'{A}/{r3["id"]}/transitions', {'expectedVersion': r3['version'], 'action': 'reject'}, format='json').status_code == 422
    assert eng.post(f'{A}/{r3["id"]}/transitions', {'expectedVersion': r3['version'], 'action': 'cancel'}, format='json').data['status'] == 'cancelled'


def test_health_middleware_dashboard_backup_and_convert_to_ticket(client_for):
    it, eng = client_for('it.support'), client_for('eng.sky')
    rf = RequestFactory()

    def boom(request): raise RuntimeError('salary 99999 leaked')  # message must not be stored

    mw = HealthMiddleware(lambda r: _crash(mw, r, boom))
    req = rf.get(f'/api/v1/journals/{uuid.uuid4()}')
    req.user = User.objects.get(username='eng.sky')
    resp = mw(req)
    assert resp.status_code == 500
    e = HealthEvent.objects.get(kind='server_error')
    assert e.route == '/api/v1/journals/:id' and e.error.startswith('RuntimeError at ') and '99999' not in e.error
    assert route_of('/api/v1/it-tickets/12/') == '/api/v1/it-tickets/:id/'
    assert eng.get('/api/v1/system-health').status_code == 404  # requesters do not see telemetry
    call_command('record_backup', status='ok', size=1024, location='nas://backup/2026-12-11', restore_tested=True)
    h = it.get('/api/v1/system-health?hours=24').data
    assert h['counts']['server_error'] == 1 and h['backup']['state'] == 'ok' and h['backup']['restoreTestedAt']
    assert 'pending' in h['outbox'] and h['tickets']['open'] == 0
    BackupRun.objects.create(status='failed')
    assert it.get('/api/v1/system-health').data['backup']['state'] == 'failed'
    # convert the error into a ticket with its trace id; a requester cannot convert
    assert eng.post(API, {'clientDraftId': str(uuid.uuid4()), 'summary': 'x', 'healthEventId': e.pk}, format='json', **key()).status_code == 403
    t = it.post(API, {'clientDraftId': str(uuid.uuid4()), 'summary': 'Journal detail 500', 'category': 'bug', 'priority': 'critical',
                      'healthEventId': e.pk}, format='json', **key())
    assert t.status_code == 201 and t.data['healthEvent']['route'] == '/api/v1/journals/:id' and t.data['traceId'] == e.trace_id
    assert it.get('/api/v1/system-health').data['recent'][0]['ticketNo'] == t.data['documentNo'] or any(
        r['ticketNo'] == t.data['documentNo'] for r in it.get('/api/v1/system-health').data['recent'])


def _crash(mw, request, fn):
    try:
        return fn(request)
    except Exception as exc:
        mw.process_exception(request, exc)
        from django.http import HttpResponse
        return HttpResponse(status=500)


def test_it_asset_link_it_role_has_no_business_data_and_assistant_status(client_for):
    from assets.models import Asset
    eng, it = client_for('eng.sky'), client_for('it.support')
    p = sky()
    u = User.objects.get(username='eng.sky')
    mk = lambda tag, custodian, cat='computer_it': Asset.objects.create(org=p.org, entity=p.entity, project=p, tag=tag, name=f'{tag} Dell Latitude', category=cat,
                                                                          custodian=custodian, acquisition_date=business_date(), cost=60000, life_months=36,
                                                                          status='active', created_by=u, updated_by=u)
    mine, theirs, crane = mk('LT-01', u), mk('LT-02', None), mk('SV-09', u, 'survey_instrument')
    assert [a['label'] for a in eng.get(f'{API}/choices').data['assets']] == ['LT-01 · LT-01 Dell Latitude']
    for bad in (theirs, crane):
        assert eng.post(API, {'clientDraftId': str(uuid.uuid4()), 'summary': 'Laptop slow', 'assetId': str(bad.pk)}, format='json', **key()).status_code == 422
    t, _ = report(eng, summary='Laptop will not boot', category='hardware_network', assetId=str(mine.pk))
    assert t['asset']['tag'] == 'LT-01' and mine.it_tickets.count() == 1
    # IT support: no business data
    for path in ['/api/v1/journals', '/api/v1/employees', '/api/v1/vendors', '/api/v1/material-requests', '/api/v1/vendor-payments']:
        r = it.get(path)
        assert r.status_code in (403, 404) or r.data.get('items') in ([], None), (path, r.status_code)
    me = it.get('/api/v1/me').data
    assert 'helpdesk' in me['modules'] and 'accounts' not in me['modules'] and 'hr' not in me['modules']
    # Ask Span: ticket status in scope
    out = tools.run(u, 'helpdesk_status', {})
    assert out['tickets'][0]['documentNo'] == t['documentNo'] and out['tickets'][0]['link'] == f'/helpdesk/tickets/{t["id"]}'
    assert tools.run(User.objects.get(username='store.sky'), 'helpdesk_status', {})['tickets'] == []
