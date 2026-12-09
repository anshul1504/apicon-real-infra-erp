"""SL-01–07 client billing services.

Lock order for every writer: project → agreement → order / bill → measurements / certificates / receipts.
Server totals and rounding (2 dp half-up) are authoritative; abstracts and packets are frozen snapshots of them.
"""
import hashlib
import json
import re
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Sum, Q
from django.utils import timezone

from core.models import Project
from core.services import DomainError, Forbidden, audit, bump, business_date, check_version, emit, next_document_no
from files.models import FileObject
from workflow import engine
from projects.models import ClientAgreement, BillOfQuantities, ContractTerms, ContractAdvance, AdvanceRecovery, LdEntry, PriceVariationClaim
from .models import (SalesOrder, SalesOrderLine, ClientMeasurement, RaBill, RaBillLine, ClientBillAllocation, BillSubmission, ClientCertificate,
                     CertificateLine, WithheldItem, ClientReceipt, ReceiptAllocation, ReceiptReversal, ReceivableEvent, BILLING_MODELS,
                     DEDUCTIONS, DEDUCTION_CODES, RECEIPT_MODES)

Z = Decimal('0')
EDITABLE = ('draft', 'returned', 'rejected')
LIVE_BILL = ('draft', 'returned', 'in_review', 'approved', 'submitted', 'certified', 'part_certified')
SUBMITTED_BILL = ('submitted', 'certified', 'part_certified')
LABELS = {c: l for c, l, _ in DEDUCTIONS}
PCT_DEDUCTIONS = ['retention', 'security_deposit', 'income_tax_tds', 'gst_tds', 'labour_cess']
MANUAL_DEDUCTIONS = ['liquidated_damages', 'other']
DEFAULT_RATES = {'retention': '5', 'security_deposit': '0', 'income_tax_tds': '2', 'gst_tds': '2', 'labour_cess': '1'}
BIG = Decimal('10000000000000000')


def r2(v): return Decimal(v or 0).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
def r3(v): return Decimal(v or 0).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)
def s(v): return f'{Decimal(v).normalize():f}' if v is not None else None
def key_of(v): return re.sub(r'[^A-Z0-9]', '', str(v).upper())
def who(u): return (u.get_full_name() or u.username) if u else None


def need(authz, obj, action):
    if not authz.can(obj.RESOURCE, action, obj).allowed:
        raise Forbidden('Not permitted for this record')


def lock_agreement(agreement):
    p = Project.objects.select_for_update().get(pk=agreement.project_id)
    if p.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    a = ClientAgreement.objects.select_for_update().get(pk=agreement.pk)
    if a.status != 'approved':
        raise DomainError('Approve the signed client agreement first', code='NO_AGREEMENT', status=409)
    return a


def stamp(obj, user, action, note='', data=None):
    obj.save()
    bump(obj, user)
    audit(f'{obj.RESOURCE}.{action}', obj, actor=user, reason=note, data=data or {})
    emit(f'{obj.RESOURCE}.{action}', f'{obj.RESOURCE}:{obj.pk}:{obj.version}:{action}', {'id': str(obj.pk), 'projectId': str(obj.project_id)})
    return obj


def flow(user, authz, obj, action, note='', on_submit=None, on_approve=None, on_close=None):
    """Maker → checker through the engine (no amount ceilings: client bills exceed site approval limits by design)."""
    if action == 'submit' and obj.status in EDITABLE:
        need(authz, obj, 'submit')
        if on_submit: on_submit(obj)
        engine.submit(obj, user)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not (note or '').strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            obj.status = 'approved'
            if on_approve: on_approve(obj)
        elif outcome in ('returned', 'rejected'):
            obj.status = outcome
            if on_close: on_close(obj, outcome)
    elif action == 'cancel' and obj.status in EDITABLE:
        need(authz, obj, 'edit_draft')
        if obj.created_by_id != user.pk: raise Forbidden('Only the maker can cancel this draft')
        if not (note or '').strip(): raise DomainError('Record the cancellation reason', field_errors={'note': ['Required']})
        engine.cancel(obj)
        obj.status = 'cancelled'
        if on_close: on_close(obj, 'cancelled')
    else:
        raise DomainError(f'Cannot {action} a {obj.status.replace("_", " ")} record', code='INVALID_TRANSITION', status=409)
    return stamp(obj, user, action, note)


def transitions(obj, authz, user):
    out = []
    if obj.status in EDITABLE and obj.created_by_id == user.pk and authz.can(obj.RESOURCE, 'submit', obj).allowed:
        out += ['submit', 'cancel']
    if obj.status == 'in_review' and engine.eligible_task(obj, user, authz)[0]:
        out += ['approve', 'return', 'reject']
    return out


def proof_files(obj):
    return list(FileObject.objects.filter(org_id=obj.org_id, owner_type=obj._meta.label_lower, owner_id=obj.pk, status='complete', is_removed=False, is_current=True).order_by('created_at', 'id'))


def require_proof(obj, what):
    if not proof_files(obj):
        raise DomainError(f'Upload the {what} before submission', code='PROOF_REQUIRED', status=409)


def frozen(files):
    return [{'fileId': str(f.pk), 'filename': f.filename, 'revision': f.revision, 'checksum': f.checksum_sha256} for f in files]


def digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, cls=DjangoJSONEncoder).encode()).hexdigest()


def current_order(agreement):
    return SalesOrder.objects.filter(agreement=agreement, status='approved').first()


def agreement_terms(agreement):
    return ContractTerms.objects.filter(project_id=agreement.project_id, status='approved').first()


# ---- SL-01 sales order ----------------------------------------------------------------------------------------------
def _order_lines(order, agreement, rows):
    order.lines.all().delete()
    if order.billing_model not in BILLING_MODELS:
        raise DomainError('Choose item-rate (BOQ) or milestone billing', field_errors={'billingModel': ['Invalid']})
    out = []
    if order.billing_model == 'item_rate' and not rows:
        boq = BillOfQuantities.objects.filter(agreement=agreement, status='approved').first()
        if not boq:
            raise DomainError('Approve the client BOQ first, or enter order lines', code='NO_APPROVED_BOQ', status=409)
        order.boq = boq
        for i, ln in enumerate(boq.lines.select_related('work__uom').order_by('code_key')):
            out.append(SalesOrderLine(order=order, key=ln.code_key, code=ln.code, description=ln.description, uom=ln.work.uom.code, qty=ln.qty,
                                      rate=ln.rate, amount=ln.amount, group=(ln.snapshot or {}).get('category', {}).get('name', '') if isinstance(ln.snapshot, dict) else '',
                                      boq_line=ln, seq=i))
    else:
        if not rows:
            raise DomainError('Enter at least one order line or milestone', field_errors={'lines': ['Required']})
        codes = set()
        weight = Z
        for i, row in enumerate(rows):
            code = str(row.get('code', '')).strip()
            k = key_of(code)
            if not k or k in codes:
                raise DomainError('Every line needs a unique code', field_errors={'lines': [f'Row {i + 1}: duplicate or blank code']})
            codes.add(k)
            desc = str(row.get('description', '')).strip()
            if not desc:
                raise DomainError('Describe every line', field_errors={'lines': [f'Row {i + 1}: description required']})
            if order.billing_model == 'milestone':
                pct = Decimal(str(row.get('weightPct', '0')))
                if not pct.is_finite() or pct <= 0 or pct > 100:
                    raise DomainError('Milestone weight must be between 0 and 100 %', field_errors={'lines': [f'Row {i + 1}: weight']})
                weight += pct
                amount = r2(agreement.contract_value * pct / 100)
                out.append(SalesOrderLine(order=order, key=k, code=code, description=desc, uom='%', qty=Decimal('100'), rate=amount / 100,
                                          amount=amount, group=str(row.get('group', '')).strip()[:120] or 'Milestones', seq=i))
            else:
                qty, rate = Decimal(str(row.get('qty', '0'))), Decimal(str(row.get('rate', '0')))
                uom = str(row.get('uom', '')).strip()
                if not qty.is_finite() or not rate.is_finite() or qty <= 0 or rate < 0 or not uom:
                    raise DomainError('Quantity must be positive, rate non-negative and unit given', field_errors={'lines': [f'Row {i + 1}: quantity / rate / unit']})
                amount = r2(qty * rate)
                if abs(amount) >= BIG: raise DomainError('Line value exceeds supported precision')
                out.append(SalesOrderLine(order=order, key=k, code=code, description=desc, uom=uom[:20], qty=r3(qty), rate=rate, amount=amount,
                                          group=str(row.get('group', '')).strip()[:120], seq=i))
        if order.billing_model == 'milestone' and weight != 100:
            raise DomainError(f'Milestone weights must total 100 % (now {s(weight)} %)', code='MILESTONE_WEIGHT', field_errors={'lines': ['Weights must total 100']})
    SalesOrderLine.objects.bulk_create(out)
    order.total = r2(sum((l.amount for l in out), Z))
    return out


def _order_rates(order, rates):
    merged = {**DEFAULT_RATES, **(order.deduction_rates or {}), **{k: str(v) for k, v in (rates or {}).items()}}
    clean = {}
    for k in PCT_DEDUCTIONS:
        v = Decimal(str(merged.get(k, '0')))
        if not v.is_finite() or v < 0 or v > 20:
            raise DomainError('Deduction rates must be between 0 and 20 %', field_errors={'deductionRates': [k]})
        clean[k] = s(v)
    order.deduction_rates = clean


def _billed_by_line(agreement, exclude_bill=None):
    """Net billed quantity per order line across live, submitted-or-later bill revisions (withheld portions excluded)."""
    out = {}
    lines = RaBillLine.objects.filter(bill__agreement=agreement, bill__status__in=LIVE_BILL)
    if exclude_bill: lines = lines.exclude(bill=exclude_bill)
    for row in lines.values('line_key').annotate(q=Sum('current_qty'), r=Sum('reclaimed_qty')):
        out[row['line_key']] = (row['q'] or Z) + (row['r'] or Z)
    for row in WithheldItem.objects.filter(agreement=agreement).exclude(status='superseded').values('line_key').annotate(q=Sum('qty')):
        out[row['line_key']] = out.get(row['line_key'], Z) - (row['q'] or Z)
    return out


def _measured_by_line(agreement, statuses=('approved',), exclude=None):
    qs = ClientMeasurement.objects.filter(agreement=agreement, status__in=statuses)
    if exclude: qs = qs.exclude(pk=exclude.pk)
    return {r['line_key']: r['q'] or Z for r in qs.values('line_key').annotate(q=Sum('qty'))}


def _check_revision(order):
    """A revision may change rates for future billing but cannot drop below quantities already measured or billed."""
    measured = _measured_by_line(order.agreement, ('in_review', 'approved'))
    billed = _billed_by_line(order.agreement)
    lines = {l.key: l for l in order.lines.all()}
    for k, q in {**measured, **billed}.items():
        need_q = max(measured.get(k, Z), billed.get(k, Z))
        if need_q > 0 and (k not in lines or lines[k].qty < need_q):
            raise DomainError(f'Line {k} already has {s(need_q)} measured / billed; a revision cannot remove or reduce it below that',
                              code='REVISION_BELOW_BILLED', status=409)


@transaction.atomic
def order_create(user, authz, agreement, data, rows):
    a = lock_agreement(agreement)
    if SalesOrder.objects.filter(agreement=a).exclude(status__in=['cancelled', 'rejected']).exists():
        raise DomainError('This agreement already has a sales order; revise the approved order instead', code='ORDER_EXISTS', status=409)
    profile = getattr(a.project, 'profile', None)
    terms = agreement_terms(a)
    o = SalesOrder(org=a.org, entity=a.entity, project=a.project, agreement=a, created_by=user, updated_by=user,
                   billing_model=data.get('billing_model', 'item_rate'), client_name=(data.get('client_name') or a.tender.authority).strip()[:200],
                   client_division=(data.get('client_division') or (profile.client_division if profile else '')).strip()[:200],
                   client_gstin=data.get('client_gstin', '').strip().upper(), contract_ref=(data.get('contract_ref') or a.agreement_no).strip(),
                   order_date=data.get('order_date') or business_date(), gst_pct=data.get('gst_pct', Decimal('18')),
                   payment_terms_days=data.get('payment_terms_days', 30), terms=data.get('terms', ''),
                   deduction_rates={**DEFAULT_RATES, **({'retention': s(terms.retention_pct)} if terms else {})})
    need(authz, o, 'create_draft')
    _validate_order(o)
    _order_rates(o, data.get('deduction_rates'))
    o.document_no = next_document_no(a.entity, o.DOC_TYPE)
    o.save()
    _order_lines(o, a, rows)
    return stamp(o, user, 'create')


def _validate_order(o):
    if o.gst_pct < 0 or o.gst_pct > 28: raise DomainError('GST rate must be between 0 and 28 %', field_errors={'gstPct': ['Invalid']})
    if o.order_date > business_date(): raise DomainError('Order date cannot be in the future', field_errors={'orderDate': ['Future date']})
    if o.client_gstin and not re.fullmatch(r'\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]', o.client_gstin):
        raise DomainError('Enter a valid 15-character GSTIN', field_errors={'clientGstin': ['Invalid GSTIN']})
    if not o.client_name or not o.contract_ref: raise DomainError('Client and contract reference are required')
    if o.payment_terms_days > 365: raise DomainError('Payment terms cannot exceed 365 days')


@transaction.atomic
def order_update(user, authz, order, version, data, rows=None):
    lock_agreement(order.agreement)
    o = SalesOrder.objects.select_for_update().get(pk=order.pk)
    check_version(o, version)
    need(authz, o, 'edit_draft')
    if o.status not in EDITABLE or o.created_by_id != user.pk:
        raise DomainError('Only the maker can edit an unsubmitted order', code='NOT_EDITABLE', status=409)
    for f in ['client_name', 'client_division', 'client_gstin', 'contract_ref', 'order_date', 'gst_pct', 'payment_terms_days', 'terms', 'revision_reason']:
        if f in data: setattr(o, f, data[f].strip() if isinstance(data[f], str) else data[f])
    if o.client_gstin: o.client_gstin = o.client_gstin.upper()
    _validate_order(o)
    _order_rates(o, data.get('deduction_rates'))
    if rows is not None or 'billing_model' in data:
        o.billing_model = data.get('billing_model', o.billing_model)
        if o.revision and o.billing_model != o.supersedes.billing_model:
            raise DomainError('A revision keeps the billing model of the original order', code='BILLING_MODEL_FIXED', status=409)
        _order_lines(o, o.agreement, rows or [])
    return stamp(o, user, 'update')


@transaction.atomic
def order_revise(user, authz, order, reason):
    a = lock_agreement(order.agreement)
    o = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if o.status != 'approved': raise DomainError('Revise only the approved order', code='INVALID_TRANSITION', status=409)
    if not reason.strip(): raise DomainError('Record the revision reason (variation order / deviation / rate revision)', field_errors={'reason': ['Required']})
    if SalesOrder.objects.filter(agreement=a, status__in=EDITABLE + ('in_review',)).exists():
        raise DomainError('A revision is already open', code='OPEN_REVISION', status=409)
    n = SalesOrder(org=o.org, entity=o.entity, project=o.project, agreement=a, created_by=user, updated_by=user, supersedes=o, revision=o.revision + 1,
                   revision_reason=reason.strip()[:1000], billing_model=o.billing_model, boq=o.boq, client_name=o.client_name, client_division=o.client_division,
                   client_gstin=o.client_gstin, contract_ref=o.contract_ref, order_date=business_date(), gst_pct=o.gst_pct,
                   payment_terms_days=o.payment_terms_days, deduction_rates=o.deduction_rates, terms=o.terms, total=o.total, document_no=o.document_no)
    need(authz, n, 'create_draft')
    n.save()
    SalesOrderLine.objects.bulk_create([SalesOrderLine(order=n, key=l.key, code=l.code, description=l.description, uom=l.uom, qty=l.qty, rate=l.rate,
                                                       amount=l.amount, group=l.group, boq_line=l.boq_line, seq=l.seq) for l in o.lines.all()])
    return stamp(n, user, 'revise', reason)


@transaction.atomic
def order_transition(user, authz, order, version, action, note=''):
    lock_agreement(order.agreement)
    o = SalesOrder.objects.select_for_update().get(pk=order.pk)
    check_version(o, version)

    def submit(x):
        if x.created_by_id != user.pk: raise Forbidden('Only the maker can submit')
        if not x.lines.exists(): raise DomainError('Add order lines before submission')
        if x.revision:
            if not x.revision_reason.strip(): raise DomainError('Record the revision reason')
            _check_revision(x)

    def approve(x):
        if x.revision:
            _check_revision(x)
            old = SalesOrder.objects.select_for_update().get(pk=x.supersedes_id)
            old.status = 'superseded'
            stamp(old, user, 'superseded', f'Superseded by revision {x.revision}')
        x.approved_at = timezone.now()

    return flow(user, authz, o, action, note, on_submit=submit, on_approve=approve)


# ---- joint measurement (verified billable work) ---------------------------------------------------------------------
def _rows_qty(rows):
    total = Z
    clean = []
    for i, r in enumerate(rows or []):
        desc = str(r.get('description', '')).strip()
        dims = []
        for f in ('nos', 'length', 'breadth', 'depth'):
            v = r.get(f)
            if v in (None, ''): continue
            v = Decimal(str(v))
            if not v.is_finite() or v <= 0: raise DomainError(f'Measurement row {i + 1}: {f} must be positive')
            dims.append(v)
        if not desc or not dims: raise DomainError(f'Measurement row {i + 1}: description and at least one dimension are required')
        q = Decimal('1')
        for v in dims: q *= v
        q = r3(q)
        total += q
        clean.append({'description': desc[:300], **{f: s(Decimal(str(r[f]))) for f in ('nos', 'length', 'breadth', 'depth') if r.get(f) not in (None, '')}, 'qty': s(q)})
    return clean, r3(total)


def _check_measure(m, order):
    line = order.lines.filter(key=m.line_key).first()
    if not line: raise DomainError('Choose a line of the approved sales order', field_errors={'lineKey': ['Not on the order']})
    if m.measured_on > business_date() or m.measured_on < m.agreement.commencement_date:
        raise DomainError('Measurement date must be between commencement and today', field_errors={'measuredOn': ['Out of range']})
    if not m.location.strip() or not m.joint_ref.strip():
        raise DomainError('Location and joint measurement / IE reference are required')
    if m.qty <= 0: raise DomainError('Measured quantity must be positive', field_errors={'qty': ['Must be positive']})
    done = _measured_by_line(m.agreement, ('in_review', 'approved'), exclude=m).get(m.line_key, Z)
    if done + m.qty > line.qty:
        raise DomainError(f'Cumulative measured {s(done + m.qty)} {line.uom} exceeds the ordered {s(line.qty)}; approve an order revision (deviation) first',
                          code='EXCESS_OVER_ORDER', status=409)
    m.line_snapshot = {'code': line.code, 'description': line.description, 'uom': line.uom, 'orderedQty': s(line.qty), 'orderRevision': order.revision}
    return line


@transaction.atomic
def measure_create(user, authz, agreement, data):
    a = lock_agreement(agreement)
    order = current_order(a)
    if not order: raise DomainError('Approve the sales order first', code='NO_SALES_ORDER', status=409)
    rows, qty = _rows_qty(data.get('rows'))
    m = ClientMeasurement(org=a.org, entity=a.entity, project=a.project, site=data.get('site'), agreement=a, created_by=user, updated_by=user,
                          line_key=key_of(data['line_key']), measured_on=data['measured_on'], location=data.get('location', ''), chainage=data.get('chainage', ''),
                          rows=rows, qty=qty if rows else r3(data.get('qty') or 0), joint_ref=data.get('joint_ref', ''), client_witness=data.get('client_witness', ''),
                          remarks=data.get('remarks', ''))
    need(authz, m, 'create_draft')
    if m.site_id and m.site.project_id != a.project_id: raise DomainError('Site must belong to the project')
    _check_measure(m, order)
    m.document_no = next_document_no(a.entity, m.DOC_TYPE)
    m.save()
    return stamp(m, user, 'create')


@transaction.atomic
def measure_update(user, authz, m, version, data):
    a = lock_agreement(m.agreement)
    m = ClientMeasurement.objects.select_for_update().get(pk=m.pk)
    check_version(m, version)
    need(authz, m, 'edit_draft')
    if m.status not in EDITABLE or m.created_by_id != user.pk: raise DomainError('Only the maker can edit an unsubmitted measurement', code='NOT_EDITABLE', status=409)
    for f in ['measured_on', 'location', 'chainage', 'joint_ref', 'client_witness', 'remarks']:
        if f in data: setattr(m, f, data[f])
    if 'line_key' in data: m.line_key = key_of(data['line_key'])
    if 'rows' in data:
        rows, qty = _rows_qty(data['rows'])
        m.rows = rows
        if rows: m.qty = qty
    if 'qty' in data and not m.rows: m.qty = r3(data['qty'])
    order = current_order(a)
    if not order: raise DomainError('Approve the sales order first', code='NO_SALES_ORDER', status=409)
    _check_measure(m, order)
    return stamp(m, user, 'update')


@transaction.atomic
def measure_transition(user, authz, m, version, action, note=''):
    a = lock_agreement(m.agreement)
    m = ClientMeasurement.objects.select_for_update().get(pk=m.pk)
    check_version(m, version)
    order = current_order(a)

    def submit(x):
        if x.created_by_id != user.pk: raise Forbidden('Only the maker can submit')
        if not order: raise DomainError('Approve the sales order first', code='NO_SALES_ORDER', status=409)
        _check_measure(x, order)

    def approve(x):
        if not order: raise DomainError('Approve the sales order first', code='NO_SALES_ORDER', status=409)
        _check_measure(x, order)
        x.verified_at = timezone.now()
        x.verified_by = user

    return flow(user, authz, m, action, note, on_submit=submit, on_approve=approve)


# ---- SL-02 running bill ---------------------------------------------------------------------------------------------
def _release(bill):
    bill.allocations.filter(active=True).update(active=False)
    WithheldItem.objects.filter(reclaimed_by=bill, status='open').update(reclaimed_by=None)


def _allocate(bill, measurement_ids, withheld_ids):
    ids = [str(i) for i in measurement_ids or []]
    wids = [str(i) for i in withheld_ids or []]
    if len(ids) != len(set(ids)) or len(wids) != len(set(wids)):
        raise DomainError('A measurement or withheld item is repeated', code='DUPLICATE_ALLOCATION', status=409)
    if not ids and not wids:
        raise DomainError('Select verified joint measurements or withheld items to bill', field_errors={'measurementIds': ['Required']})
    ms = {str(m.pk): m for m in ClientMeasurement.objects.select_for_update().filter(pk__in=ids, agreement=bill.agreement, status='approved').order_by('pk')}
    if len(ms) != len(ids):
        raise DomainError('Every selected measurement must be a verified joint measurement of this agreement', code='MEASUREMENT_NOT_VERIFIED', status=409)
    if ClientBillAllocation.objects.filter(measurement_id__in=ids, active=True).exclude(bill=bill).exists():
        raise DomainError('A selected measurement is already billed in another running bill', code='ALREADY_BILLED', status=409)
    ws = {str(w.pk): w for w in WithheldItem.objects.select_for_update().filter(pk__in=wids, agreement=bill.agreement, status='open').order_by('pk')}
    if len(ws) != len(wids) or any(w.reclaimed_by_id and w.reclaimed_by_id != bill.pk for w in ws.values()):
        raise DomainError('A withheld item is closed or already reclaimed in another bill', code='ALREADY_BILLED', status=409)
    if any(m.measured_on > bill.bill_date for m in ms.values()):
        raise DomainError('Bill date cannot precede the measured work', code='BILL_BEFORE_WORK', status=409)
    ClientBillAllocation.objects.filter(bill=bill, active=True).exclude(measurement_id__in=ids).update(active=False)
    have = set(str(x) for x in ClientBillAllocation.objects.filter(bill=bill, active=True).values_list('measurement_id', flat=True))
    for mid, m in ms.items():
        if mid not in have: ClientBillAllocation.objects.create(bill=bill, measurement=m, qty=m.qty)
    WithheldItem.objects.filter(reclaimed_by=bill, status='open').exclude(pk__in=wids).update(reclaimed_by=None)
    WithheldItem.objects.filter(pk__in=wids).update(reclaimed_by=bill)
    return list(ms.values()), list(ws.values())


def _advance_plan(bill, cumulative_gross):
    from projects.contract_admin import expected_recovery
    out = []
    for adv in ContractAdvance.objects.filter(project_id=bill.project_id, status='approved').order_by('received_on', 'pk'):
        recovered = adv.recoveries.aggregate(p=Sum('principal'))['p'] or Z
        pending = Z
        for other in RaBill.objects.filter(agreement=bill.agreement, status__in=('draft', 'returned', 'in_review', 'approved', 'submitted')).exclude(pk=bill.pk):
            pending += sum((Decimal(d['amount']) for d in other.deductions if d.get('advanceId') == str(adv.pk)), Z)
        expected = expected_recovery(adv, bill.agreement.contract_value, cumulative_gross)
        amount = r2(max(Z, min(expected - recovered - pending, adv.amount - recovered - pending)))
        if amount > 0:
            code = 'mobilisation_advance' if adv.kind == 'mobilisation' else 'machinery_advance'
            out.append({'code': code, 'label': f'{LABELS[code]} · {adv.document_no}', 'basis': 'schedule', 'rate': None, 'amount': s(amount),
                        'advanceId': str(adv.pk), 'reason': f'Expected cumulative ₹{s(expected)} at work value ₹{s(cumulative_gross)}; recovered ₹{s(recovered)}'})
    return out


def _deductions(order, taxable, gross, plan, extras):
    rates = order.deduction_rates or {}
    out = []
    for code in PCT_DEDUCTIONS:
        rate = Decimal(rates.get(code, '0'))
        base = gross if code == 'labour_cess' else taxable
        amount = r2(base * rate / 100)
        if amount > 0:
            out.append({'code': code, 'label': LABELS[code], 'basis': 'pct', 'rate': s(rate), 'base': s(base), 'amount': s(amount), 'reason': ''})
    out += plan
    for e in extras or []:
        code, amount, reason = e.get('code'), Decimal(str(e.get('amount', '0'))), str(e.get('reason', '')).strip()
        if code not in MANUAL_DEDUCTIONS or not amount.is_finite() or amount <= 0 or not reason:
            raise DomainError('Each additional deduction needs LD / other, a positive amount and a reason', field_errors={'extraDeductions': ['Invalid']})
        out.append({'code': code, 'label': LABELS[code], 'basis': 'amount', 'rate': None, 'amount': s(r2(amount)), 'reason': reason[:500]})
    return out


def build(bill, measurement_ids=None, withheld_ids=None, pv_claim_ids=None, rebuild_allocations=True):
    a = bill.agreement
    order = bill.order
    if rebuild_allocations:
        ms, ws = _allocate(bill, measurement_ids, withheld_ids)
    else:
        ms = [x.measurement for x in bill.allocations.filter(active=True).select_related('measurement')]
        ws = list(WithheldItem.objects.filter(reclaimed_by=bill, status='open'))
    billed = _billed_by_line(a, exclude_bill=bill)
    prior_amounts = {}
    for row in RaBillLine.objects.filter(bill__agreement=a, bill__status__in=LIVE_BILL).exclude(bill=bill).values('line_key').annotate(v=Sum('current_amount')):
        prior_amounts[row['line_key']] = row['v'] or Z
    for row in WithheldItem.objects.filter(agreement=a).exclude(status='superseded').values('line_key').annotate(v=Sum('amount')):
        prior_amounts[row['line_key']] = prior_amounts.get(row['line_key'], Z) - (row['v'] or Z)
    per_line = {}
    for m in ms:
        per_line.setdefault(m.line_key, {'qty': Z, 'reclaim': Z, 'reclaimAmount': Z, 'sources': []})
        per_line[m.line_key]['qty'] += m.qty
        per_line[m.line_key]['sources'].append({'measurementId': str(m.pk), 'documentNo': m.document_no, 'qty': s(m.qty), 'measuredOn': str(m.measured_on),
                                                'jointRef': m.joint_ref, 'location': m.location})
    for w in ws:
        per_line.setdefault(w.line_key, {'qty': Z, 'reclaim': Z, 'reclaimAmount': Z, 'sources': []})
        per_line[w.line_key]['reclaim'] += w.qty
        per_line[w.line_key]['reclaimAmount'] += w.amount
        per_line[w.line_key]['sources'].append({'withheldId': str(w.pk), 'certificateNo': w.certificate.document_no, 'qty': s(w.qty), 'reason': w.reason})
    bill.lines.all().delete()
    rows = []
    for ln in order.lines.all():
        cur = per_line.get(ln.key)
        prior_q = billed.get(ln.key, Z)
        if not cur and prior_q == 0: continue
        cur = cur or {'qty': Z, 'reclaim': Z, 'reclaimAmount': Z, 'sources': []}
        cum = prior_q + cur['qty'] + cur['reclaim']
        if cum > ln.qty:
            raise DomainError(f'Line {ln.code}: cumulative billed {s(cum)} exceeds the ordered {s(ln.qty)} {ln.uom}', code='EXCESS_OVER_ORDER', status=409)
        prior_v = r2(prior_amounts.get(ln.key, Z))
        cur_v = r2(cur['qty'] * ln.rate) + r2(cur['reclaimAmount'])
        rows.append(RaBillLine(bill=bill, line_key=ln.key, code=ln.code, description=ln.description, uom=ln.uom, group=ln.group or 'General', rate=ln.rate,
                               rate_order_revision=order.revision, ordered_qty=ln.qty, prior_qty=prior_q, current_qty=cur['qty'], reclaimed_qty=cur['reclaim'],
                               cumulative_qty=cum, prior_amount=prior_v, current_amount=cur_v, cumulative_amount=prior_v + cur_v, sources=cur['sources'], seq=ln.seq))
    unknown = set(per_line) - {l.key for l in order.lines.all()}
    if unknown: raise DomainError('A selected measurement is for a line no longer on the approved order', code='LINE_NOT_ON_ORDER', status=409)
    RaBillLine.objects.bulk_create(rows)
    bill.gross = r2(sum((r.current_amount for r in rows), Z))
    bill.prior_gross = r2(sum((r.prior_amount for r in rows), Z))
    bill.cumulative_gross = bill.prior_gross + bill.gross
    if bill.gross <= 0: raise DomainError('This bill has no billable value', code='EMPTY_BILL', status=409)
    # Price variation: approved index-based claims of this project not carried by another live bill.
    if pv_claim_ids is not None:
        pv = list(PriceVariationClaim.objects.filter(pk__in=pv_claim_ids, project_id=bill.project_id, status='approved'))
        if len(pv) != len(set(map(str, pv_claim_ids))): raise DomainError('Select approved price variation claims of this project', code='PV_NOT_APPROVED', status=409)
        used = {c for b in RaBill.objects.filter(agreement=a, status__in=LIVE_BILL).exclude(pk=bill.pk) for c in b.pv_claims}
        if any(str(c.pk) in used for c in pv): raise DomainError('A price variation claim is already billed', code='PV_ALREADY_BILLED', status=409)
        bill.pv_claims = [str(c.pk) for c in pv]
    bill.pv_amount = r2(sum((c.amount for c in PriceVariationClaim.objects.filter(pk__in=bill.pv_claims)), Z))
    bill.taxable = bill.gross + bill.pv_amount
    bill.gst_pct = order.gst_pct
    bill.gst_amount = r2(bill.taxable * order.gst_pct / 100)
    bill.invoice_total = bill.taxable + bill.gst_amount
    plan = _advance_plan(bill, bill.cumulative_gross)
    bill.deductions = _deductions(order, bill.taxable, bill.gross, plan, bill.extra_deductions)
    bill.deduction_total = r2(sum((Decimal(d['amount']) for d in bill.deductions), Z))
    bill.net_receivable = bill.invoice_total - bill.deduction_total
    if bill.net_receivable < 0: raise DomainError('Deductions exceed the bill value', code='DEDUCTION_EXCESS', status=409)
    if any(abs(v) >= BIG for v in [bill.gross, bill.invoice_total, bill.cumulative_gross]): raise DomainError('Bill value exceeds supported precision')
    return bill


def abstract(bill):
    """SL-03 grouped cumulative / prior / current roll-up computed from the same server line values as the bill."""
    groups = {}
    for ln in bill.lines.all():
        g = groups.setdefault(ln.group or 'General', {'group': ln.group or 'General', 'lines': [], 'prior': Z, 'current': Z, 'cumulative': Z})
        g['lines'].append({'lineKey': ln.line_key, 'code': ln.code, 'description': ln.description, 'uom': ln.uom, 'rate': s(ln.rate), 'rateRevision': ln.rate_order_revision,
                           'orderedQty': s(ln.ordered_qty), 'priorQty': s(ln.prior_qty), 'currentQty': s(ln.current_qty), 'reclaimedQty': s(ln.reclaimed_qty),
                           'cumulativeQty': s(ln.cumulative_qty), 'priorAmount': s(ln.prior_amount), 'currentAmount': s(ln.current_amount),
                           'cumulativeAmount': s(ln.cumulative_amount), 'sources': ln.sources})
        g['prior'] += ln.prior_amount; g['current'] += ln.current_amount; g['cumulative'] += ln.cumulative_amount
    gs = [{**g, 'prior': s(g['prior']), 'current': s(g['current']), 'cumulative': s(g['cumulative'])} for g in groups.values()]
    current = sum((Decimal(g['current']) for g in gs), Z)
    if current != bill.gross: raise DomainError('Abstract total does not equal the bill total; rebuild the bill', code='ABSTRACT_MISMATCH', status=409)
    return {'billNo': bill.document_no, 'raNo': bill.ra_no, 'revision': bill.revision, 'billDate': str(bill.bill_date),
            'period': [str(bill.period_from) if bill.period_from else None, str(bill.period_to) if bill.period_to else None],
            'groups': gs, 'totals': {'prior': s(bill.prior_gross), 'current': s(bill.gross), 'cumulative': s(bill.cumulative_gross), 'priceVariation': s(bill.pv_amount),
                                     'taxable': s(bill.taxable), 'gstPct': s(bill.gst_pct), 'gst': s(bill.gst_amount), 'invoiceTotal': s(bill.invoice_total),
                                     'deductions': s(bill.deduction_total), 'netReceivable': s(bill.net_receivable)},
            'deductions': bill.deductions, 'rounding': 'Each line and tax amount rounded to ₹0.01 (half-up); totals are sums of rounded values.',
            'orderRevision': bill.order.revision, 'orderNo': bill.order.document_no}


def _check_bill(bill):
    if bill.bill_date > business_date() or bill.bill_date < bill.agreement.commencement_date:
        raise DomainError('Bill date must be between commencement and today', field_errors={'billDate': ['Out of range']})
    if bill.period_from and bill.period_to and bill.period_from > bill.period_to: raise DomainError('Billing period ends before it starts')
    if bill.period_to and bill.period_to > bill.bill_date: raise DomainError('Billing period cannot end after the bill date')
    if bill.kind not in ('ra', 'final'): raise DomainError('Choose RA or final bill')


@transaction.atomic
def bill_create(user, authz, agreement, data):
    a = lock_agreement(agreement)
    order = current_order(a)
    if not order: raise DomainError('Approve the sales order first', code='NO_SALES_ORDER', status=409)
    if RaBill.objects.filter(agreement=a, status__in=('draft', 'returned', 'in_review', 'approved')).exists():
        raise DomainError('Submit the current running bill to the client before starting the next one', code='OPEN_BILL_EXISTS', status=409)
    last = RaBill.objects.filter(agreement=a).exclude(status__in=['cancelled', 'rejected']).order_by('-ra_no').values_list('ra_no', flat=True).first() or 0
    b = RaBill(org=a.org, entity=a.entity, project=a.project, agreement=a, order=order, created_by=user, updated_by=user, ra_no=last + 1,
               kind=data.get('kind', 'ra'), bill_date=data['bill_date'], period_from=data.get('period_from'), period_to=data.get('period_to'),
               extra_deductions=data.get('extra_deductions', []), remarks=data.get('remarks', ''))
    need(authz, b, 'create_draft')
    _check_bill(b)
    b.document_no = next_document_no(a.entity, b.DOC_TYPE)
    b.save()
    build(b, data.get('measurement_ids'), data.get('withheld_ids'), data.get('pv_claim_ids', []))
    return stamp(b, user, 'create')


@transaction.atomic
def bill_update(user, authz, bill, version, data):
    a = lock_agreement(bill.agreement)
    b = RaBill.objects.select_for_update().get(pk=bill.pk)
    check_version(b, version)
    need(authz, b, 'edit_draft')
    if b.status not in EDITABLE or b.created_by_id != user.pk: raise DomainError('Only the maker can edit an unsubmitted bill', code='NOT_EDITABLE', status=409)
    for f in ['bill_date', 'period_from', 'period_to', 'kind', 'extra_deductions', 'remarks']:
        if f in data: setattr(b, f, data[f])
    order = current_order(a)
    if order and order.pk != b.order_id: b.order = order  # draft bills adopt the latest approved rates; issued bills keep theirs
    _check_bill(b)
    if b.status == 'rejected': b.status = 'draft'
    mids = data.get('measurement_ids', [str(x) for x in b.allocations.filter(active=True).values_list('measurement_id', flat=True)])
    wids = data.get('withheld_ids', [str(x) for x in WithheldItem.objects.filter(reclaimed_by=b, status='open').values_list('pk', flat=True)])
    build(b, mids, wids, data.get('pv_claim_ids', b.pv_claims))
    return stamp(b, user, 'update')


@transaction.atomic
def bill_transition(user, authz, bill, version, action, note=''):
    lock_agreement(bill.agreement)
    b = RaBill.objects.select_for_update().get(pk=bill.pk)
    check_version(b, version)

    def submit(x):
        if x.created_by_id != user.pk: raise Forbidden('Only the maker can submit')
        _check_bill(x)
        if x.allocations.filter(active=True).exclude(measurement__status='approved').exists():
            raise DomainError('Every billed measurement must remain verified', code='MEASUREMENT_NOT_VERIFIED', status=409)
        build(x, rebuild_allocations=False)
        abstract(x)

    def approve(x):
        snap = abstract(x)
        x.abstract_snapshot = snap
        x.abstract_hash = digest(snap)
        x.approved_at = timezone.now()

    def close(x, outcome):
        if outcome in ('rejected', 'cancelled'): _release(x)

    return flow(user, authz, b, action, note, on_submit=submit, on_approve=approve, on_close=close)


# ---- SL-04 submission, acknowledgement and client return ------------------------------------------------------------
def packet_of(bill, sub_data):
    return {'bill': {'id': str(bill.pk), 'documentNo': bill.document_no, 'raNo': bill.ra_no, 'revision': bill.revision, 'kind': bill.kind,
                     'billDate': str(bill.bill_date), 'version': bill.version, 'abstractHash': bill.abstract_hash},
            'order': {'documentNo': bill.order.document_no, 'revision': bill.order.revision, 'client': bill.order.client_name,
                      'division': bill.order.client_division, 'gstin': bill.order.client_gstin, 'contractRef': bill.order.contract_ref},
            'agreement': {'agreementNo': bill.agreement.agreement_no, 'loaNo': bill.agreement.loa_no},
            'abstract': bill.abstract_snapshot, 'submission': sub_data, 'attachments': frozen(proof_files(bill))}


@transaction.atomic
def dispatch(user, authz, bill, version, data):
    lock_agreement(bill.agreement)
    b = RaBill.objects.select_for_update().get(pk=bill.pk)
    check_version(b, version)
    need(authz, b, 'dispatch')
    if b.status != 'approved': raise DomainError('Only an approved bill revision is submitted to the client', code='INVALID_TRANSITION', status=409)
    if BillSubmission.objects.filter(bill=b).exists(): raise DomainError('This revision is already submitted', code='ALREADY_SUBMITTED', status=409)
    on = data['submitted_on']
    if on > business_date() or on < b.bill_date: raise DomainError('Submission date must be between the bill date and today', field_errors={'submittedOn': ['Out of range']})
    for f in ('recipient', 'recipient_office', 'letter_ref'):
        if not str(data.get(f, '')).strip(): raise DomainError('Recipient, office and forwarding letter reference are required', field_errors={f: ['Required']})
    sub = {'submittedOn': str(on), 'recipient': data['recipient'].strip(), 'office': data['recipient_office'].strip(), 'letterRef': data['letter_ref'].strip(),
           'mode': data.get('mode', 'hand_delivery')}
    packet = packet_of(b, sub)
    x = BillSubmission.objects.create(org=b.org, entity=b.entity, project=b.project, bill=b, document_no=next_document_no(b.entity, 'BSB', on),
                                      submitted_on=on, recipient=sub['recipient'][:200], recipient_office=sub['office'][:300], letter_ref=sub['letterRef'][:200],
                                      mode=sub['mode'][:40], packet=packet, packet_hash=digest(packet), evidence=packet['attachments'], created_by=user,
                                      history=[{'action': 'submitted', 'at': timezone.now().isoformat(), 'actor': who(user), 'on': str(on)}])
    b.status = 'submitted'
    stamp(b, user, 'dispatch', f'Submitted to {x.recipient} vide {x.letter_ref}', {'submissionId': str(x.pk), 'packetHash': x.packet_hash})
    return x


@transaction.atomic
def acknowledge(user, authz, sub, version, on, ref):
    lock_agreement(sub.bill.agreement)
    x = BillSubmission.objects.select_for_update().get(pk=sub.pk)
    need(authz, x.bill, 'dispatch')
    check_version(x, version)
    if x.status != 'submitted' or x.acknowledged_on: raise DomainError('Acknowledgement is already recorded', code='INVALID_TRANSITION', status=409)
    if on > business_date() or on < x.submitted_on or not ref.strip(): raise DomainError('Record a receipt reference dated on / after submission')
    x.acknowledged_on, x.ack_ref, x.status, x.version = on, ref.strip()[:200], 'acknowledged', x.version + 1
    x.history = [*x.history, {'action': 'acknowledged', 'at': timezone.now().isoformat(), 'actor': who(user), 'on': str(on), 'ref': x.ack_ref}]
    x.save()
    audit('ra_bill.acknowledged', x.bill, actor=user, data={'submissionId': str(x.pk), 'ref': x.ack_ref})
    return x


@transaction.atomic
def client_return(user, authz, sub, version, on, reason, ref=''):
    """A returned bill keeps its submission packet and creates the next draft revision carrying the same allocations."""
    lock_agreement(sub.bill.agreement)
    x = BillSubmission.objects.select_for_update().get(pk=sub.pk)
    old = RaBill.objects.select_for_update().get(pk=x.bill_id)
    need(authz, old, 'dispatch')
    check_version(x, version)
    if x.status not in ('submitted', 'acknowledged'): raise DomainError('Only an uncertified submission can be returned', code='INVALID_TRANSITION', status=409)
    if old.certificates.exclude(status__in=['cancelled', 'rejected']).exists(): raise DomainError('A certificate is already recorded for this bill', code='ALREADY_CERTIFIED', status=409)
    if not reason.strip() or on > business_date() or on < x.submitted_on: raise DomainError('Record the client return reason and a date on / after submission')
    old.status = 'superseded'
    stamp(old, user, 'client_return', reason)
    order = current_order(old.agreement) or old.order
    n = RaBill(org=old.org, entity=old.entity, project=old.project, agreement=old.agreement, order=order, created_by=user, updated_by=user, ra_no=old.ra_no,
               revision=old.revision + 1, supersedes=old, kind=old.kind, bill_date=old.bill_date, period_from=old.period_from, period_to=old.period_to,
               extra_deductions=old.extra_deductions, pv_claims=old.pv_claims, remarks=old.remarks, document_no=old.document_no)
    need(authz, n, 'create_draft')
    n.save()
    mids = list(old.allocations.filter(active=True).values_list('measurement_id', flat=True))
    wids = list(WithheldItem.objects.filter(reclaimed_by=old, status='open').values_list('pk', flat=True))
    old.allocations.filter(active=True).update(active=False)
    WithheldItem.objects.filter(pk__in=wids).update(reclaimed_by=n)
    build(n, mids, wids, n.pv_claims)
    stamp(n, user, 'revision', f'Revision {n.revision} after client return: {reason}')
    x.returned_on, x.return_reason, x.return_ref, x.status, x.next_revision, x.version = on, reason.strip(), ref.strip()[:200], 'returned', n, x.version + 1
    x.history = [*x.history, {'action': 'returned', 'at': timezone.now().isoformat(), 'actor': who(user), 'on': str(on), 'reason': x.return_reason, 'nextRevisionId': str(n.pk)}]
    x.save()
    return n


# ---- SL-05 client certified bill ------------------------------------------------------------------------------------
def _cert_lines(cert, bill, rows):
    given = {key_of(r['lineKey']): r for r in rows or []}
    unknown = set(given) - {l.line_key for l in bill.lines.all()}
    if unknown: raise DomainError('Certify only lines of the submitted bill', code='LINE_NOT_ON_BILL', status=409)
    cert.lines.all().delete()
    out = []
    for ln in bill.lines.all():
        submitted = ln.current_qty + ln.reclaimed_qty
        if submitted == 0: continue
        r = given.get(ln.line_key, {})
        certified = Decimal(str(r.get('certifiedQty', submitted)))
        if not certified.is_finite() or certified < 0 or certified > submitted:
            raise DomainError(f'Line {ln.code}: certified quantity must be between 0 and submitted {s(submitted)}', field_errors={'lines': [ln.code]})
        certified = r3(certified)
        withheld = submitted - certified
        reason = str(r.get('withheldReason', '')).strip()
        if withheld > 0 and not reason: raise DomainError(f'Line {ln.code}: record why {s(withheld)} {ln.uom} is withheld', field_errors={'lines': [ln.code]})
        # Value follows the submitted line: certified share of the submitted value (keeps reclaimed items at their original rate).
        cert_v = r2(ln.current_amount * certified / submitted)
        out.append(CertificateLine(certificate=cert, line_key=ln.line_key, code=ln.code, description=ln.description, uom=ln.uom, rate=ln.rate, submitted_qty=submitted,
                                   certified_qty=certified, withheld_qty=withheld, withheld_reason=reason[:1000], certified_amount=cert_v,
                                   withheld_amount=ln.current_amount - cert_v, seq=ln.seq))
    CertificateLine.objects.bulk_create(out)
    return out


def _cert_totals(cert, bill, lines, overrides):
    cert.certified_gross = r2(sum((l.certified_amount for l in lines), Z))
    cert.withheld_gross = r2(sum((l.withheld_amount for l in lines), Z))
    pv = Decimal(str(overrides.get('priceVariation', bill.pv_amount)))
    if not pv.is_finite() or pv < 0 or pv > bill.pv_amount: raise DomainError('Certified price variation cannot exceed the claimed amount')
    cert.pv_amount = r2(pv)
    taxable = cert.certified_gross + cert.pv_amount
    cert.gst_amount = r2(taxable * bill.gst_pct / 100)
    ded = []
    for d in bill.deductions:
        if d['basis'] == 'pct':
            base = cert.certified_gross if d['code'] == 'labour_cess' else taxable
            amount = r2(base * Decimal(d['rate']) / 100)
        else:
            amount = Decimal(d['amount'])
        key = d.get('advanceId') or d['code']
        if key in overrides.get('deductions', {}):
            v = Decimal(str(overrides['deductions'][key]))
            if not v.is_finite() or v < 0: raise DomainError('Certified deductions cannot be negative')
            amount = r2(v)
        if amount > 0: ded.append({**d, 'amount': s(amount), 'base': s(cert.certified_gross if d['code'] == 'labour_cess' else taxable) if d['basis'] == 'pct' else None})
    for code, v in (overrides.get('added') or {}).items():
        if code not in MANUAL_DEDUCTIONS: raise DomainError('Only LD / other recoveries may be added by the client certificate')
        v = Decimal(str(v))
        if v > 0: ded.append({'code': code, 'label': LABELS[code], 'basis': 'amount', 'rate': None, 'amount': s(r2(v)), 'reason': 'Deducted in client certificate'})
    cert.deductions = ded
    cert.deduction_total = r2(sum((Decimal(d['amount']) for d in ded), Z))
    cert.retention_held = r2(sum((Decimal(d['amount']) for d in ded if d['code'] in ('retention', 'security_deposit')), Z))
    cert.net_certified = taxable + cert.gst_amount - cert.deduction_total
    if cert.net_certified < 0: raise DomainError('Certified deductions exceed the certified value', code='DEDUCTION_EXCESS', status=409)
    cert.due_date = cert.cert_date + timedelta(days=bill.order.payment_terms_days)


def collected(cert):
    return ReceiptAllocation.objects.filter(certificate=cert, effective=True, active=True).aggregate(v=Sum('amount'))['v'] or Z


def outstanding(cert):
    return cert.net_certified - collected(cert) if cert.status == 'approved' else Z


@transaction.atomic
def cert_create(user, authz, bill, data):
    a = lock_agreement(bill.agreement)
    b = RaBill.objects.select_for_update().get(pk=bill.pk)
    sub = BillSubmission.objects.filter(bill=b).first()
    corrects = None
    if data.get('corrects_id'):
        corrects = ClientCertificate.objects.select_for_update().filter(pk=data['corrects_id'], bill=b, status='approved').first()
        if not corrects: raise DomainError('Correct only the effective certificate of this bill', code='NOT_CORRECTABLE', status=409)
        if not str(data.get('correction_reason', '')).strip(): raise DomainError('Record the correction reason', field_errors={'correctionReason': ['Required']})
        if collected(corrects) > 0: raise DomainError('Collections are allocated to this certificate; reverse them before correcting', code='CERT_HAS_COLLECTIONS', status=409)
        if corrects.withheld_items.exclude(status='open').exists() or corrects.withheld_items.filter(reclaimed_by__isnull=False).exists():
            raise DomainError('Withheld items of this certificate are already reclaimed or closed', code='CORRECTION_AFTER_RECLAIM', status=409)
    elif not sub or sub.status not in ('submitted', 'acknowledged'):
        raise DomainError('Record a certificate only against a bill submitted to the client', code='NOT_SUBMITTED', status=409)
    if b.certificates.filter(status__in=['draft', 'returned', 'in_review']).exists(): raise DomainError('A certificate draft is already open for this bill', code='OPEN_CERTIFICATE', status=409)
    if b.certificates.filter(status='approved').exists() and not corrects: raise DomainError('This bill is already certified; enter a correction', code='ALREADY_CERTIFIED', status=409)
    cert_no = str(data.get('cert_no', '')).strip()
    if not key_of(cert_no): raise DomainError('Enter the client certificate number', field_errors={'certNo': ['Required']})
    if ClientCertificate.objects.filter(agreement=a, cert_key=key_of(cert_no)).exists(): raise DomainError('This certificate number is already recorded', code='DUPLICATE_CERTIFICATE', status=409)
    c = ClientCertificate(org=a.org, entity=a.entity, project=a.project, agreement=a, bill=b, submission=sub, corrects=corrects, created_by=user, updated_by=user,
                          cert_no=cert_no[:100], cert_key=key_of(cert_no), cert_date=data['cert_date'], certified_by_name=str(data.get('certified_by_name', '')).strip()[:200],
                          correction_reason=str(data.get('correction_reason', '')).strip(), remarks=data.get('remarks', ''))
    need(authz, c, 'create_draft')
    _check_cert(c)
    c.document_no = next_document_no(a.entity, c.DOC_TYPE)
    c.save()
    lines = _cert_lines(c, b, data.get('lines'))
    _cert_totals(c, b, lines, data.get('overrides') or {})
    return stamp(c, user, 'create')


def _check_cert(c):
    if c.cert_date > business_date() or c.cert_date < c.submission.submitted_on:
        raise DomainError('Certificate date must be between submission and today', field_errors={'certDate': ['Out of range']})
    if not c.certified_by_name: raise DomainError('Name the certifying engineer / authority', field_errors={'certifiedByName': ['Required']})


@transaction.atomic
def cert_update(user, authz, cert, version, data):
    lock_agreement(cert.agreement)
    c = ClientCertificate.objects.select_for_update().get(pk=cert.pk)
    check_version(c, version)
    need(authz, c, 'edit_draft')
    if c.status not in EDITABLE or c.created_by_id != user.pk: raise DomainError('Only the maker can edit an unsubmitted certificate', code='NOT_EDITABLE', status=409)
    for f in ['cert_date', 'certified_by_name', 'remarks', 'correction_reason']:
        if f in data: setattr(c, f, data[f])
    if 'cert_no' in data:
        k = key_of(data['cert_no'])
        if not k: raise DomainError('Enter the client certificate number')
        if ClientCertificate.objects.filter(agreement=c.agreement, cert_key=k).exclude(pk=c.pk).exists(): raise DomainError('This certificate number is already recorded', code='DUPLICATE_CERTIFICATE', status=409)
        c.cert_no, c.cert_key = data['cert_no'].strip()[:100], k
    _check_cert(c)
    lines = _cert_lines(c, c.bill, data.get('lines', [{'lineKey': l.line_key, 'certifiedQty': s(l.certified_qty), 'withheldReason': l.withheld_reason} for l in c.lines.all()]))
    _cert_totals(c, c.bill, lines, data.get('overrides') or {})
    return stamp(c, user, 'update')


def _event(user, cert_or_receipt, source_key, kind, on, entries, **links):
    dr = r2(sum((Decimal(e['debit']) for e in entries), Z))
    cr = r2(sum((Decimal(e['credit']) for e in entries), Z))
    if dr != cr: raise DomainError('Receivable event is not balanced', code='UNBALANCED', status=409)
    o = cert_or_receipt
    ev, _ = ReceivableEvent.objects.get_or_create(source_key=source_key, defaults=dict(org_id=o.org_id, entity_id=o.entity_id, project_id=o.project_id, agreement_id=o.agreement_id,
                                                                                     kind=kind, on=on, entries=entries, debit_total=dr, credit_total=cr, actor=user, **links))
    return ev


def _cert_entries(c, sign=1):
    def e(account, debit=Z, credit=Z):
        debit, credit = (debit, credit) if sign > 0 else (credit, debit)
        return {'account': account, 'debit': s(r2(debit)), 'credit': s(r2(credit))}
    rows = [e('Client receivable', debit=c.net_certified)]
    groups = {'retention': 'Retention receivable', 'security_deposit': 'Security deposit receivable', 'income_tax_tds': 'TDS receivable (income tax)',
              'gst_tds': 'GST TDS credit receivable', 'labour_cess': 'Labour cess expense', 'mobilisation_advance': 'Mobilisation advance (liability)',
              'machinery_advance': 'Machinery advance (liability)', 'liquidated_damages': 'Liquidated damages expense', 'other': 'Other client recoveries'}
    for d in c.deductions: rows.append(e(groups[d['code']], debit=Decimal(d['amount'])))
    rows.append(e('Contract revenue', credit=c.certified_gross + c.pv_amount))
    if c.gst_amount: rows.append(e('GST output payable', credit=c.gst_amount))
    return rows


@transaction.atomic
def cert_transition(user, authz, cert, version, action, note=''):
    lock_agreement(cert.agreement)
    c = ClientCertificate.objects.select_for_update().get(pk=cert.pk)
    check_version(c, version)

    def submit(x):
        if x.created_by_id != user.pk: raise Forbidden('Only the maker can submit')
        require_proof(x, 'signed client certificate copy')
        _check_cert(x)

    def approve(x):
        b = RaBill.objects.select_for_update().get(pk=x.bill_id)
        if x.corrects_id:
            orig = ClientCertificate.objects.select_for_update().get(pk=x.corrects_id)
            if orig.status != 'approved' or collected(orig) > 0: raise DomainError('The corrected certificate changed; return and re-check', code='SOURCE_CHANGED', status=409)
            orig.status = 'superseded'
            stamp(orig, user, 'superseded', f'Corrected by {x.document_no}')
            _event(user, orig, f'cert:{orig.pk}:reverse', 'certificate_reversal', x.cert_date, _cert_entries(orig, -1), certificate=orig)
            orig.withheld_items.filter(status='open').update(status='superseded', closed_note=f'Superseded by correction {x.document_no}', closed_at=timezone.now())
        x.approved_at = timezone.now()
        _event(user, x, f'cert:{x.pk}:approve', 'certificate', x.cert_date, _cert_entries(x), certificate=x)
        for ln in x.lines.filter(withheld_qty__gt=0):
            WithheldItem.objects.create(project_id=x.project_id, agreement_id=x.agreement_id, certificate=x, line_key=ln.line_key, code=ln.code, description=ln.description,
                                        uom=ln.uom, qty=ln.withheld_qty, rate=ln.rate, amount=ln.withheld_amount, reason=ln.withheld_reason)
        WithheldItem.objects.filter(reclaimed_by=b, status='open').update(status='reclaimed', closed_at=timezone.now(), closed_note=f'Reclaimed and certified in {x.document_no}')
        prior = {} if not x.corrects_id else {d.get('advanceId'): Decimal(d['amount']) for d in x.corrects.deductions if d.get('advanceId')}
        for d in x.deductions:
            if d.get('advanceId'):
                adv = ContractAdvance.objects.select_for_update().get(pk=d['advanceId'])
                delta = Decimal(d['amount']) - prior.get(d['advanceId'], Z)
                if delta:
                    from projects.contract_admin import expected_recovery
                    AdvanceRecovery.objects.create(advance=adv, bill_ref=x.document_no, bill_date=x.cert_date, cumulative_work_value=b.cumulative_gross,
                                                   principal=delta, expected_cumulative=expected_recovery(adv, x.agreement.contract_value, b.cumulative_gross), actor=user)
        ld = sum((Decimal(d['amount']) for d in x.deductions if d['code'] == 'liquidated_damages'), Z) - (sum((Decimal(d['amount']) for d in x.corrects.deductions if d['code'] == 'liquidated_damages'), Z) if x.corrects_id else Z)
        if ld > 0:
            LdEntry.objects.create(project_id=x.project_id, kind='levied', amount=ld, bill_ref=x.document_no, on=x.cert_date, note=f'Deducted in client certificate {x.cert_no}', actor=user)
        b.status = 'part_certified' if x.withheld_gross > 0 else 'certified'
        stamp(b, user, 'certified', f'Client certificate {x.cert_no}')
        BillSubmission.objects.filter(pk=x.submission_id).update(status='certified')

    return flow(user, authz, c, action, note, on_submit=submit, on_approve=approve)


@transaction.atomic
def withheld_close(user, authz, item, note):
    lock_agreement(item.agreement)
    w = WithheldItem.objects.select_for_update().get(pk=item.pk)
    need(authz, w.certificate, 'approve')
    if w.status != 'open' or w.reclaimed_by_id: raise DomainError('Only an open, unreclaimed withheld item can be written off', code='INVALID_TRANSITION', status=409)
    if not note.strip(): raise DomainError('Record why the withheld portion is written off', field_errors={'note': ['Required']})
    w.status, w.closed_note, w.closed_at = 'written_off', note.strip()[:1000], timezone.now()
    w.save()
    audit('client_certificate.withheld_written_off', w.certificate, actor=user, reason=note, data={'withheldId': str(w.pk), 'amount': s(w.amount)})
    return w


# ---- SL-07 client payment collection --------------------------------------------------------------------------------
def _receipt_allocations(r, rows, user):
    r.allocations.filter(effective=False).delete()
    total = Z
    seen = set()
    for row in rows or []:
        cid, amount = str(row['certificateId']), Decimal(str(row['amount']))
        if cid in seen: raise DomainError('A certificate is repeated in the allocation', code='DUPLICATE_ALLOCATION', status=409)
        seen.add(cid)
        if not amount.is_finite() or amount <= 0: raise DomainError('Allocation amounts must be positive')
        c = ClientCertificate.objects.filter(pk=cid, agreement=r.agreement, status='approved').first()
        if not c: raise DomainError('Allocate only to effective certificates of this agreement', code='CERT_NOT_ELIGIBLE', status=409)
        if r2(amount) > outstanding(c): raise DomainError(f'{c.document_no}: allocation exceeds the outstanding ₹{s(outstanding(c))}', code='OVER_ALLOCATION', status=409)
        ReceiptAllocation.objects.create(receipt=r, certificate=c, amount=r2(amount), actor=user)
        total += r2(amount)
    if total > r.amount: raise DomainError('Allocations exceed the amount received', code='OVER_ALLOCATION', status=409)
    r.allocated = total
    r.on_account = r.amount - total


def _duplicate(r):
    other = ClientReceipt.objects.filter(entity=r.entity, bank_ref_key=r.bank_ref_key).exclude(pk=r.pk).exclude(status__in=['cancelled', 'rejected']).order_by('created_at').first()
    r.duplicate_of = other
    return other


@transaction.atomic
def receipt_create(user, authz, agreement, data):
    a = lock_agreement(agreement)
    ref = str(data.get('bank_ref', '')).strip()
    r = ClientReceipt(org=a.org, entity=a.entity, project=a.project, agreement=a, created_by=user, updated_by=user, bank_ref=ref[:100], bank_ref_key=key_of(ref),
                      received_on=data['received_on'], amount=r2(data['amount']), mode=data.get('mode', 'RTGS'), bank_account=str(data.get('bank_account', '')).strip()[:200],
                      payer=str(data.get('payer', '')).strip()[:200], remarks=data.get('remarks', ''), duplicate_note=str(data.get('duplicate_note', '')).strip()[:1000])
    need(authz, r, 'create_draft')
    _check_receipt(r)
    _duplicate(r)
    r.document_no = next_document_no(a.entity, r.DOC_TYPE)
    r.save()
    _receipt_allocations(r, data.get('allocations'), user)
    return stamp(r, user, 'create', data={'duplicateOf': str(r.duplicate_of_id) if r.duplicate_of_id else None})


def _check_receipt(r):
    if not r.bank_ref_key: raise DomainError('Enter the cleared bank / UTR / PFMS reference', field_errors={'bankRef': ['Required']})
    if r.received_on > business_date() or r.received_on < r.agreement.agreement_date: raise DomainError('Receipt date must be between agreement and today', field_errors={'receivedOn': ['Out of range']})
    if r.amount <= 0 or abs(r.amount) >= BIG: raise DomainError('Enter a positive amount', field_errors={'amount': ['Invalid']})
    if r.mode not in RECEIPT_MODES: raise DomainError('Choose the payment mode')
    if not r.bank_account: raise DomainError('Name the receiving bank account', field_errors={'bankAccount': ['Required']})


@transaction.atomic
def receipt_update(user, authz, receipt, version, data):
    lock_agreement(receipt.agreement)
    r = ClientReceipt.objects.select_for_update().get(pk=receipt.pk)
    check_version(r, version)
    need(authz, r, 'edit_draft')
    if r.status not in EDITABLE or r.created_by_id != user.pk: raise DomainError('Only the maker can edit an unposted receipt', code='NOT_EDITABLE', status=409)
    for f in ['received_on', 'mode', 'bank_account', 'payer', 'remarks', 'duplicate_note']:
        if f in data: setattr(r, f, data[f])
    if 'amount' in data: r.amount = r2(data['amount'])
    if 'bank_ref' in data: r.bank_ref, r.bank_ref_key = data['bank_ref'].strip()[:100], key_of(data['bank_ref'])
    _check_receipt(r)
    _duplicate(r)
    _receipt_allocations(r, data.get('allocations', [{'certificateId': str(x.certificate_id), 'amount': s(x.amount)} for x in r.allocations.filter(effective=False)]), user)
    return stamp(r, user, 'update')


@transaction.atomic
def receipt_transition(user, authz, receipt, version, action, note=''):
    lock_agreement(receipt.agreement)
    r = ClientReceipt.objects.select_for_update().get(pk=receipt.pk)
    if action == 'approve' and r.status == 'posted':
        raise DomainError('This receipt is already posted', code='ALREADY_POSTED', status=409)
    check_version(r, version)

    def submit(x):
        if x.created_by_id != user.pk: raise Forbidden('Only the maker can submit')
        _check_receipt(x)
        if _duplicate(x) and not x.duplicate_note: raise DomainError('This bank reference is already recorded; explain why this is a separate receipt', code='DUPLICATE_BANK_REF', status=409)
        require_proof(x, 'bank advice / credit statement')

    def approve(x):
        if ClientReceipt.objects.filter(entity=x.entity, bank_ref_key=x.bank_ref_key, status='posted').exclude(pk=x.pk).exists():
            raise DomainError('A receipt with this bank reference is already posted', code='DUPLICATE_BANK_REF', status=409)
        total = Z
        for al in x.allocations.filter(effective=False, active=True).select_related('certificate'):
            ClientCertificate.objects.select_for_update().get(pk=al.certificate_id)
            if al.certificate.status != 'approved' or al.amount > outstanding(al.certificate):
                raise DomainError(f'{al.certificate.document_no} is no longer outstanding for ₹{s(al.amount)}; return and re-allocate', code='OVER_ALLOCATION', status=409)
            al.effective, al.applied_on = True, x.received_on
            al.save(update_fields=['effective', 'applied_on'])
            total += al.amount
        x.allocated, x.on_account = total, x.amount - total
        x.status = 'posted'
        x.posted_at, x.posted_by = timezone.now(), user
        entries = [{'account': f'Bank · {x.bank_account}', 'debit': s(x.amount), 'credit': '0'}]
        if total: entries.append({'account': 'Client receivable', 'debit': '0', 'credit': s(total)})
        if x.on_account: entries.append({'account': 'Client on-account credit', 'debit': '0', 'credit': s(x.on_account)})
        _event(user, x, f'receipt:{x.pk}:post', 'receipt', x.received_on, entries, receipt=x)

    out = flow(user, authz, r, action, note, on_submit=submit, on_approve=approve)
    if out.status == 'approved': out.status = 'posted'
    out.save(update_fields=['status'])
    return out


@transaction.atomic
def apply_credit(user, authz, receipt, version, certificate, amount):
    lock_agreement(receipt.agreement)
    r = ClientReceipt.objects.select_for_update().get(pk=receipt.pk)
    check_version(r, version)
    need(authz, r, 'credit')
    c = ClientCertificate.objects.select_for_update().get(pk=certificate.pk)
    amount = r2(amount)
    if r.status != 'posted': raise DomainError('Apply on-account credit only from a posted receipt', code='INVALID_TRANSITION', status=409)
    if c.agreement_id != r.agreement_id or c.status != 'approved': raise DomainError('Apply credit to an effective certificate of the same agreement', code='CERT_NOT_ELIGIBLE', status=409)
    if amount <= 0 or amount > r.on_account - r.credit_applied: raise DomainError(f'Available on-account credit is ₹{s(r.on_account - r.credit_applied)}', code='OVER_ALLOCATION', status=409)
    if amount > outstanding(c): raise DomainError(f'{c.document_no} outstanding is ₹{s(outstanding(c))}', code='OVER_ALLOCATION', status=409)
    al = ReceiptAllocation.objects.create(receipt=r, certificate=c, amount=amount, kind='credit', effective=True, applied_on=business_date(), actor=user)
    r.credit_applied += amount
    _event(user, r, f'receipt:{r.pk}:credit:{al.pk}', 'credit_application', business_date(),
           [{'account': 'Client on-account credit', 'debit': s(amount), 'credit': '0'}, {'account': 'Client receivable', 'debit': '0', 'credit': s(amount)}], receipt=r, certificate=c)
    return stamp(r, user, 'credit_applied', f'₹{s(amount)} to {c.document_no}', {'allocationId': str(al.pk)})


@transaction.atomic
def reconcile(user, authz, receipt, version, on, statement_ref):
    lock_agreement(receipt.agreement)
    r = ClientReceipt.objects.select_for_update().get(pk=receipt.pk)
    check_version(r, version)
    need(authz, r, 'reconcile')
    if r.status != 'posted' or r.reconciled_on: raise DomainError('Reconcile a posted, unreconciled receipt once', code='INVALID_TRANSITION', status=409)
    if on > business_date() or on < r.received_on or not statement_ref.strip(): raise DomainError('Record the bank statement reference and a date on / after receipt')
    r.reconciled_on, r.statement_ref, r.reconciled_by = on, statement_ref.strip()[:200], user
    return stamp(r, user, 'reconciled', statement_ref)


@transaction.atomic
def reversal_create(user, authz, receipt, reason):
    lock_agreement(receipt.agreement)
    r = ClientReceipt.objects.select_for_update().get(pk=receipt.pk)
    if r.status != 'posted': raise DomainError('Only a posted receipt can be reversed', code='INVALID_TRANSITION', status=409)
    if not reason.strip(): raise DomainError('Record the reversal reason (bounce / wrong client / duplicate credit)', field_errors={'reason': ['Required']})
    if r.reversals.exclude(status__in=['cancelled', 'rejected']).exists(): raise DomainError('A reversal is already open', code='OPEN_REVERSAL', status=409)
    v = ReceiptReversal(org=r.org, entity=r.entity, project=r.project, receipt=r, reason=reason.strip(), created_by=user, updated_by=user)
    need(authz, v, 'create_draft')
    v.document_no = next_document_no(r.entity, v.DOC_TYPE)
    v.save()
    return stamp(v, user, 'reversal_create', reason)


@transaction.atomic
def reversal_transition(user, authz, reversal, version, action, note=''):
    lock_agreement(reversal.receipt.agreement)
    v = ReceiptReversal.objects.select_for_update().get(pk=reversal.pk)
    check_version(v, version)

    def submit(x):
        if x.created_by_id != user.pk: raise Forbidden('Only the maker can submit')

    def approve(x):
        r = ClientReceipt.objects.select_for_update().get(pk=x.receipt_id)
        if r.status != 'posted': raise DomainError('Receipt is no longer posted', code='SOURCE_CHANGED', status=409)
        effective = list(r.allocations.filter(effective=True, active=True))
        entries = [{'account': 'Client receivable', 'debit': s(sum((a.amount for a in effective if a.kind == 'receipt'), Z)), 'credit': '0'},
                   {'account': 'Client on-account credit', 'debit': s(r.on_account), 'credit': '0'},
                   {'account': f'Bank · {r.bank_account}', 'debit': '0', 'credit': s(r.amount)}]
        entries = [e for e in entries if Decimal(e['debit']) or Decimal(e['credit'])]
        _event(user, r, f'receipt:{r.pk}:reverse', 'receipt_reversal', business_date(), entries, receipt=r)
        r.allocations.filter(active=True).update(active=False)
        r.status, r.reversed_at = 'reversed', timezone.now()
        stamp(r, user, 'reversed', x.reason, {'reversalId': str(x.pk)})
        x.approved_at = timezone.now()

    return flow(user, authz, v, action, note, on_submit=submit, on_approve=approve)


# ---- SL-06 MIS ------------------------------------------------------------------------------------------------------
BUCKETS = [('not_due', 'Not yet due'), ('d0_30', '1–30 days overdue'), ('d31_60', '31–60 days'), ('d61_90', '61–90 days'), ('d90', 'Over 90 days')]


def bucket(due, on):
    if not due or due >= on: return 'not_due'
    d = (on - due).days
    return 'd0_30' if d <= 30 else 'd31_60' if d <= 60 else 'd61_90' if d <= 90 else 'd90'


def mis(agreements, date_from=None, date_to=None, on=None):
    """Distinct date bases: billed by bill date, certified by certificate date, collected by receipt date (posted receipts only)."""
    on = on or business_date()
    rows = []
    for a in agreements:
        order = current_order(a)
        bills = RaBill.objects.filter(agreement=a, status__in=SUBMITTED_BILL)
        certs = ClientCertificate.objects.filter(agreement=a, status='approved')
        allocs = ReceiptAllocation.objects.filter(receipt__agreement=a, receipt__status='posted', effective=True, active=True)
        receipts = ClientReceipt.objects.filter(agreement=a, status='posted')
        if date_from:
            bills, certs = bills.filter(bill_date__gte=date_from), certs.filter(cert_date__gte=date_from)
            allocs, receipts = allocs.filter(applied_on__gte=date_from), receipts.filter(received_on__gte=date_from)
        if date_to:
            bills, certs = bills.filter(bill_date__lte=date_to), certs.filter(cert_date__lte=date_to)
            allocs, receipts = allocs.filter(applied_on__lte=date_to), receipts.filter(received_on__lte=date_to)
        ageing = {k: Z for k, _ in BUCKETS}
        for c in ClientCertificate.objects.filter(agreement=a, status='approved'):
            o = outstanding(c)
            if o > 0: ageing[bucket(c.due_date, on)] += o
        billed = bills.aggregate(g=Sum('gross'), t=Sum('invoice_total'))
        cert = certs.aggregate(g=Sum('certified_gross'), n=Sum('net_certified'), w=Sum('withheld_gross'), r=Sum('retention_held'))
        rec = receipts.aggregate(v=Sum('amount'), o=Sum('on_account'), c=Sum('credit_applied'))
        all_rec = ClientReceipt.objects.filter(agreement=a, status='posted').aggregate(o=Sum('on_account'), c=Sum('credit_applied'))
        withheld_open = WithheldItem.objects.filter(agreement=a, status='open').aggregate(v=Sum('amount'))['v'] or Z
        rows.append({'agreementId': str(a.pk), 'projectId': str(a.project_id), 'project': a.project.name, 'projectCode': a.project.code, 'agreementNo': a.agreement_no,
                     'client': order.client_name if order else a.tender.authority, 'orderNo': order.document_no if order else None,
                     'ordered': s(order.total if order else Z), 'billed': s(billed['g'] or Z), 'billedInvoice': s(billed['t'] or Z),
                     'certified': s(cert['g'] or Z), 'netCertified': s(cert['n'] or Z), 'withheldOpen': s(withheld_open), 'retentionHeld': s(cert['r'] or Z),
                     'collected': s(allocs.aggregate(v=Sum('amount'))['v'] or Z), 'received': s(rec['v'] or Z),
                     'onAccountBalance': s((all_rec['o'] or Z) - (all_rec['c'] or Z)), 'outstanding': s(sum(ageing.values(), Z)),
                     'backlog': s((order.total if order else Z) - (RaBill.objects.filter(agreement=a, status__in=SUBMITTED_BILL).aggregate(g=Sum('gross'))['g'] or Z)),
                     'ageing': {k: s(v) for k, v in ageing.items()}})
    totals = {}
    for k in ['ordered', 'billed', 'billedInvoice', 'certified', 'netCertified', 'withheldOpen', 'retentionHeld', 'collected', 'received', 'onAccountBalance', 'outstanding', 'backlog']:
        totals[k] = s(sum((Decimal(r[k]) for r in rows), Z))
    totals['ageing'] = {k: s(sum((Decimal(r['ageing'][k]) for r in rows), Z)) for k, _ in BUCKETS}
    return {'rows': rows, 'totals': totals, 'asOn': str(on), 'buckets': [{'key': k, 'label': l} for k, l in BUCKETS],
            'basis': {'billed': 'Bill date of submitted bill revisions (value of work, before tax)', 'certified': 'Client certificate date (approved certificates)',
                      'collected': 'Receipt date of posted receipt allocations only', 'outstanding': 'As on date, net certified less posted collections, aged from certificate due date'}}
