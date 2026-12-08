"""WK-03 immutable verified measurements with explicit arithmetic and dated WO authority."""
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from core.services import DomainError, audit, emit, business_date, check_version, next_document_no
from projects.models import DrawingRevision, StructureElement
from files.models import FileObject
from .common import EDITABLE, need, open_project, r2, r3, stamp, decide, verified_qty, Z
from .models import WorkOrder, WorkOrderLine, Measurement
from .work_orders import authorise_measurement


def rows_value(rows):
    if not rows: raise DomainError('Enter measured dimensions or a justified direct quantity',field_errors={'rows':['Required']})
    out=[]; total=Z
    for i,d in enumerate(rows,1):
        kind=d.get('formula','volume'); names={'count':['nos'],'length':['nos','length'],'area':['nos','length','breadth'],'volume':['nos','length','breadth','depth'],'direct':['qty']}.get(kind)
        if not names: raise DomainError('Unknown measurement formula')
        qty=Decimal(1); values={}
        try:
            for name in names:
                v=Decimal(str(d.get(name,'')))
                if not v.is_finite() or v<=0 or v>Decimal('999999999'): raise ValueError()
                values[name]=f'{v.normalize():f}';qty*=v
        except (InvalidOperation,ValueError): raise DomainError(f'Measurement row {i}: positive finite dimensions required')
        if kind=='direct' and not d.get('description','').strip(): raise DomainError('Explain direct quantity basis')
        qty=r3(qty)
        if qty<=0 or qty>Decimal('999999999999999.999'): raise DomainError('Measured quantity is outside supported precision')
        total+=qty;out.append({'formula':kind,'description':str(d.get('description',''))[:500],**values,'qty':f'{qty.normalize():f}'})
    if total>Decimal('999999999999999.999'): raise DomainError('Total measurement exceeds supported precision')
    return out,r3(total)


def root_lock(wo):
    open_project(wo.project)
    return WorkOrder.objects.select_for_update().get(pk=wo.pk)


def validate(m, exclude=None):
    if m.wo.certificates.filter(kind='final',status='approved').exists():
        raise DomainError('Final certification has frozen the measured work; use the authorised contract correction process',code='FINAL_CERTIFIED',status=409)
    if m.drawing_revision_id and not DrawingRevision.objects.filter(pk=m.drawing_revision_id,project=m.project).exists():
        raise DomainError('Choose a drawing revision of this project')
    if m.element_id and not StructureElement.objects.filter(pk=m.element_id,project=m.project).exists():
        raise DomainError('Choose a structure element of this project')
    if m.wo.status!='released' or m.measured_on>business_date() or m.measured_on<m.wo.start_date or m.measured_on>m.wo.end_date:
        raise DomainError('Measurement must be in the released work period and not in the future',code='WO_NOT_RELEASED',status=409)
    if m.kind=='adjustment':
        original=m.adjusts
        if not original or original.status!='approved' or original.line_id!=m.line_id or m.measured_on<original.measured_on or not m.adjustment_reason.strip():
            raise DomainError('Adjustment needs a verified original, a valid date and correction reason')
        adjusted=original.adjustments.filter(status='approved')
        if exclude:adjusted=adjusted.exclude(pk=exclude)
        if original.qty+(adjusted.aggregate(n=Sum('qty'))['n'] or Z)+m.qty<0:
            raise DomainError('Adjustment exceeds the original verified quantity',code='ADJUSTMENT_EXCESS',status=409)
        if m.qty>0:
            authorise_measurement(m.line,m.measured_on,m.qty,exclude)
        elif verified_qty(m.line,exclude)+m.qty<0:
            raise DomainError('Cumulative verified quantity cannot be negative',code='ADJUSTMENT_EXCESS',status=409)
        m.line_revision=original.line_revision;m.rate=original.rate
    else:
        m.line_revision=authorise_measurement(m.line,m.measured_on,m.qty,exclude);m.rate=m.line_revision.rate
    m.amount=r2(m.qty*m.rate)
    m.prior_cumulative=verified_qty(m.line,exclude);m.cumulative=m.prior_cumulative+m.qty
    if m.drawing_revision_id:
        dr=m.drawing_revision
        if dr.project_id!=m.project_id or dr.status not in ['issued','superseded'] or not dr.issued_at:
            raise DomainError('Use a formally issued drawing of this project',code='DRAWING_NOT_ISSUED',status=409)
        if dr.issued_at.date()>m.measured_on:
            raise DomainError('Drawing was not issued on the measurement date',code='DRAWING_NOT_ISSUED',status=409)
    if m.element_id and m.element.project_id!=m.project_id: raise DomainError('Structure element belongs to another project')


@transaction.atomic
def create(user,authz,wo,line,data,rows):
    wo=root_lock(wo);line=WorkOrderLine.objects.select_for_update().get(pk=line.pk)
    if line.wo_id!=wo.pk: raise DomainError('Choose a line of this work order')
    normalized,qty=rows_value(rows)
    original=None
    if data.get('adjusts_id'):
        original=Measurement.objects.select_for_update().filter(pk=data['adjusts_id'],wo=wo,line=line,status='approved').first()
        if not original: raise DomainError('Choose a verified original measurement')
    if data.get('adjustment_sign',1)==-1:
        if not original: raise DomainError('Negative quantity requires an adjustment reference')
        qty=-qty
    m=Measurement(org=wo.org,entity=wo.entity,project=wo.project,wo=wo,line=line,created_by=user,updated_by=user,rows=normalized,qty=qty,
                  kind='adjustment' if original else 'measurement',adjusts=original,adjustment_reason=data.get('adjustment_reason',''),
                  measured_on=data['measured_on'],location=data['location'],chainage=data.get('chainage',''),
                  drawing_revision_id=data.get('drawing_revision_id'),element_id=data.get('element_id'))
    need(authz,m,'create_draft');validate(m)
    m.document_no=next_document_no(wo.entity,'MB');m.save()
    audit('measurement.create',m,actor=user);emit('measurement.created',f'mb:{m.pk}',{'id':str(m.pk)})
    return m


@transaction.atomic
def update(user,authz,m,version,data,rows):
    root_lock(m.wo);WorkOrderLine.objects.select_for_update().get(pk=m.line_id)
    m=Measurement.objects.select_for_update().get(pk=m.pk);check_version(m,version);need(authz,m,'edit_draft')
    if m.status not in EDITABLE: raise DomainError('Verified measurements are immutable; create an adjustment',code='USE_ADJUSTMENT',status=409)
    for field in ['measured_on','location','chainage','drawing_revision_id','element_id','adjustment_reason']:
        if field in data:setattr(m,field,data[field])
    normalized,qty=rows_value(rows);m.rows=normalized;m.qty=-qty if m.qty<0 else qty
    validate(m,m.pk);stamp(m,user,'update');return m


@transaction.atomic
def transition(user,authz,m,version,action,note=''):
    root_lock(m.wo);WorkOrderLine.objects.select_for_update().get(pk=m.line_id)
    m=Measurement.objects.select_for_update().get(pk=m.pk);check_version(m,version)
    def check(o):
        validate(o,o.pk)
        if not FileObject.objects.filter(owner_type=o._meta.label_lower,owner_id=o.pk,status='complete',is_current=True,is_removed=False).exists():
            raise DomainError('Upload the measurement sheet or site evidence',code='PROOF_REQUIRED',status=409)
    def approve(o):
        check(o);o.verified_at=timezone.now();o.verified_by=user
    decide(user,authz,m,action,note,on_submit=check,on_approve=approve,amount=abs(m.amount))
    return m
