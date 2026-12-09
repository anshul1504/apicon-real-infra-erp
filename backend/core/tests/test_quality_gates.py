"""Cross-module acceptance: quality authority is enforced by real completion APIs."""
from datetime import date
from decimal import Decimal
import pytest
from django.utils import timezone
from core.services import business_date,DomainError
from core.models import Project
from iam.models import User
from iam.authz import Authz
from snags.models import Snag
from quality.models import ChecklistTemplate,Inspection
from contracts.models import WorkOrder
from contracts.tests.test_work_orders import release,key,go
from contracts.tests.test_execution import verified
from contracts.tests.test_certificates import body,BASE

pytestmark=pytest.mark.django_db


def snag(p,wo=None):
    u=User.objects.get(username='eng.sky')
    return Snag.objects.create(org=p.org,entity=p.entity,project=p,wo=wo,summary='Unresolved mandatory defect',
        location='Pier P3',captured_at=timezone.now(),severity='critical',blocking=True,status='open',
        document_no='SNG/GATE/001',created_by=u,updated_by=u)


def test_quality_blocks_wcc_and_changed_quality_requires_resubmission(seeded,client_for):
    _,order=release(client_for);verified(client_for,order,'40');wo=WorkOrder.objects.get(pk=order['id'])
    eng=client_for('eng.sky');pm=client_for('pm.sky')
    cert=eng.post(BASE,body(order,'partial'),format='json',**key()).data
    s=snag(wo.project,wo)
    blocked=go(eng,cert,'submit',BASE);assert blocked.status_code==409 and blocked.data['code']=='BLOCKING_SNAGS'
    # Fixtures represent separately verified closure; SN-03 tests exercise its actual authority/evidence flow.
    s.status='closed';s.save(update_fields=['status'])
    assert go(eng,cert,'submit',BASE).status_code==200
    u=User.objects.get(username='qa.sky')
    t=ChecklistTemplate.objects.create(org=wo.org,entity=wo.entity,project=wo.project,title='Gate test',status='approved',
        items=[{'id':'finish','question':'Surface accepted','mandatory':True}],created_by=u,updated_by=u)
    i=Inspection.objects.create(org=wo.org,entity=wo.entity,project=wo.project,wo=wo,template=t,template_snapshot={'title':t.title,'items':t.items},
        inspected_on=business_date(),location='Pier P3',blocking=True,passed=False,status='approved',document_no='QCI/GATE/001',created_by=u,updated_by=u)
    assert go(pm,cert,'approve',BASE).data['code']=='QC_COMPLETION_BLOCKED'
    i.blocking=False;i.passed=True;i.revision+=1;i.save(update_fields=['blocking','passed','revision'])
    assert go(pm,cert,'approve',BASE).data['code']=='CERT_SOURCES_CHANGED'
    assert go(pm,cert,'return',BASE,note='Include independent QC acceptance').status_code==200
    assert go(eng,cert,'submit',BASE).status_code==200
    signed=go(pm,cert,'approve',BASE);assert signed.status_code==200,signed.data
    sources=[e for e in signed.data['evidence'] if e['type']=='quality_gate']
    assert len(sources)==3 and any(e['records'] for e in sources if e['source']=='inspections')


def test_quality_blocks_activity_finish_and_project_closure_review(seeded,client_for):
    from projects.tests.test_schedule import setup,add
    from projects.schedule import record_progress
    from projects.project_master import closure_review
    c,p,schedule=setup(client_for)
    schedule=add(c,schedule,key='QG-1',name='Quality-gated completion',duration=1)
    for actor,action in [(c,'submit'),(client_for('pm.sky'),'approve')]:
        current=actor.get('/api/v1/schedules/'+schedule['id']).data
        r=actor.post('/api/v1/schedules/'+schedule['id']+'/transitions',{'expectedVersion':current['version'],'action':action},format='json');assert r.status_code==200,r.data
    finding=snag(p);planner=User.objects.get(username='planner.sky')
    with pytest.raises(DomainError) as blocked:
        record_progress(planner,Authz(planner),p,'QG-1',date(2026,1,5),date(2026,1,6),Decimal('100'))
    assert blocked.value.code=='BLOCKING_SNAGS'
    review=closure_review(p);quality=next(g for g in review['groups'] if g['key']=='quality')
    assert quality['blocking'] and quality['count']==1 and not review['canClose']
    # Another project's finding cannot gate SKY's completion once SKY itself is clear.
    finding.status='closed';finding.save(update_fields=['status'])
    other=Project.objects.get(code='MET');snag(other)
    event=record_progress(planner,Authz(planner),p,'QG-1',date(2026,1,5),date(2026,1,6),Decimal('100'))
    assert event.actual_finish==date(2026,1,6)


def test_in_app_quality_notices_require_recipient_and_current_project_scope(seeded,client_for):
    from snags.models import SnagNotice
    sky=Project.objects.get(code='SKY');met=Project.objects.get(code='MET')
    owner=User.objects.get(username='pm.sky');other=User.objects.get(username='qa.lead')
    own=snag(sky);foreign=snag(met)
    for i,(source,recipient) in enumerate([(own,owner),(foreign,owner),(own,other)]):
        SnagNotice.objects.create(snag=source,recipient=recipient,trigger='overdue',source_event_id=f'gate-notice:{i}')
    r=client_for('pm.sky').get('/api/v1/me/quality-alerts');assert r.status_code==200,r.data
    assert len(r.data['items'])==1 and str(own.pk) in r.data['items'][0]['link']
    assert client_for('vendor.western').get('/api/v1/me/quality-alerts').data['items']==[]
