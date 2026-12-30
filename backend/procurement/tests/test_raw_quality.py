"""PR-07 acceptance: approving 70/100 makes exactly 70 available to issue."""
import pytest
from decimal import Decimal
from procurement.models import QualityInspection,StockLot
from procurement.receipts import balance
from procurement.tests.test_receipts import released,receipt,rt
pytestmark=pytest.mark.django_db


def pending(client_for,key='qc',qty='30'):
    p=released(client_for,key);r=receipt(client_for,p,'DC-'+key,qty).data
    rt(client_for('store.sky'),r,'submit');rt(client_for('checker.sky'),r,'approve','Counted and excess verified')
    return QualityInspection.objects.get()


def save(c,obj,**values):
    d=c.get(f'/api/v1/raw-material-qc/{obj.pk}').data
    data={'expectedVersion':d['version'],'sampledQty':d['sampledQty'],'acceptedQty':'21','rejectedQty':'6','heldQty':'3',
        'results':'Visual and dimensional tests pass. Sample labelled for lab.','mtcStatus':'not_received'}
    data.update(values)
    return c.patch(f'/api/v1/raw-material-qc/{obj.pk}',data,format='json')


def qt(c,obj,action,note=''):
    d=c.get(f'/api/v1/raw-material-qc/{obj.pk}').data
    return c.post(f'/api/v1/raw-material-qc/{obj.pk}/transitions',{'expectedVersion':d['version'],'action':action,'note':note},format='json')


def certificate(client_for,obj):
    import io,uuid
    from PIL import Image
    from django.core.files.uploadedfile import SimpleUploadedFile
    c=client_for('qa.sky');b=io.BytesIO();Image.new('RGB',(10,10)).save(b,format='PNG')
    f=c.post('/api/v1/files/uploads',{'entityId':str(obj.entity_id),'ownerType':'procurement.qualityinspection','ownerId':str(obj.pk),'operationId':str(uuid.uuid4()),'file':SimpleUploadedFile('tc.png',b.getvalue(),content_type='image/png')},format='multipart').data
    assert c.post(f"/api/v1/files/{f['id']}/complete",{'expectedVersion':f['version'],'checksum':f['checksum']},format='json').status_code==200


def test_accept_70_of_100_exactly_and_held_review(seeded,client_for):
    obj=pending(client_for,'qc100','100');ins=client_for('qa.sky');lead=client_for('qa.lead')
    assert save(ins,obj,acceptedQty='70',rejectedQty='20',heldQty='10').status_code==200
    certificate(client_for,obj)
    assert qt(ins,obj,'submit').status_code==200
    assert balance(obj.lot,'accepted')==0
    posted=qt(lead,obj,'approve');assert posted.status_code==200,posted.data
    assert balance(obj.lot,'accepted')==70 and balance(obj.lot,'hold')==10 and balance(obj.lot,'quarantine')==0
    assert qt(lead,obj,'approve').status_code==409
    r=ins.post(f'/api/v1/raw-material-qc/{obj.pk}/review-hold',{'expectedVersion':posted.data['version']},format='json')
    assert r.status_code==201,r.data
    assert balance(obj.lot,'accepted')==70  # opening a review releases nothing
    review=QualityInspection.objects.get(pk=r.data['id'])
    assert save(ins,review,acceptedQty='5',rejectedQty='0',heldQty='5').status_code==200
    certificate(client_for,review);qt(ins,review,'submit');assert qt(lead,review,'approve').status_code==200
    assert balance(obj.lot,'accepted')==75 and balance(obj.lot,'hold')==5


def test_qc_split_evidence_scope_stale_and_self_approval(seeded,client_for):
    from iam.models import RoleAssignment,User
    from core.models import Project
    obj=pending(client_for,'qcbad');ins=client_for('qa.sky')
    assert client_for('eng.met').get(f'/api/v1/raw-material-qc/{obj.pk}').status_code==404
    assert save(ins,obj,expectedVersion=999).data['code']=='STALE_VERSION'
    save(ins,obj,heldQty='4');assert qt(ins,obj,'submit').data['code']=='INVALID_SPLIT'
    save(ins,obj,mtcStatus='received');assert qt(ins,obj,'submit').data['code']=='MTC_FILE'  # certificate needed only when MTC came
    certificate(client_for,obj);qt(ins,obj,'submit')
    a=RoleAssignment.objects.get(user__username='qa.lead',role_id='QA_LEAD');a.pk=None;a.user=User.objects.get(username='qa.sky');a.save();a.projects.set([Project.objects.get(code='SKY')])
    assert qt(ins,obj,'approve').data['code']=='SELF_APPROVAL'
    assert qt(client_for('qa.lead'),obj,'return').status_code==422
    assert qt(client_for('qa.lead'),obj,'return','Need tensile results').status_code==200
    assert balance(obj.lot,'accepted')==0
