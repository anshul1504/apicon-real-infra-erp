"""⭐ Vendor price list: role-wise CRUD, supersede on a later rate, overlap refused, cheapest flag, compare, export, import, audit."""
import io
import uuid
from datetime import date, timedelta

import pytest
from rest_framework.test import APIClient

from core.models import Project
from iam.models import RoleAssignment, User
from masters.models import Item, Uom
from procurement.models import VendorPrice
from procurement.vendor_price_api import parse_rate
from vendors.models import Vendor

pytestmark = pytest.mark.django_db
A = '/api/v1/vendor-prices'


def key(): return {'HTTP_IDEMPOTENCY_KEY': str(uuid.uuid4())}


def person(username, role):
    p = Project.objects.get(code='SKY')
    u = User.objects.create_user(username=username, email=f'{username}@apicon.example', org=p.org)
    a = RoleAssignment.objects.create(org=p.org, user=u, role_id=role, entity=p.entity)
    a.projects.add(p)
    c = APIClient(); c.force_authenticate(u)
    return c


def test_parse_rate():
    assert str(parse_rate('1029/-')) == '1029' and str(parse_rate('2,950/- ADOR')) == '2950' and parse_rate('—') is None and parse_rate(0) is None


def test_vendor_price_roles_supersede_compare(client_for):
    p = Project.objects.get(code='SKY'); org = p.org
    nos = Uom.objects.get_or_create(org=org, code='NOS', defaults={'name': 'Numbers'})[0]
    item = Item.objects.create(org=org, code='MEC-9001', name='Oxygen regulator', base_uom=nos)
    v1 = Vendor.objects.filter(org=org).first() or pytest.skip('no vendor in demo data')
    v2 = Vendor.objects.filter(org=org).exclude(pk=v1.pk).first()
    buyer, appr, store = person('vp.buy', 'PROCUREMENT_BUYER'), person('vp.appr', 'PROCUREMENT_APPROVER'), person('vp.store', 'STORE_KEEPER')

    # store keeper reads but cannot add
    r = store.get(A); assert r.status_code == 200 and r.data['permissions'] == {'create': False, 'edit': False, 'deactivate': False, 'delete': False}
    assert store.post(A, {'vendorId': str(v1.pk), 'itemId': str(item.pk), 'rate': '100'}, format='json', **key()).status_code == 403

    # buyer adds; zero rate refused; unit defaults to item unit
    assert buyer.post(A, {'vendorId': str(v1.pk), 'itemId': str(item.pk), 'rate': '0'}, format='json', **key()).status_code in (400, 422)
    t = date.today()
    a = buyer.post(A, {'vendorId': str(v1.pk), 'itemId': str(item.pk), 'rate': '1300', 'gstPct': '18', 'validFrom': str(t - timedelta(days=10))}, format='json', **key())
    assert a.status_code == 201, a.data
    assert a.data['uom'] == 'NOS' and a.data['state'] == 'current' and a.data['rateWithGst'] == '1534.00'
    b = buyer.post(A, {'vendorId': str(v2.pk), 'itemId': str(item.pk), 'rate': '1029', 'validFrom': str(t - timedelta(days=5))}, format='json', **key())
    assert b.status_code == 201

    # cheapest flagged in list and compare
    lst = buyer.get(A, {'item': str(item.pk)}).data['items']
    assert {x['vendor']: x['best'] for x in lst} == {v1.legal_name: False, v2.legal_name: True}
    cmp = buyer.get(f'{A}/compare', {'item': str(item.pk)}).data
    assert cmp['prices'][0]['rate'] == '1029.00' and cmp['prices'][1]['aboveBestPct'] == '26.3'

    # a later rate from v1 closes the running one; an earlier one overlapping is refused
    c = buyer.post(A, {'vendorId': str(v1.pk), 'itemId': str(item.pk), 'rate': '1200', 'validFrom': str(t)}, format='json', **key())
    assert c.status_code == 201
    old = VendorPrice.objects.get(pk=a.data['id']); assert old.valid_to == t - timedelta(days=1)
    clash = buyer.post(A, {'vendorId': str(v1.pk), 'itemId': str(item.pk), 'rate': '1100', 'validFrom': str(t - timedelta(days=20))}, format='json', **key())
    assert clash.status_code == 409
    assert buyer.get(A, {'status': 'expired', 'item': str(item.pk)}).data['items'][0]['id'] == a.data['id']

    # edit with version; history records old → new
    e = buyer.patch(f"{A}/{c.data['id']}", {'rate': '1150', 'expectedVersion': c.data['version']}, format='json')
    assert e.status_code == 200 and e.data['history'][0]['data']['rate'] == ['1200.00', '1150.00']
    assert buyer.patch(f"{A}/{c.data['id']}", {'rate': '1, 0', 'expectedVersion': 1}, format='json').status_code in (400, 409, 422)

    # only the approver deactivates (reason needed) and deletes
    assert buyer.post(f"{A}/{b.data['id']}/deactivate", {'reason': 'x', 'expectedVersion': 1}, format='json').status_code == 403
    assert appr.post(f"{A}/{b.data['id']}/deactivate", {'expectedVersion': 1}, format='json').status_code in (400, 422)
    assert appr.post(f"{A}/{b.data['id']}/deactivate", {'reason': 'Offer withdrawn', 'expectedVersion': 1}, format='json').data['state'] == 'inactive'
    assert buyer.delete(f"{A}/{b.data['id']}").status_code == 403
    assert appr.delete(f"{A}/{b.data['id']}").status_code == 204

    # export
    r = buyer.get(A, {'export': 'csv', 'status': 'all'}); assert r.status_code == 200 and b'Oxygen regulator' in r.content


def test_vendor_price_import(client_for):
    from autofill.imports import KINDS
    from iam.authz import Authz
    p = Project.objects.get(code='SKY'); org = p.org
    nos = Uom.objects.get_or_create(org=org, code='NOS', defaults={'name': 'Numbers'})[0]
    item = Item.objects.create(org=org, code='MEC-9002', name='LPG regulator', base_uom=nos)
    v = Vendor.objects.filter(org=org).first() or pytest.skip('no vendor')
    u = User.objects.create_user(username='vp.imp', email='vp.imp@apicon.example', org=org)
    RoleAssignment.objects.create(org=org, user=u, role_id='PROCUREMENT_BUYER', entity=p.entity)
    k, az = KINDS['vendor_prices'], Authz(u)
    assert k.allowed(u, az, None)
    pk, label = k.create(u, az, None, {'vendor': v.legal_name, 'item': 'lpg regulator', 'rate': '299/-', 'gst': '18'})
    assert VendorPrice.objects.get(pk=pk).rate == 299 and 'MEC-9002' in label
    from autofill.imports import Exists
    with pytest.raises(Exists): k.create(u, az, None, {'vendor': v.legal_name, 'item': 'MEC-9002', 'rate': '299'})
