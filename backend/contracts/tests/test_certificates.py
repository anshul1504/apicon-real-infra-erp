"""WK-04 acceptance: blocking snag needs an independent approved waiver; signed scope/evidence stay frozen."""
import pytest
from core.services import business_date
from .test_work_orders import release,key,go
from .test_execution import verified,measurement_body

pytestmark=pytest.mark.django_db
BASE='/api/v1/completion-certificates'


def body(wo,kind='final'):
    return {'woId':wo['id'],'kind':kind,'certifiedOn':str(business_date()),'checklist':[{'item':'Joint measurement checked','passed':True,'evidenceRef':'IE/INSPECT/001'}]}


def test_blocking_snag_requires_workflow_approved_waiver_and_final_freezes_scope(seeded,client_for):
    maker,wo=release(client_for);eng=client_for('eng.sky');pm=client_for('pm.sky');verified(client_for,wo,'100')
    s=eng.post('/api/v1/work-snags',{'woId':wo['id'],'description':'Pile head finish requires acceptance','blocking':True},format='json',**key());assert s.status_code==201,s.data
    snag=s.data
    c=eng.post(BASE,body(wo),format='json',**key());assert c.status_code==201,c.data
    c=c.data;assert go(eng,c,'submit',BASE).data['code']=='BLOCKING_SNAG'
    waiver=eng.post('/api/v1/snag-waivers',{'snagId':snag['id'],'reason':'Accepted by IE with documented repair method IE/REPAIR/001'},format='json',**key());assert waiver.status_code==201,waiver.data
    v=waiver.data;assert go(eng,v,'submit','/api/v1/snag-waivers').status_code==200
    assert go(eng,v,'approve','/api/v1/snag-waivers',note='self').status_code==403
    assert go(pm,v,'approve','/api/v1/snag-waivers').status_code==422
    assert go(pm,v,'approve','/api/v1/snag-waivers',note='IE acceptance verified; waiver authorised').data['status']=='approved'
    assert go(eng,c,'submit',BASE).data['status']=='in_review'
    signed=go(pm,c,'approve',BASE);assert signed.status_code==200,signed.data
    d=signed.data;assert d['completionPct']=='100' and d['signedBy'] and d['snags'][0]['status']=='waived'
    assert any(e['type']=='file' and e['checksum'] for e in d['evidence'])
    assert eng.patch(BASE+'/'+c['id'],{'expectedVersion':d['version'],'remarks':'silent change','checklist':[]},format='json').status_code in (409,422)
    assert eng.post('/api/v1/measurements',measurement_body(wo,'1'),format='json',**key()).data['code']=='FINAL_CERTIFIED'
    assert go(maker,wo,'close').data['code']=='UNBILLED_MEASUREMENTS'


def test_changed_sources_and_late_snags_are_rechecked_at_signature(seeded,client_for):
    _,wo=release(client_for);eng=client_for('eng.sky');pm=client_for('pm.sky');verified(client_for,wo,'40')
    c=eng.post(BASE,body(wo,'partial'),format='json',**key()).data
    assert go(eng,c,'submit',BASE).status_code==200
    verified(client_for,wo,'10')
    assert go(pm,c,'approve',BASE).data['code']=='CERT_SOURCES_CHANGED'
    assert go(pm,c,'return',BASE,note='Refresh the additional verified scope').data['status']=='returned'
    assert go(eng,c,'submit',BASE).status_code==200
    snag=eng.post('/api/v1/work-snags',{'woId':wo['id'],'description':'New blocking defect during review','blocking':True},format='json',**key()).data
    assert go(pm,c,'approve',BASE).data['code']=='BLOCKING_SNAG'
    assert eng.post('/api/v1/work-snags/'+snag['id']+'/close',{'expectedVersion':snag['version'],'note':'self close'},format='json').status_code==403
    closed=pm.post('/api/v1/work-snags/'+snag['id']+'/close',{'expectedVersion':snag['version'],'note':'Repair independently inspected'},format='json');assert closed.status_code==200,closed.data
    # A newly closed snag changes the certification source set; it must be resubmitted explicitly.
    assert go(pm,c,'return',BASE,note='Include the snag closure record').data['status']=='returned'
    assert go(eng,c,'submit',BASE).status_code==200
    signed=go(pm,c,'approve',BASE);assert signed.status_code==200,signed.data
    assert signed.data['completionPct']=='50'
    snapshot=signed.data['scope'];verified(client_for,wo,'1')
    assert eng.get(BASE+'/'+c['id']).data['scope']==snapshot


def test_certificate_scope_version_idempotency_and_checklist(seeded,client_for):
    _,wo=release(client_for);eng=client_for('eng.sky');verified(client_for,wo,'20');b=body(wo,'partial');k=key()
    c=eng.post(BASE,b,format='json',**k);assert c.status_code==201,c.data
    d=c.data;assert eng.post(BASE,b,format='json',**k).data['id']==d['id']
    assert eng.post(BASE,{**b,'remarks':'changed'},format='json',**k).status_code==409
    assert client_for('pm.met').get(BASE+'/'+d['id']).status_code==404
    assert eng.patch(BASE+'/'+d['id'],{'expectedVersion':999,'checklist':b['checklist']},format='json').status_code==409
    b['checklist'][0]['passed']=False
    r=eng.patch(BASE+'/'+d['id'],{'expectedVersion':d['version'],'checklist':b['checklist']},format='json');assert r.status_code==200,r.data
    assert go(eng,d,'submit',BASE).data['code']=='CHECKLIST_INCOMPLETE'
    final=eng.post(BASE,body(wo),format='json',**key());assert final.status_code==201,final.data
    assert go(eng,final.data,'submit',BASE).data['code']=='SCOPE_INCOMPLETE'
