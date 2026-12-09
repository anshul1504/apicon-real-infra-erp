"""WK-01 work orders & variations, WK-04 snags & completion certificates, WK-05 contract documents."""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.services import DomainError, audit, business_date, check_version, next_document_no, emit
from projects.models import BoqLine, StructureElement, WbsNode
from procurement.models import Commitment

from .common import EDITABLE, Z, budget_code, decide, need, open_project, r2, r3, stamp, verified_qty
from .models import (DOC_STAGES, CompletionCertificate, ContractDocument, Measurement, VariationLine, WorkOrder, WorkOrderLine,
                     WorkOrderLineRevision, WorkOrderMilestone, WorkOrderSnag, WorkOrderVariation)

CONTRACTOR_TYPES = ('contractor', 'service', 'equipment')
PCT_FIELDS = ('retention_pct', 'gst_pct', 'tds_pct', 'advance_pct', 'advance_recovery_pct', 'ld_rate_pct', 'ld_cap_pct')
WO_FIELDS = ('title', 'scope', 'start_date', 'end_date', 'payment_terms_days', 'dlp_months', 'variation_terms', 'terms_notes') + PCT_FIELDS


# ---- WK-01 work order ------------------------------------------------------------------------------------------------
def _check_vendor(vendor):
    from vendors.eligibility import require_award_eligible
    require_award_eligible(vendor)
    if vendor.vendor_type not in CONTRACTOR_TYPES:
        raise DomainError('Work orders are issued to sub-contractors, service providers or equipment hirers', field_errors={'vendorId': ['Not a contractor']})
    if vendor.status != 'active':
        raise DomainError('Contractor is not approved / is blocked for new awards', code='VENDOR_NOT_ELIGIBLE', status=409)


def _set_lines(wo, lines):
    if not lines:
        raise DomainError('Add at least one work order line', field_errors={'lines': ['Required']})
    wo.lines.all().delete()
    total, seen = Z, set()
    for i, l in enumerate(lines, 1):
        wbs = WbsNode.objects.filter(pk=l['wbsId'], project=wo.project, is_active=True).first()
        if not wbs or not wbs.published_at:
            raise DomainError(f'Line {i}: pick an active WBS of this project', field_errors={'lines': [f'Line {i}: WBS']})
        boq = BoqLine.objects.filter(pk=l['boqLineId'], boq__project=wo.project, boq__status='approved').first() if l.get('boqLineId') else None
        if l.get('boqLineId') and not boq:
            raise DomainError(f'Line {i}: BOQ line must come from the approved client BOQ', field_errors={'lines': [f'Line {i}: BOQ']})
        el = StructureElement.objects.filter(pk=l['elementId'], project=wo.project).first() if l.get('elementId') else None
        if l.get('elementId') and not el:
            raise DomainError('Structure element must belong to this project', field_errors={'elementId': ['Invalid']})
        qty, rate = r3(l['qty']), r2(l['rate'])
        if qty <= 0 or rate < 0:
            raise DomainError(f'Line {i}: quantity must be positive and rate non-negative', field_errors={'lines': [f'Line {i}: qty / rate']})
        key = (wbs.pk, (l.get('description') or '').strip().lower())
        if key in seen:
            raise DomainError(f'Line {i}: duplicate scope line', field_errors={'lines': [f'Line {i}: duplicate']})
        seen.add(key)
        amt = r2(qty * rate)
        WorkOrderLine.objects.create(wo=wo, line_no=i, wbs=wbs, boq_line=boq, element=el, description=(l.get('description') or (boq.description[:500] if boq else wbs.name)).strip(),
                                     uom=(l.get('uom') or '').strip()[:12] or 'LS', qty=qty, rate=rate, amount=amt)
        total += amt
    if len(str(r2(total)).replace('.', '')) > 18:
        raise DomainError('Work order value exceeds supported precision')
    wo.total = wo.original_total = r2(total)


def _set_milestones(wo, ms):
    wo.milestones.all().delete()
    tot = Z
    for m in ms or []:
        pct = Decimal(str(m.get('pctOfValue') or 0))
        if not 0 <= pct <= 100 or not wo.start_date <= m['dueDate'] <= wo.end_date:
            raise DomainError('Milestones need 0–100% and a date within the contract period', field_errors={'milestones': ['Invalid']})
        tot += pct
        WorkOrderMilestone.objects.create(wo=wo, name=m['name'][:200], due_date=m['dueDate'], pct_of_value=pct)
    if tot > 100:
        raise DomainError('Milestone percentages exceed 100%', field_errors={'milestones': ['Over 100%']})


def _check_terms(wo):
    if wo.end_date < wo.start_date:
        raise DomainError('Completion date is before start', field_errors={'endDate': ['Before start']})
    for f in PCT_FIELDS:
        if not (Z <= Decimal(getattr(wo, f)) <= 100):
            raise DomainError('Percentages must be 0–100', field_errors={f: ['Invalid']})


@transaction.atomic
def wo_create(user, authz, project, vendor, data, lines, milestones):
    project = open_project(project)
    _check_vendor(vendor)
    if vendor.entity_id != project.entity_id or vendor.org_id != project.org_id:
        raise DomainError('Contractor belongs to a different entity', code='VENDOR_NOT_ELIGIBLE', status=409)
    wo = WorkOrder(org_id=project.org_id, entity_id=project.entity_id, project=project, vendor=vendor, created_by=user, updated_by=user,
                   **{k: v for k, v in data.items() if k in WO_FIELDS})
    need(authz, wo, 'create_draft')
    _check_terms(wo)
    wo.document_no = next_document_no(project.entity, 'WO')
    wo.save()
    _set_lines(wo, lines)
    _set_milestones(wo, milestones)
    wo.save()
    audit('work_order.create', wo, actor=user)
    emit('work_order.created', f'work_order:{wo.pk}:1', {'id': str(wo.pk)})
    return wo


@transaction.atomic
def wo_update(user, authz, wo, version, data, lines=None, milestones=None):
    open_project(wo.project)
    wo = WorkOrder.objects.select_for_update().get(pk=wo.pk)
    check_version(wo, version)
    if wo.status not in EDITABLE:
        raise DomainError('A submitted work order is changed only through an approved variation', code='USE_VARIATION', status=409)
    need(authz, wo, 'edit_draft')
    for k, v in data.items():
        if k in WO_FIELDS:
            setattr(wo, k, v)
    _check_terms(wo)
    if lines is not None:
        _set_lines(wo, lines)
    if milestones is not None:
        _set_milestones(wo, milestones)
    if any(not wo.start_date <= m.due_date <= wo.end_date for m in wo.milestones.all()):
        raise DomainError('Existing milestones fall outside the revised period', field_errors={'milestones': ['Invalid dates']})
    stamp(wo, user, 'update')
    return wo


def _commit(wo, amount, reason, rev=None):
    by = defaultdict(lambda: Z)
    if isinstance(amount, dict):
        by = amount
    for code, amt in by.items():
        if amt:
            Commitment.objects.create(org_id=wo.org_id, project=wo.project, budget_code=code, source_type='contracts.workorder', source_id=wo.pk,
                                      document_no=wo.document_no, revision=wo.revision if rev is None else rev, amount=r2(amt), reason=reason)


def _line_values(wo):
    by = defaultdict(lambda: Z)
    for l in wo.lines.select_related('wbs'):
        by[budget_code(l.wbs)] += l.amount
    return by


@transaction.atomic
def wo_transition(user, authz, wo, action, version, note='', signed_ref=''):
    open_project(wo.project)
    wo = WorkOrder.objects.select_for_update().get(pk=wo.pk)
    check_version(wo, version)

    def on_submit(o):
        if not o.lines.exists():
            raise DomainError('Add at least one work order line', field_errors={'lines': ['Required']})
        _check_vendor(o.vendor)
        _check_terms(o)
        if o.lines.filter(wbs__is_active=False).exists():
            raise DomainError('Scope contains inactive WBS', code='WBS_INACTIVE', status=409)

    def on_approve(o):
        o.approved_at = timezone.now()
        for l in o.lines.all():
            WorkOrderLineRevision.objects.get_or_create(line=l, revision_no=0, defaults={'qty': l.qty, 'rate': l.rate, 'effective_from': o.start_date})

    if action == 'release':
        if wo.status != 'approved':
            raise DomainError('Only an approved work order can be released', code='INVALID_TRANSITION', status=409)
        need(authz, wo, 'release')
        if not (signed_ref or '').strip():
            raise DomainError('Record the signed work order reference (contractor acceptance)', field_errors={'signedRef': ['Required']})
        _check_vendor(wo.vendor)
        from files.models import FileObject
        files = list(FileObject.objects.select_for_update().filter(owner_type=wo._meta.label_lower, owner_id=wo.pk, is_current=True, is_removed=False, status='complete', doc_type='signed_copy'))
        if not files:
            raise DomainError('Upload the signed work order before release', code='SIGNED_COPY_REQUIRED', status=409)
        wo.signed_files = [{'id': str(f.pk), 'filename': f.filename, 'checksum': f.checksum_sha256, 'revision': f.revision} for f in files]
        wo.status, wo.signed_ref, wo.released_at, wo.released_by = 'released', signed_ref.strip()[:200], timezone.now(), user
        _commit(wo, _line_values(wo), 'release')
        stamp(wo, user, 'release', signed_ref)
        return wo
    if action == 'close':
        if wo.status != 'released':
            raise DomainError('Only a released work order can be closed', code='INVALID_TRANSITION', status=409)
        need(authz, wo, 'close')
        if not wo.certificates.filter(kind='final', status='approved').exists():
            raise DomainError('Sign the final completion certificate first', code='NO_FINAL_WCC', status=409)
        from core.quality_gates import require_completion
        require_completion(wo.project,wo=wo)
        if wo.bills.filter(status__in=['draft', 'returned', 'in_review']).exists():
            raise DomainError('Settle or cancel open contractor bills first', code='OPEN_BILLS', status=409)
        if wo.certificates.filter(status__in=['draft','returned','rejected','in_review']).exists():
            raise DomainError('Resolve the open completion certificates first',code='OPEN_CERTIFICATES',status=409)
        if wo.snag_waivers.filter(status__in=['draft','returned','rejected','in_review']).exists():
            raise DomainError('Resolve the open snag waiver first',code='OPEN_WAIVER',status=409)
        if wo.snags.filter(status='open',blocking=True).exists():
            raise DomainError('A blocking snag remains open',code='BLOCKING_SNAG',status=409)
        if wo.variations.filter(status__in=['draft', 'returned', 'in_review']).exists():
            raise DomainError('Close the open variation first', code='OPEN_VARIATION', status=409)
        if wo.measurements.filter(status__in=['draft','returned','rejected','in_review']).exists():
            raise DomainError('Resolve the open measurement records first',code='OPEN_MEASUREMENTS',status=409)
        from .models import BillAllocation
        billed_measurements=BillAllocation.objects.filter(bill__wo=wo,bill__status__in=['posted','paid'],active=True).values_list('measurement_id',flat=True)
        if wo.measurements.filter(status='approved').exclude(pk__in=billed_measurements).exists():
            raise DomainError('Allocate verified work to posted contractor bills before closure',code='UNBILLED_MEASUREMENTS',status=409)
        # release the unbilled remainder of the commitment
        billed = defaultdict(lambda: Z)
        from .models import BillAllocation
        for a in BillAllocation.objects.filter(bill__wo=wo, bill__status__in=['posted', 'paid'], active=True).select_related('measurement__line__wbs'):
            billed[budget_code(a.measurement.line.wbs)] += a.amount
        delta = {k: billed[k] - v for k, v in _line_values(wo).items()}
        _commit(wo, delta, 'close')
        wo.status, wo.closed_at = 'closed', timezone.now()
        stamp(wo, user, 'close', note)
        return wo
    decide(user, authz, wo, action, note, on_submit=on_submit, on_approve=on_approve, amount=wo.total)
    return wo


def line_revision_on(line, on):
    rev = line.revisions.filter(effective_from__lte=on).order_by('-effective_from', '-revision_no').first()
    if not rev:
        raise DomainError('No authorised line revision on this date (before the work order start)', code='NO_LINE_REVISION', status=409)
    return rev


# ---- variations -------------------------------------------------------------------------------------------------------
def _check_variation(v):
    if v.wo.certificates.filter(kind='final',status='approved').exists():
        raise DomainError('Final certification has frozen the work scope',code='FINAL_CERTIFIED',status=409)
    if v.wo.variations.exclude(pk=v.pk).filter(status__in=['draft', 'returned', 'in_review']).exists():
        raise DomainError('Another variation is already open', code='OPEN_VARIATION', status=409)
    if v.kind not in WorkOrderVariation.KINDS or not (v.reason or '').strip():
        raise DomainError('Variation type and reason are required', field_errors={'reason': ['Required']})
    if v.effective_from < v.wo.start_date:
        raise DomainError('Effective date is before the work order start', field_errors={'effectiveFrom': ['Invalid']})
    # No retroactive re-rating of signed measurements or out-of-order future revisions.
    if v.wo.measurements.filter(status='approved', measured_on__gte=v.effective_from).exists():
        raise DomainError('Verified measurements already use this period; use a later effective date', code='MEASURED_PERIOD', status=409)
    if WorkOrderLineRevision.objects.filter(line__wo=v.wo, effective_from__gt=v.effective_from).exists():
        raise DomainError('A later scope revision is already authorised', code='REVISION_DATE_ORDER', status=409)


@transaction.atomic
def authorise_measurement(line, on, qty, exclude=None):
    """WK-01 scope gate shared by WK-03 capture/check. Caller holds the WO lock until measurement is saved."""
    WorkOrder.objects.select_for_update().get(pk=line.wo_id)
    line = WorkOrderLine.objects.select_for_update().get(pk=line.pk)
    if line.wo.status != 'released' or on < line.wo.start_date:
        raise DomainError('Measurement needs an open released work order and a date on or after its start', code='WO_NOT_RELEASED', status=409)
    rev = line_revision_on(line, on)
    if qty <= 0 or verified_qty(line, exclude) + qty > min(rev.qty, line.qty):
        raise DomainError('Measurement exceeds authorised scope; approve a variation first', code='VARIATION_REQUIRED', status=409)
    return rev


def _set_vlines(v, lines):
    if not lines:
        raise DomainError('Add at least one variation line', field_errors={'lines': ['Required']})
    v.lines.all().delete()
    delta = Z
    seen = set()
    for i, l in enumerate(lines, 1):
        qa, ra = r3(l['qtyAfter']), r2(l['rateAfter'])
        if qa < 0 or ra < 0:
            raise DomainError(f'Line {i}: quantity / rate cannot be negative', field_errors={'lines': [f'Line {i}']})
        if l.get('lineId'):
            line = WorkOrderLine.objects.filter(pk=l['lineId'], wo=v.wo).first()
            if not line:
                raise DomainError(f'Line {i}: not a line of this work order', field_errors={'lines': [f'Line {i}']})
            if line.pk in seen:
                raise DomainError(f'Line {i}: line repeated', field_errors={'lines': [f'Line {i}']})
            seen.add(line.pk)
            done = verified_qty(line)
            if qa < done:
                raise DomainError(f'Line {line.line_no}: cannot reduce below the verified measured quantity {done}', code='BELOW_MEASURED', status=409)
            if qa == line.qty and ra == line.rate:
                raise DomainError(f'Line {line.line_no}: nothing changes', field_errors={'lines': [f'Line {i}: no change']})
            if ra != line.rate and not (l.get('rateBasis') or '').strip():
                raise DomainError(f'Line {line.line_no}: a rate change needs a rate analysis / justification', field_errors={'lines': [f'Line {i}: rate basis']})
            VariationLine.objects.create(variation=v, line=line, wbs=line.wbs, description=line.description, uom=line.uom, qty_before=line.qty,
                                         rate_before=line.rate, qty_after=qa, rate_after=ra, rate_basis=(l.get('rateBasis') or '')[:1000])
            delta += r2(qa * ra) - line.amount
        else:
            wbs = WbsNode.objects.filter(pk=l.get('wbsId'), project=v.project, is_active=True).first()
            if not wbs or not wbs.published_at or not (l.get('description') or '').strip() or qa <= 0:
                raise DomainError(f'Line {i}: a new item needs WBS, description and quantity', field_errors={'lines': [f'Line {i}: new item']})
            if not (l.get('rateBasis') or '').strip():
                raise DomainError(f'Line {i}: a new item needs a rate analysis / justification', field_errors={'lines': [f'Line {i}: rate basis']})
            VariationLine.objects.create(variation=v, wbs=wbs, description=l['description'][:500], uom=(l.get('uom') or 'LS')[:12], qty_after=qa, rate_after=ra,
                                         rate_basis=l['rateBasis'][:1000])
            delta += r2(qa * ra)
    v.delta_amount = r2(delta)


@transaction.atomic
def variation_create(user, authz, wo, data, lines):
    open_project(wo.project)
    wo = WorkOrder.objects.select_for_update().get(pk=wo.pk)
    if wo.status != 'released':
        raise DomainError('Variations apply to a released work order', code='INVALID_TRANSITION', status=409)
    if data['kind'] not in WorkOrderVariation.KINDS:
        raise DomainError('Unknown variation type', field_errors={'kind': ['Invalid']})
    if data['effective_from'] < wo.start_date:
        raise DomainError('Effective date is before the work order start', field_errors={'effectiveFrom': ['Too early']})
    last = wo.variations.order_by('-variation_no').first()
    v = WorkOrderVariation(org_id=wo.org_id, entity_id=wo.entity_id, project=wo.project, wo=wo, created_by=user, updated_by=user,
                           variation_no=1 if last is None else last.variation_no + 1, kind=data['kind'], reason=data['reason'],
                           client_ref=data.get('client_ref', ''), effective_from=data['effective_from'])
    need(authz, v, 'create_draft')
    if wo.variations.filter(status__in=['draft', 'returned', 'in_review']).exists():
        raise DomainError('Finish the open variation first', code='OPEN_VARIATION', status=409)
    _check_variation(v)
    v.document_no = next_document_no(wo.entity, 'WOV')
    v.save()
    _set_vlines(v, lines)
    v.save()
    audit('wo_variation.create', v, actor=user)
    emit('wo_variation.created', f'wo_variation:{v.pk}:1', {'id': str(v.pk)})
    return v


@transaction.atomic
def variation_update(user, authz, v, version, data, lines):
    open_project(v.project)
    WorkOrder.objects.select_for_update().get(pk=v.wo_id)
    v = WorkOrderVariation.objects.select_for_update().get(pk=v.pk)
    check_version(v, version)
    if v.status not in EDITABLE:
        raise DomainError('Only a draft variation can be edited', code='NOT_EDITABLE', status=409)
    need(authz, v, 'edit_draft')
    for k in ('kind', 'reason', 'client_ref', 'effective_from'):
        if k in data:
            setattr(v, k, data[k])
    _check_variation(v)
    if lines is not None:
        _set_vlines(v, lines)
    stamp(v, user, 'update')
    return v


@transaction.atomic
def variation_transition(user, authz, v, action, version, note=''):
    open_project(v.project)
    WorkOrder.objects.select_for_update().get(pk=v.wo_id)
    v = WorkOrderVariation.objects.select_for_update().get(pk=v.pk)
    check_version(v, version)

    def on_approve(o):
        _check_variation(o)
        wo = WorkOrder.objects.select_for_update().get(pk=o.wo_id)
        if wo.status != 'released':
            raise DomainError('Work order is no longer released', code='INVALID_TRANSITION', status=409)
        delta = defaultdict(lambda: Z)
        n = (wo.lines.order_by('-line_no').values_list('line_no', flat=True).first() or 0)
        for vl in o.lines.select_related('line', 'wbs'):
            if vl.line_id:
                line = WorkOrderLine.objects.select_for_update().get(pk=vl.line_id)
                if verified_qty(line) > vl.qty_after:
                    raise DomainError(f'Line {line.line_no}: measured quantity now exceeds the varied quantity', code='BELOW_MEASURED', status=409)
                if (line.qty, line.rate) != (vl.qty_before, vl.rate_before):
                    raise DomainError('Authorised scope changed; revise this proposal', code='STALE_VARIATION', status=409)
                old = line.amount
                last = line.revisions.order_by('-revision_no').first()
                WorkOrderLineRevision.objects.create(line=line, revision_no=0 if last is None else last.revision_no + 1, qty=vl.qty_after, rate=vl.rate_after,
                                                     effective_from=o.effective_from, variation=o)
                line.qty, line.rate, line.amount = vl.qty_after, vl.rate_after, r2(vl.qty_after * vl.rate_after)
                line.revision += 1
                line.save()
                delta[budget_code(line.wbs)] += line.amount - old
            else:
                n += 1
                line = WorkOrderLine.objects.create(wo=wo, line_no=n, wbs=vl.wbs, description=vl.description, uom=vl.uom, qty=vl.qty_after, rate=vl.rate_after,
                                                    amount=r2(vl.qty_after * vl.rate_after))
                WorkOrderLineRevision.objects.create(line=line, revision_no=0, qty=line.qty, rate=line.rate, effective_from=o.effective_from, variation=o)
                vl.line = line
                vl.save(update_fields=['line'])
                delta[budget_code(line.wbs)] += line.amount
        wo.revision += 1
        wo.total = r2(wo.lines.aggregate(s=Sum('amount'))['s'] or 0)
        stamp(wo, user, 'varied', o.reason, {'variation': str(o.pk)})
        _commit(wo, delta, 'variation')
        o.approved_at = timezone.now()
        audit('work_order.varied', wo, actor=user, data={'variation': o.document_no, 'delta': str(o.delta_amount)})

    def on_submit(o):
        _check_variation(o)
        if o.wo.status != 'released':
            raise DomainError('Work order is no longer open for variation', code='INVALID_TRANSITION', status=409)
    decide(user, authz, v, action, note, on_submit=on_submit, on_approve=on_approve, amount=abs(v.delta_amount))
    return v


# ---- WK-04 snags & completion certificate ------------------------------------------------------------------------------
@transaction.atomic
def snag_raise(user, authz, wo, data):
    if not authz.can('wo_snag', 'create_draft', wo).allowed:
        from .common import deny
        deny()
    line = WorkOrderLine.objects.filter(pk=data.get('lineId'), wo=wo).first() if data.get('lineId') else None
    s = WorkOrderSnag.objects.create(wo=wo, line=line, description=data['description'], location=data.get('location', ''), blocking=bool(data.get('blocking')), raised_by=user)
    audit('wo_snag.raise', wo, actor=user, data={'snag': str(s.pk), 'blocking': s.blocking})
    return s


@transaction.atomic
def snag_resolve(user, authz, snag, action, note):
    from .common import deny
    s = WorkOrderSnag.objects.select_for_update().get(pk=snag.pk)
    if s.status != 'open':
        raise DomainError('Snag already resolved', code='INVALID_TRANSITION', status=409)
    if not (note or '').strip():
        raise DomainError('Record the closure / waiver note', field_errors={'note': ['Required']})
    if action == 'close':
        if not authz.can('wo_snag', 'close', s.wo).allowed:
            deny()
    elif action == 'waive':
        if not authz.can('wo_snag', 'waive', s.wo).allowed:
            deny()
        if s.raised_by_id == user.pk:
            deny('The person who raised a snag cannot waive it')
    else:
        raise DomainError('Unknown snag action')
    s.status = 'closed' if action == 'close' else 'waived'
    s.resolution, s.resolved_by, s.resolved_at = note[:1000], user, timezone.now()
    s.save()
    audit(f'wo_snag.{action}', s.wo, actor=user, reason=note, data={'snag': str(s.pk)})
    return s


def scope_of(wo):
    rows, auth_v, done_v = [], Z, Z
    for l in wo.lines.all():
        v = verified_qty(l)
        pct = (v / l.qty * 100) if l.qty else Z
        rows.append({'lineId': str(l.pk), 'lineNo': l.line_no, 'description': l.description, 'uom': l.uom, 'wbs':l.wbs.code,'lineRevision':l.revision,'authorisedQty': f'{l.qty.normalize():f}',
                     'verifiedQty': f'{v.normalize():f}', 'pct': f'{r2(min(pct, Decimal(100))).normalize():f}', 'complete': v >= l.qty})
        auth_v += l.amount
        done_v += r2(min(v, l.qty) * l.rate)
    return rows, (r2(done_v / auth_v * 100) if auth_v else Z)


def _snags_state(wo):
    return [{'id': str(s.pk), 'description': s.description, 'location': s.location, 'blocking': s.blocking, 'status': s.status, 'resolution': s.resolution,
             'resolvedBy': (s.resolved_by.get_full_name() or s.resolved_by.username) if s.resolved_by_id else None}
            for s in wo.snags.select_related('resolved_by').order_by('raised_at','pk')]


def _evidence(wo, cert):
    from files.models import FileObject
    ms = list(Measurement.objects.filter(wo=wo, status='approved').order_by('measured_on','pk'))
    files = FileObject.objects.filter(org_id=wo.org_id, status='complete', is_removed=False, is_current=True,
                                      owner_type__in=['contracts.measurement', 'contracts.completioncertificate'], owner_id__in=[m.pk for m in ms] + [cert.pk]).order_by('pk')
    return ([{'type': 'measurement', 'id': str(m.pk), 'documentNo': m.document_no, 'qty': str(m.qty), 'verifiedAt': m.verified_at.isoformat() if m.verified_at else None} for m in ms]
            + [{'type': 'file', 'id': str(f.pk), 'filename': f.filename, 'revision': f.revision, 'checksum': f.checksum_sha256, 'ownerType': f.owner_type} for f in files])


def _check_cert(c):
    blocking = c.wo.snags.filter(status='open', blocking=True)
    if blocking.exists():
        raise DomainError(f'{blocking.count()} blocking snag(s) open — close them or record an approved waiver', code='BLOCKING_SNAG', status=409)
    rows, pct = scope_of(c.wo)
    if not any(Decimal(r['verifiedQty']) > 0 for r in rows):
        raise DomainError('No verified measurement to certify', code='NOTHING_TO_CERTIFY', status=409)
    if c.kind == 'final' and not all(r['complete'] for r in rows):
        raise DomainError('Final certificate needs every line fully measured (or reduced by variation); issue a partial certificate instead',
                          code='SCOPE_INCOMPLETE', status=409)
    c.scope, c.completion_pct, c.snags = rows, pct, _snags_state(c.wo)


@transaction.atomic
def cert_create(user, authz, wo, kind, certified_on, remarks=''):
    open_project(wo.project)
    wo = WorkOrder.objects.select_for_update().get(pk=wo.pk)
    if wo.status != 'released':
        raise DomainError('Certificates are issued against a released work order', code='INVALID_TRANSITION', status=409)
    if kind not in ('partial', 'final'):
        raise DomainError('Certificate is partial or final', field_errors={'kind': ['Invalid']})
    c = CompletionCertificate(org_id=wo.org_id, entity_id=wo.entity_id, project=wo.project, wo=wo, kind=kind, certified_on=certified_on, remarks=remarks,
                              created_by=user, updated_by=user)
    need(authz, c, 'create_draft')
    if kind == 'final' and wo.certificates.filter(kind='final').exclude(status__in=['cancelled', 'rejected']).exists():
        raise DomainError('A final certificate already exists for this work order', code='FINAL_EXISTS', status=409)
    c.scope, c.completion_pct = scope_of(wo)
    c.snags = _snags_state(wo)
    c.document_no = next_document_no(wo.entity, 'WCC')
    c.save()
    audit('completion_certificate.create', c, actor=user)
    return c


@transaction.atomic
def cert_transition(user, authz, c, action, version, note=''):
    c = CompletionCertificate.objects.select_for_update().get(pk=c.pk)
    check_version(c, version)

    def on_approve(o):
        _check_cert(o)  # blocking snag raised during review still stops signature
        o.signed_at, o.signed_by = timezone.now(), user
        o.evidence = _evidence(o.wo, o)
    decide(user, authz, c, action, note, on_submit=_check_cert, on_approve=on_approve)
    return c


# ---- WK-05 contract documents ------------------------------------------------------------------------------------------
@transaction.atomic
def doc_create(user, authz, wo, data):
    open_project(wo.project)
    wo = WorkOrder.objects.select_for_update().get(pk=wo.pk)
    if data['stage'] not in DOC_STAGES:
        raise DomainError('Unknown document stage', field_errors={'stage': ['Invalid']})
    d = ContractDocument(org_id=wo.org_id, entity_id=wo.entity_id, project=wo.project, wo=wo, created_by=user, updated_by=user, stage=data['stage'],
                         title=data['title'], reference=data.get('reference', ''), release_to_contractor=bool(data.get('release_to_contractor')),
                         linked_type=data.get('linked_type', ''), linked_id=data.get('linked_id'))
    need(authz, d, 'create_draft')
    if d.linked_type:
        _check_link(d)
    d.document_no = next_document_no(wo.entity, 'CDOC')
    d.save()
    audit('contract_document.create', d, actor=user)
    emit('contract_document.created', f'contract_document:{d.pk}', {'id':str(d.pk)})
    return d


def _check_link(d):
    from .models import ContractorBill
    m = {'measurement': Measurement, 'contractor_bill': ContractorBill, 'completion_certificate': CompletionCertificate}.get(d.linked_type)
    if not m or not m.objects.filter(pk=d.linked_id, wo=d.wo).exists():
        raise DomainError('Link must be a measurement, bill or certificate of this work order', field_errors={'linkedId': ['Invalid']})


def _current_files(d):
    from files.models import FileObject
    return list(FileObject.objects.select_for_update().filter(org_id=d.org_id, owner_type='contracts.contractdocument', owner_id=d.pk, status='complete', is_removed=False,
                                          is_current=True).order_by('created_at'))


@transaction.atomic
def doc_transition(user, authz, d, action, version, note='', release=None):
    open_project(d.project)
    WorkOrder.objects.select_for_update().get(pk=d.wo_id)
    d = ContractDocument.objects.select_for_update().get(pk=d.pk)
    check_version(d, version)
    if action == 'publish':
        if d.status != 'draft':
            raise DomainError('Only a draft revision can be published', code='INVALID_TRANSITION', status=409)
        need(authz, d, 'publish')
        if d.linked_type:_check_link(d)
        files = _current_files(d)
        if not files:
            raise DomainError('Upload the file before publishing', code='NO_FILE', status=409)
        if any(f.scan_status not in ('clean', '') for f in files):
            raise DomainError('A file failed the upload scan', code='FILE_NOT_CLEAN', status=409)
        d.published_files = [{'fileId': str(f.pk), 'filename': f.filename, 'revision': f.revision, 'checksum': f.checksum_sha256, 'size': f.size} for f in files]
        d.status, d.published_at, d.published_by = 'published', timezone.now(), user
        if release is not None:
            d.release_to_contractor = bool(release)
    elif action == 'revise':
        if d.status != 'published':
            raise DomainError('Only a published document can be revised', code='INVALID_TRANSITION', status=409)
        need(authz, d, 'edit_draft')
        if not (note or '').strip():
            raise DomainError('Record why the document is revised', field_errors={'note': ['Required']})
        d.history = d.history + [{'revision': d.revision, 'files': d.published_files, 'publishedAt': d.published_at.isoformat(),
                                  'publishedBy': d.published_by.username if d.published_by_id else None, 'reason': note}]
        d.revision += 1
        d.status, d.published_at, d.published_by = 'draft', None, None
    elif action == 'withdraw':
        if d.status not in ('draft', 'published'):
            raise DomainError('Document already withdrawn', code='INVALID_TRANSITION', status=409)
        need(authz, d, 'publish')
        if not (note or '').strip():
            raise DomainError('Record why the document is withdrawn', field_errors={'note': ['Required']})
        d.status, d.release_to_contractor = 'withdrawn', False
    elif action == 'release':
        if d.status != 'published':
            raise DomainError('Publish before releasing to the contractor', code='INVALID_TRANSITION', status=409)
        need(authz, d, 'publish')
        d.release_to_contractor = bool(release)
    else:
        raise DomainError('Unknown document action', code='INVALID_TRANSITION', status=409)
    stamp(d, user, action, note)
    return d
