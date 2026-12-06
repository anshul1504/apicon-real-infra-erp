import uuid
from datetime import timedelta
import pytest
from django.utils import timezone
from core.models import LegalEntity, Organisation, Project, Site, AuditEvent, OutboxEvent
from core.services import next_document_no
from masters.models import Uom, Item, Warehouse, Bin
from iam.models import RoleAssignment
from workflow.models import ApprovalTemplate, WorkflowInstance, WorkflowTask
from procurement.models import MaterialRequest
from workflow.engine import submit, decide

pytestmark=pytest.mark.django_db
BASE='/api/v1/settings/foundation'

def create(c,kind,body,key=None):return c.post(f'{BASE}/{kind}',body,format='json',HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))

def test_master_crud_idempotency_validation_and_audit(client_for):
    c=client_for('superadmin')
    body={'code':'BOX','name':'Box','decimals':0,'is_active':True}
    a=create(c,'uoms',body,'box');assert a.status_code==201,a.data
    assert create(c,'uoms',body,'box').data['id']==a.data['id']
    assert create(c,'uoms',{**body,'name':'Changed'},'box').status_code==409
    assert create(c,'uoms',{**body,'code':'BAD','decimals':7}).status_code==422
    item=create(c,'items',{'code':'TEST','name':'Test item','base_uom':a.data['id']})
    assert item.status_code==201,item.data
    url=f"{BASE}/items/{item.data['id']}"
    assert c.patch(url,{'expectedVersion':1,'name':'Updated'},format='json').status_code==200
    assert c.patch(url,{'expectedVersion':1,'name':'Stale'},format='json').status_code==409
    assert c.delete(url,{'expectedVersion':2,'reason':'Duplicate'},format='json').status_code==200
    assert not Item.objects.get(pk=item.data['id']).is_active
    assert c.get(url+'/history').data['items']
    assert AuditEvent.objects.filter(action='settings.items.create').exists()
    assert OutboxEvent.objects.filter(topic='settings.changed').exists()
    assert client_for('eng.sky').get(BASE+'/items').status_code==403
    assert client_for('admin').post(BASE+'/uoms',body,format='json').status_code==403


def test_warehouses_bins_and_cross_scope_validation(client_for):
    c=client_for('superadmin');p=Project.objects.get(code='SKY');foreign=Project.objects.exclude(entity=p.entity).first()
    invalid=create(c,'warehouses',{'code':'BAD','name':'Wrong','entity':str(p.entity_id),'project':str(foreign.pk)})
    assert invalid.status_code==422
    wh=create(c,'warehouses',{'code':'WH-X','name':'Central store','entity':str(p.entity_id),'project':str(p.pk)})
    assert wh.status_code==201,wh.data
    b=create(c,'bins',{'code':'B1','warehouse':wh.data['id']});assert b.status_code==201,b.data
    url=f"{BASE}/warehouses/{wh.data['id']}"
    assert c.delete(url,{'expectedVersion':1,'reason':'Closed'},format='json').status_code==409
    assert c.delete(f"{BASE}/bins/{b.data['id']}",{'expectedVersion':1,'reason':'Closed'},format='json').status_code==200
    assert c.delete(url,{'expectedVersion':1,'reason':'Closed'},format='json').status_code==200
    org=Organisation.objects.create(code='OTHER',name='Other');e=LegalEntity.objects.create(org=org,code='E',name='Other')
    w=Warehouse.objects.create(org=org,entity=e,code='F',name='Foreign')
    assert c.get(f'{BASE}/warehouses/{w.pk}').status_code==404
    assert create(c,'bins',{'code':'BAD','warehouse':str(w.pk)}).status_code==422


def test_hierarchy_conversions_and_numbering(client_for):
    c=client_for('superadmin');p=Project.objects.get(code='SKY');u=Uom.objects.first()
    parent=create(c,'wbs',{'project':str(p.pk),'code':'X','name':'Foundation'})
    assert parent.status_code==201,parent.data
    child=create(c,'wbs',{'project':str(p.pk),'parent':parent.data['id'],'code':'X.1','name':'Footing','quantity':'10','uom':str(u.pk)})
    assert child.status_code==201,child.data
    assert c.patch(f"{BASE}/wbs/{parent.data['id']}",{'expectedVersion':1,'parent':child.data['id']},format='json').status_code==422
    assert create(c,'conversions',{'from_uom':str(u.pk),'to_uom':str(u.pk),'factor':'0'}).status_code==422
    unit=create(c,'uoms',{'code':'CUNIT','name':'Conversion unit','decimals':3})
    conversion=create(c,'conversions',{'from_uom':str(u.pk),'to_uom':unit.data['id'],'factor':'2'})
    assert conversion.status_code==201,conversion.data
    assert c.get(BASE+'/conversions').status_code==200
    root=create(c,'accounts',{'entity':str(p.entity_id),'code':'1000','name':'Assets','account_type':'asset'})
    assert root.status_code==201,root.data
    assert create(c,'accounts',{'entity':str(p.entity_id),'code':'2000','name':'Liability','account_type':'liability','parent':root.data['id']}).status_code==422
    rule=create(c,'numbering',{'entity':str(p.entity_id),'doc_type':'ZZ','prefix':'AP','padding':6})
    assert rule.status_code==201,rule.data
    n1=next_document_no(p.entity,'ZZ');n2=next_document_no(p.entity,'ZZ')
    assert n1.endswith('/000001') and n2.endswith('/000002')
    preview=c.get(f"{BASE}/numbering/{rule.data['id']}").data
    assert preview['lastIssued']==2 and preview['preview'].endswith('/000003')


def test_workflow_revision_retains_routes_and_sla(client_for):
    c=client_for('superadmin');p=Project.objects.get(code='SKY')
    body={'name':'Two step approval','doc_type':'MR','is_active':True,'stages':[
        {'sequence':1,'name':'Review','roles':['PROJECT_MANAGER'],'action':'review','sla_hours':2,'separation_of_duties':True},
        {'sequence':2,'name':'Approve','roles':['SUPER_ADMIN'],'action':'approve','sla_hours':7,'separation_of_duties':True}]}
    a=create(c,'approvals',body);assert a.status_code==201,a.data
    from iam.models import User
    doc=MaterialRequest.objects.create(org=p.org,entity=p.entity,project=p,created_by=User.objects.get(username='eng.sky'),updated_by=User.objects.get(username='eng.sky'),effective_date=timezone.localdate(),need_by=timezone.localdate())
    inst=submit(doc,doc.created_by)
    assert inst.template_id==uuid.UUID(a.data['id'])
    task=inst.tasks.get(sequence=2);assert task.sla_hours==7
    before=timezone.now();assert decide(doc,User.objects.get(username='pm.sky'),'approve')=='pending'
    task.refresh_from_db();assert abs((task.due_at-before).total_seconds()-7*3600)<5
    changed=c.patch(f"{BASE}/approvals/{a.data['id']}",{**body,'expectedVersion':a.data['version'],'name':'Revised'},format='json')
    assert changed.status_code==200,changed.data
    assert changed.data['id']!=a.data['id'] and changed.data['templateVersion']==a.data['templateVersion']+1
    inst.refresh_from_db();assert str(inst.template_id)==a.data['id']
    assert c.patch(f"{BASE}/approvals/{a.data['id']}",{'expectedVersion':a.data['version'],'name':'Stale'},format='json').status_code==409
    assert not ApprovalTemplate.objects.get(pk=a.data['id']).is_active
    assert create(c,'approvals',{**body,'stages':[]}).status_code==422


def test_qr_admin_revocation_site_actions_and_resume(client_for):
    from qr.models import QrAlias,QrResume
    from rest_framework.test import APIClient
    import hashlib
    c=client_for('superadmin');site=Site.objects.filter(project__code='SKY').first()
    qr=create(c,'qr',{'label':'Shared entry','profile':'default','active':True})
    assert qr.status_code==201,qr.data
    code=qr.data['code'];anon=APIClient()
    landing=anon.get('/api/v1/qr/'+code).data
    assert landing['valid'] and landing['resumeToken']
    assert 'actions' not in landing
    eng=client_for('eng.sky');token=landing['resumeToken']
    assert eng.post('/api/v1/qr/resume',{'token':token},format='json').data['route']=='/q/'+code
    a=eng.get(f'/api/v1/qr/{code}/actions?site={site.pk}');assert a.status_code==200,a.data
    assert any(x['key']=='mr_new' for x in a.data['actions'])
    other=Site.objects.filter(project__code='MET').first()
    assert eng.get(f'/api/v1/qr/{code}/actions?site={other.pk}').status_code==404
    pointer=QrResume.objects.get(token_hash=hashlib.sha256(token.encode()).hexdigest());pointer.expires_at=timezone.now()-timedelta(seconds=1);pointer.save()
    assert eng.post('/api/v1/qr/resume',{'token':token},format='json').status_code==404
    url=f"{BASE}/qr/{qr.data['id']}"
    assert c.delete(url,{'expectedVersion':1,'reason':'Code exposed'},format='json').status_code==200
    assert not anon.get('/api/v1/qr/'+code).data['valid']
    assert c.patch(url,{'expectedVersion':2,'active':True},format='json').status_code==409


def test_overdue_approval_reminder_never_decides_and_is_duplicate_safe(client_for):
    from workflow.tasks import remind_overdue
    from iam.models import User
    client_for('superadmin');p=Project.objects.get(code='SKY');user=User.objects.get(username='eng.sky')
    doc=MaterialRequest.objects.create(org=p.org,entity=p.entity,project=p,created_by=user,updated_by=user,effective_date=timezone.localdate(),need_by=timezone.localdate())
    inst=submit(doc,user);task=inst.tasks.first();task.due_at=timezone.now()-timedelta(hours=1);task.save()
    assert remind_overdue()==1 and remind_overdue()==0
    task.refresh_from_db();inst.refresh_from_db()
    assert task.status=='pending' and inst.status=='in_review'
    assert OutboxEvent.objects.filter(topic='workflow.overdue').count()==1
