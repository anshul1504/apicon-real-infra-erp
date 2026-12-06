"""Dashboard totals and shortcuts must respect the same scope as operational APIs."""
import pytest
from django.utils import timezone
from core.models import Project
from iam.models import User
from procurement.models import MaterialRequest
from procurement.tests.test_stock import opening
from procurement.tests.test_transfers import create

pytestmark=pytest.mark.django_db


def context(code):
    p=Project.objects.get(code=code)
    return {'entity':str(p.entity_id),'project':str(p.pk)}


def test_workspace_counts_all_records_and_isolates_project_and_external_user(seeded,client_for):
    p=Project.objects.get(code='SKY');u=User.objects.get(username='eng.sky')
    MaterialRequest.objects.bulk_create([MaterialRequest(org=p.org,entity=p.entity,project=p,created_by=u,updated_by=u,status='in_review',need_by=timezone.localdate(),purpose='Dashboard full count') for _ in range(125)])
    c=client_for('eng.sky');r=c.get('/api/v1/workspace/overview',context('SKY'))
    assert r.status_code==200,r.data
    mr=next(x for x in r.data['registers'] if x['resource']=='material_request')
    assert mr['total']==125 and mr['statuses']['in_review']==125
    assert any(x['resource']=='material_request' for x in r.data['quickActions'])
    other=c.get('/api/v1/workspace/overview',context('MET')).data
    assert all(x['total']==0 for x in other['registers']) and not other['recent'] and not other['quickActions']
    external=client_for('vendor.western').get('/api/v1/workspace/overview',context('SKY')).data
    assert not external['registers'] and not external['recent'] and not external['quickActions']
    assert c.get('/api/v1/workspace/overview?project=not-a-uuid').status_code==422


def test_workspace_destination_sees_shared_transfer_without_origin_stock_and_checker_has_no_maker_shortcut(seeded,client_for):
    lot=opening(client_for);r=create(client_for,lot);assert r.status_code==201,r.data
    d=client_for('store.met').get('/api/v1/workspace/overview',context('MET')).data
    transfer=next(x for x in d['registers'] if x['resource']=='material_transfer')
    stock=next(x for x in d['registers'] if x['resource']=='stock_lot')
    assert transfer['total']==1 and stock['total']==0 and not d['stockConditions']
    assert any(x['id']==r.data['id'] for x in d['recent'])
    source=client_for('store.sky').get('/api/v1/workspace/overview',context('SKY')).data
    assert source['stockConditions']==[{'condition':'accepted','uom':lot.uom.code,'qty':'100'}]
    checker=client_for('checker.sky').get('/api/v1/workspace/overview',context('SKY')).data
    assert {a['resource'] for a in checker['quickActions']}=={'stock_statement'}  # read snapshot generation, no inventory maker authority
    cross=client_for('store.sky').get('/api/v1/workspace/overview',context('MET')).data
    assert {x['resource'] for x in cross['recent']}=={'material_transfer'}
    assert not cross['stockConditions'] and not cross['quickActions']
