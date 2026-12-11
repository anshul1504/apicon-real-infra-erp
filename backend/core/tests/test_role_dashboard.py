"""Role dashboards (GET /dashboard/role): sections follow the role's modules + view grants, focus modules lead,
every figure equals the role's scoped register count, and HR never aggregates pay."""
import pytest

from iam.authz import Authz
from iam.models import User

pytestmark = pytest.mark.django_db


def _get(client_for, username, **params):
    r = client_for(username).get('/api/v1/dashboard/role', params)
    assert r.status_code == 200, r.content
    return r.data


def test_sections_follow_role_modules_and_focus(client_for):
    acc = _get(client_for, 'accountant')
    mods = [s['module'] for s in acc['sections']]
    assert mods[0] == 'accounts' and acc['sections'][0]['focus']
    assert not {'hr', 'quality', 'projects', 'labour'} & set(mods)  # not in an accountant's modules
    hr = [s['module'] for s in _get(client_for, 'hr.admin')['sections']]
    assert hr[0] == 'hr' and 'accounts' not in hr and 'sales' not in hr
    eng = _get(client_for, 'eng.sky')
    assert eng['sections'][0]['module'] == 'projects' and 'accounts' not in [s['module'] for s in eng['sections']]
    assert len(eng['headline']) >= 1 and all(k['label'] for k in eng['headline'])
    sup = {s['module'] for s in _get(client_for, 'superadmin')['sections']}
    assert {'procurement', 'projects', 'contracts', 'quality', 'sales', 'accounts', 'hr', 'labour', 'assets', 'plant', 'helpdesk'} <= sup
    assert _get(client_for, 'vendor.ganesh')['sections'] == []  # external party: portal only


def test_figures_are_scoped_to_what_the_role_can_open(client_for):
    from snags.models import Snag
    for username in ('eng.sky', 'superadmin'):
        u = User.objects.get(username=username)
        expected = Snag.objects.filter(Authz(u).scope_q('quality_snag', 'view')).exclude(
            status__in={'cancelled', 'rejected', 'superseded', 'withdrawn', 'void', 'reversed', 'closed', 'verified'}).count()
        q = next(s for s in _get(client_for, username)['sections'] if s['module'] == 'quality')
        assert next(k for k in q['kpis'] if k['label'] == 'Open snags')['value'] == expected
    # a project the user is not on gives nothing, never another project's totals
    other = _get(client_for, 'eng.sky', project='00000000-0000-0000-0000-000000000001')
    q = next(s for s in other['sections'] if s['module'] == 'quality')
    assert next(k for k in q['kpis'] if k['label'] == 'Open snags')['value'] == 0


def test_charts_are_well_formed_and_hr_has_no_pay(client_for):
    d = _get(client_for, 'superadmin')
    for s in d['sections']:
        for c in s['charts']:
            assert c['title'] and c['type'] in ('bar', 'line', 'donut') and c['link'].startswith('/')
            if 'series' in c:
                n = len(c.get('months') or c.get('days'))
                assert n and all(len(x['values']) == n for x in c['series'])
            else:
                assert all({'label', 'value'} <= set(r) for r in c['data'])
    hr = next(s for s in d['sections'] if s['module'] == 'hr')
    assert not any(k['money'] for k in hr['kpis'])
    assert {'total', 'overdue', 'ageing', 'byRegister'} <= set(d['approvals'])
    assert client_for('eng.sky').get('/api/v1/dashboard/role?project=bad').status_code in (400, 422)
