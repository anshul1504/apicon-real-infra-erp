"""PL-08 WBS acceptance: acyclic same-project hierarchy, publish versions, posted structure only via approved revision."""
import uuid

import pytest

from core.models import Project
from core.services import DomainError
from projects.models import WbsNode, WbsNodeEvent, WbsStructureVersion

pytestmark = pytest.mark.django_db


def key():
    return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def tree(c, p):
    return c.get(f'/api/v1/project-wbs/{p.pk}').data


def node(c, p, **d):
    return c.post(f'/api/v1/project-wbs/{p.pk}/nodes', d, format='json', **key())


def act(c, ch, action, note=''):
    d = c.get(f"/api/v1/wbs-changes/{ch['id']}").data
    return c.post(f"/api/v1/wbs-changes/{ch['id']}/transitions", {'expectedVersion': d['version'], 'action': action, 'note': note}, format='json')


def test_draft_tree_rejects_cycles_cross_project_and_duplicates(seeded, client_for):
    c, sky, met = client_for('planner.sky'), Project.objects.get(code='SKY'), Project.objects.get(code='MET')
    root = WbsNode.objects.get(project=sky, code='1')
    a = node(c, sky, parentId=str(root.pk), code='1.9', name='Pier P7', costCode='CC-PIER', deliverable='Pier P7 cap', quantity='120', uomId=None)
    assert a.status_code == 422  # quantity without UOM
    a = node(c, sky, parentId=str(root.pk), code='1.9', name='Pier P7', costCode='CC-PIER')
    assert a.status_code == 201, a.data
    b = node(c, sky, parentId=a.data['id'], code='1.9.1', name='Pile cap')
    assert b.status_code == 201
    assert node(c, sky, code='1.9', name='dup').data['code'] == 'DUPLICATE_WBS_CODE'
    other = WbsNode.objects.get(project=met, code='1')
    assert node(c, sky, parentId=str(other.pk), code='X1', name='x').data['code'] == 'WBS_CROSS_PROJECT'
    n = WbsNode.objects.get(pk=a.data['id'])
    r = c.patch(f"/api/v1/wbs-nodes/{n.pk}", {'expectedVersion': n.version, 'parentId': b.data['id']}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'WBS_CYCLE'
    assert c.delete(f"/api/v1/wbs-nodes/{n.pk}").data['code'] == 'WBS_HAS_CHILDREN'
    assert c.delete(f"/api/v1/wbs-nodes/{b.data['id']}").status_code == 204
    assert client_for('eng.met').get(f'/api/v1/project-wbs/{sky.pk}').status_code in (200, 404)
    assert node(client_for('eng.sky'), sky, code='Z', name='z').status_code == 403
    assert node(client_for('planner.sky'), met, code='Z', name='z').status_code in (403, 404)


def test_publish_locks_structure_and_revision_reparents_with_history(seeded, client_for):
    c, pm, sky = client_for('planner.sky'), client_for('pm.sky'), Project.objects.get(code='SKY')
    t = tree(c, sky)
    assert t['drafts'] > 0 and t['permissions']['publish']
    r = c.post(f'/api/v1/project-wbs/{sky.pk}/publish', {'note': 'Baseline structure'}, format='json')
    assert r.status_code == 200 and r.data['version'] == 1
    assert c.post(f'/api/v1/project-wbs/{sky.pk}/publish', {}, format='json').data['code'] == 'NOTHING_TO_PUBLISH'
    n13, n12 = WbsNode.objects.get(project=sky, code='1.3'), WbsNode.objects.get(project=sky, code='1.2')
    r = c.patch(f'/api/v1/wbs-nodes/{n13.pk}', {'expectedVersion': n13.version, 'code': '1.3A'}, format='json')
    assert r.status_code == 409 and r.data['code'] == 'WBS_REVISION_REQUIRED'
    r = c.patch(f'/api/v1/wbs-nodes/{n13.pk}', {'expectedVersion': n13.version, 'costCode': 'CC-SUPER', 'deliverable': 'Girders erected'}, format='json')
    assert r.status_code == 200
    assert c.delete(f'/api/v1/wbs-nodes/{n13.pk}').data['code'] == 'WBS_REVISION_REQUIRED'
    n13.refresh_from_db()
    n13.code = 'HACK'
    with pytest.raises(DomainError):
        n13.save()
    n13.refresh_from_db()
    old_path = next(x['path'] for x in tree(c, sky)['items'] if x['id'] == str(n13.pk))
    ch = c.post(f'/api/v1/project-wbs/{sky.pk}/changes', {'reason': 'Superstructure packaged under piers contract',
               'lines': [{'nodeId': str(n13.pk), 'kind': 'reparent', 'parentId': str(n12.pk)}, {'nodeId': str(n13.pk), 'kind': 'recode', 'code': '1.2.1'}]}, format='json', **key())
    assert ch.status_code == 201, ch.data
    cyc = c.post(f'/api/v1/project-wbs/{sky.pk}/changes', {'reason': 'bad', 'lines': [{'nodeId': str(n12.pk), 'kind': 'reparent', 'parentId': str(n13.pk)}]}, format='json', **key())
    assert cyc.status_code == 201  # n13 is not yet under n12, so no cycle today
    assert act(c, ch.data, 'submit').data['status'] == 'in_review'
    assert act(c, ch.data, 'approve').status_code in (403, 409, 422)
    assert act(c, cyc.data, 'submit').data['status'] == 'in_review'
    done = act(pm, ch.data, 'approve', 'OK')
    assert done.status_code == 200 and done.data['status'] == 'approved', done.data
    n13.refresh_from_db()
    assert n13.parent_id == n12.pk and n13.code == '1.2.1'
    ev = WbsNodeEvent.objects.filter(node=n13, change__isnull=False).order_by('at')
    assert ev.first().before['path'] == old_path
    assert WbsStructureVersion.objects.filter(project=sky).count() == 2
    # The second revision was raised against an older tree: approving now would create a cycle / stale write.
    stale = act(pm, cyc.data, 'approve', 'OK')
    assert stale.status_code == 409 and stale.data['code'] in ('STALE_REVISION', 'WBS_CYCLE')
    assert pm.get(f"/api/v1/wbs-changes/{cyc.data['id']}").data['status'] == 'in_review'
    # Deactivating a parent alone would orphan active children.
    bad = c.post(f'/api/v1/project-wbs/{sky.pk}/changes', {'reason': 'drop', 'lines': [{'nodeId': str(n12.pk), 'kind': 'deactivate'}]}, format='json', **key())
    assert bad.status_code == 409 and bad.data['code'] == 'WBS_INACTIVE_PARENT'
