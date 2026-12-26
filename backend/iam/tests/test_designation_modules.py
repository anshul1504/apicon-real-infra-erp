"""Client rule: each designation sees only the modules of its job, in the menu and in the API (no data leak)."""
import pytest

from hr.models import Employee
from iam import job_profiles as jp
from iam.authz import Authz
from iam.models import User

pytestmark = pytest.mark.django_db


def test_engineer_sees_only_site_modules(seeded, client_for):
    from hr.tests.test_hr import employee
    employee(client_for, first='Vicky', login='eng.sky', designation='Engineer')
    u = User.objects.get(username='eng.sky')
    mods = client_for('eng.sky').get('/api/v1/me').data['modules']
    assert 'sales' not in mods and 'assets' not in mods and 'plant' not in mods and 'accounts' not in mods
    assert 'projects' in mods and 'quality' in mods and 'chat' in mods
    groups = {jp.module_of(k[1]) for k in Authz(u).grants}
    assert not groups & {'Sales & billing', 'Assets', 'Plant & machinery', 'Accounts', 'Vendors'}


def test_admin_and_management_not_limited(seeded, client_for):
    assert jp.allowed_modules(User.objects.get(username='superadmin'), ['SUPER_ADMIN']) is None
    assert jp.allowed_modules(User.objects.get(username='mgmt'), ['MANAGEMENT_VIEWER']) is None
