"""⭐ ITM-01 Item master: role-wise CRUD, guards (duplicate name/code, HSN, unit lock after use, delete only unused), export, audit history."""
import uuid

import pytest
from rest_framework.test import APIClient

from core.models import Project
from iam.models import RoleAssignment, User
from masters.models import Item, ItemCategory, Uom

pytestmark = pytest.mark.django_db
A = '/api/v1/item-master'


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def person(username, role):
    p = Project.objects.get(code='SKY')
    u = User.objects.create_user(username=username, email=f'{username}@apicon.example', org=p.org)
    a = RoleAssignment.objects.create(org=p.org, user=u, role_id=role, entity=p.entity)
    a.projects.add(p)
    c = APIClient(); c.force_authenticate(u)
    return c


def test_item_master_roles_and_guards(client_for):
    p = Project.objects.get(code='SKY')
    org = p.org
    kg = Uom.objects.get_or_create(org=org, code='KG', defaults={'name': 'Kilogram'})[0]
    nos = Uom.objects.get_or_create(org=org, code='NOS', defaults={'name': 'Numbers'})[0]
    mech = ItemCategory.objects.get_or_create(org=org, code='MECH', defaults={'name': 'Mechanical'})[0]
    store, checker, eng, admin = person('it.store', 'STORE_KEEPER'), person('it.check', 'STORE_CHECKER'), person('it.eng', 'SITE_ENGINEER'), person('it.admin', 'ORG_ADMIN')

    # a site engineer sees items but cannot add, change or delete
    r = eng.get(A); assert r.status_code == 200 and r.data['permissions'] == {'create': False, 'edit': False, 'deactivate': False, 'delete': False}
    assert eng.post(A, {'name': 'X', 'baseUomId': str(kg.pk)}, format='json', **key()).status_code == 403

    # store keeper adds: code auto from category, HSN checked, duplicate name refused
    bad = store.post(A, {'name': 'SHS pipe 40x40x3', 'baseUomId': str(kg.pk), 'hsn': '12'}, format='json', **key())
    assert bad.status_code == 422 and 'hsn' in str(bad.data)
    it = store.post(A, {'name': 'SHS pipe 40x40x3', 'baseUomId': str(kg.pk), 'categoryId': str(mech.pk), 'hsn': '7306 61'}, format='json', **key())
    assert it.status_code == 201, it.data
    it = it.data
    assert it['code'].startswith('MEC-') and it['hsn'] == '730661' and it['uom'] == 'KG'
    assert store.post(A, {'name': 'shs  PIPE 40x40x3', 'baseUomId': str(kg.pk)}, format='json', **key()).status_code == 422
    assert store.post(A, {'name': 'Other', 'code': it['code'], 'baseUomId': str(kg.pk)}, format='json', **key()).status_code == 422

    # edit with version; old → new kept in history; store keeper cannot deactivate or delete
    e = store.patch(f"{A}/{it['id']}", {'name': 'SHS pipe 40x40x3.2', 'baseUomId': str(nos.pk), 'expectedVersion': it['version']}, format='json')
    assert e.status_code == 200 and e.data['uom'] == 'NOS' and e.data['version'] == it['version'] + 1
    assert store.patch(f"{A}/{it['id']}", {'name': 'Stale', 'expectedVersion': it['version']}, format='json').status_code == 409
    assert store.post(f"{A}/{it['id']}/deactivate", {'reason': 'x', 'expectedVersion': e.data['version']}, format='json').status_code == 403
    assert store.delete(f"{A}/{it['id']}").status_code == 403
    d = store.get(f"{A}/{it['id']}").data
    assert d['history'][0]['action'] == 'edit' and d['history'][0]['data']['name'] == ['SHS pipe 40x40x3', 'SHS pipe 40x40x3.2'] and not d['used']

    # unit is locked once the item is used (a conversion row refers to it)
    from masters.models import UomConversion
    UomConversion.objects.create(item_id=it['id'], from_uom=nos, to_uom=kg, factor=12)
    lock = store.patch(f"{A}/{it['id']}", {'baseUomId': str(kg.pk), 'expectedVersion': e.data['version']}, format='json')
    assert lock.status_code == 422 and 'baseUomId' in str(lock.data)

    # checker deactivates (reason needed) and reactivates; inactive hidden from the default list
    v = e.data['version']
    assert checker.post(f"{A}/{it['id']}/deactivate", {'expectedVersion': v}, format='json').status_code == 422
    off = checker.post(f"{A}/{it['id']}/deactivate", {'reason': 'Duplicate of MEC-0002', 'expectedVersion': v}, format='json')
    assert off.status_code == 200 and off.data['active'] is False
    assert it['id'] not in [x['id'] for x in store.get(A).data['items']]
    assert it['id'] in [x['id'] for x in store.get(f'{A}?status=inactive').data['items']]
    on = checker.post(f"{A}/{it['id']}/reactivate", {'expectedVersion': off.data['version']}, format='json')
    assert on.status_code == 200 and on.data['active'] is True

    # admin: delete refused while used, allowed once unused; export csv
    assert admin.delete(f"{A}/{it['id']}").status_code == 409
    UomConversion.objects.filter(item_id=it['id']).delete()
    assert admin.delete(f"{A}/{it['id']}").status_code == 204 and not Item.objects.filter(pk=it['id']).exists()
    csv = admin.get(f'{A}?export=csv&status=all')
    assert csv.status_code == 200 and csv['Content-Type'].startswith('text/csv')
