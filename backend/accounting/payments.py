"""AC-04 vendor payment and AC-03 customer payment (SL-07 receipt reuse).

Vendor payment lifecycle: draft → in_review (finance checker; an extra org-admin stage when cash goes beyond the open
payable as on-account) → approved → released (bank reference captured, unique per company for ever) → paid (bank
confirmed: bills settled, one ledger voucher) or failed (attempt kept; retry with a new reference or void).
"""
import re
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from assets.services import need, stamp, flow, transitions as base_transitions, editable, EDITABLE
from core.services import DomainError, Forbidden, audit, business_date, check_version, next_document_no
from workflow import engine
from .models import GlAccount, VendorPayment, VendorPaymentLine, VendorPaymentAttempt, SourceEvent, Z
from .services import r2, s2, bad, account_open_on, books_ready

LIVE = ['draft', 'returned', 'in_review', 'approved', 'released', 'failed']
MODES = ['NEFT', 'RTGS', 'IMPS', 'CHEQUE', 'DD', 'OTHER']
PAYABLE_KEY = {'supplier': 'vendor_payable', 'contractor': 'CONTRACTOR_PAYABLE'}


def ref_key(v): return re.sub(r'[^A-Z0-9]', '', (v or '').upper())


# ---- open payables -------------------------------------------------------------------------------------------------------
def _reserved(field, bill_id, exclude_payment=None):
    qs = VendorPaymentLine.objects.filter(**{field: bill_id}, active=True, effective=False)
    if exclude_payment: qs = qs.exclude(payment_id=exclude_payment)
    return qs.aggregate(n=Sum('amount'))['n'] or Z


def open_items(entity, party, vendor, exclude_payment=None):
    """Approved bills of the vendor with what is still payable after paid + reserved amounts. Retention stays held."""
    out = []
    if party == 'supplier':
        from procurement.models import MaterialBill
        for b in MaterialBill.objects.filter(entity=entity, vendor=vendor, status='posted').select_related('project').order_by('invoice_date'):
            paid = VendorPaymentLine.objects.filter(material_bill=b, effective=True).aggregate(n=Sum('amount'))['n'] or Z
            res = _reserved('material_bill', b.pk, exclude_payment)
            out.append({'billId': str(b.pk), 'kind': 'material', 'documentNo': b.document_no, 'invoiceNo': b.invoice_no, 'billDate': b.invoice_date,
                        'dueDate': b.due_date, 'project': b.project.code if b.project_id else '', 'projectId': str(b.project_id) if b.project_id else None,
                        'netPayable': s2(b.net_payable), 'retentionHeld': s2(b.retention_amount), 'paid': s2(paid), 'reserved': s2(res),
                        'available': s2(max(b.net_payable - paid - res, Z))})
    else:
        from contracts.models import ContractorBill, ContractorSettlement
        for b in ContractorBill.objects.filter(entity=entity, vendor=vendor, status__in=['posted', 'paid']).select_related('project', 'wo').order_by('bill_date'):
            res = _reserved('contractor_bill', b.pk, exclude_payment)
            res += ContractorSettlement.objects.filter(bill=b, kind='payment', status='in_review').aggregate(n=Sum('amount'))['n'] or Z
            out.append({'billId': str(b.pk), 'kind': 'contractor', 'documentNo': b.document_no, 'invoiceNo': b.invoice_no, 'billDate': b.bill_date,
                        'dueDate': b.due_date, 'project': b.project.code if b.project_id else '', 'projectId': str(b.project_id) if b.project_id else None,
                        'workOrder': b.wo.document_no, 'netPayable': s2(b.net_payable), 'retentionHeld': s2(b.retention_amount), 'paid': s2(b.paid_amount),
                        'reserved': s2(res), 'available': s2(max(b.net_payable - b.paid_amount - res, Z))})
    return out


def _bill(party, entity, vendor, bill_id):
    if party == 'supplier':
        from procurement.models import MaterialBill
        b = MaterialBill.objects.select_for_update().filter(pk=bill_id, entity=entity, vendor=vendor).first()
    else:
        from contracts.models import ContractorBill
        b = ContractorBill.objects.select_for_update().filter(pk=bill_id, entity=entity, vendor=vendor).first()
    if not b: raise bad('Choose an approved bill of this vendor', 'lines')
    return b


def _available(party, b, exclude_payment):
    if party == 'supplier':
        if b.status != 'posted': return Z
        paid = VendorPaymentLine.objects.filter(material_bill=b, effective=True).aggregate(n=Sum('amount'))['n'] or Z
        return b.net_payable - paid - _reserved('material_bill', b.pk, exclude_payment)
    from contracts.models import ContractorSettlement
    if b.status not in ('posted', 'paid'): return Z
    res = _reserved('contractor_bill', b.pk, exclude_payment)
    res += ContractorSettlement.objects.filter(bill=b, kind='payment', status='in_review').aggregate(n=Sum('amount'))['n'] or Z
    return b.net_payable - b.paid_amount - res


# ---- validation ----------------------------------------------------------------------------------------------------------
def _bank(entity, bank_id, on):
    a = GlAccount.objects.filter(pk=bank_id, entity=entity, kind__in=['bank', 'cash']).first() if bank_id else None
    if not a: raise bad('Choose an approved bank / cash account of this company', 'bankAccountId')
    if not account_open_on(a, on): raise bad(f'{a.code} {a.name} is not open on {on:%d %b %Y}', 'bankAccountId', code='ACCOUNT_CLOSED', status=409)
    return a


def _check(p, rows, adjustments):
    """Re-validated at save, submit, approval and bank confirmation — bills may be paid elsewhere meanwhile."""
    if p.party not in PAYABLE_KEY: raise bad('Choose supplier or contractor', 'party')
    if p.mode not in MODES: raise bad('Choose a payment mode', 'mode')
    if not p.pay_date: raise bad('Enter the payment date', 'payDate')
    if p.pay_date > business_date(): raise bad('Payment date cannot be in the future', 'payDate')
    _bank(p.entity, p.bank_account_id, p.pay_date)
    seen, clean, total = set(), [], Z
    for i, r in enumerate(rows):
        bid, amt = str(r.get('billId') or ''), r2(r.get('amount'))
        if not bid or amt <= 0: raise bad(f'Line {i + 1}: choose a bill and a positive amount', 'lines')
        if bid in seen: raise bad(f'Line {i + 1}: the same bill appears twice', 'lines')
        seen.add(bid)
        b = _bill(p.party, p.entity, p.vendor, bid)
        bdate = b.invoice_date if p.party == 'supplier' else b.bill_date
        if p.pay_date < bdate: raise bad(f'{b.document_no}: payment cannot predate the bill', 'payDate')
        avail = _available(p.party, b, p.pk)
        if amt > avail:
            raise DomainError(f'{b.document_no}: ₹{s2(amt)} is more than the approved available payable ₹{s2(max(avail, Z))} — pay the excess as '
                              'on-account (needs separate approval)', code='PAYABLE_EXCEEDED', status=409, field_errors={'lines': ['Over available payable']})
        clean.append((b, amt))
        total += amt
    adj, adj_total = [], Z
    for i, a in enumerate(adjustments or []):
        acc = GlAccount.objects.filter(pk=a.get('accountId'), entity=p.entity).first()
        amt = r2(a.get('amount'))
        if not acc or amt <= 0: raise bad(f'Adjustment {i + 1}: choose an account and a positive amount', 'adjustments')
        if not acc.posting_allowed or acc.kind in ('bank', 'cash', 'control'): raise bad(f'{acc.code} cannot take a direct adjustment', 'adjustments', code='CONTROL_ACCOUNT')
        if not account_open_on(acc, p.pay_date): raise bad(f'{acc.code} is closed', 'adjustments', code='ACCOUNT_CLOSED', status=409)
        if not (a.get('note') or '').strip(): raise bad(f'Adjustment {i + 1}: record why (debit note, LD, recovery …)', 'adjustments')
        adj.append({'accountId': str(acc.pk), 'accountCode': acc.code, 'accountName': acc.name, 'amount': s2(amt), 'note': a['note'].strip()[:200]})
        adj_total += amt
    on_acc = r2(p.on_account)
    if on_acc < 0: raise bad('On-account amount cannot be negative', 'onAccount')
    if on_acc and not p.on_account_reason.strip(): raise bad('Explain the on-account / advance payment', 'onAccountReason')
    if not clean and not on_acc: raise bad('Allocate to at least one bill or record an on-account amount', 'lines')
    if adj_total > total: raise bad('Adjustments cannot exceed the bill allocations', 'adjustments')
    cash = total - adj_total + on_acc
    if cash <= 0: raise bad('Net cash payable must be positive', 'adjustments')
    return clean, adj, total, adj_total, cash


def _apply(p, clean, adj, total, adj_total, cash):
    p.allocated, p.adjustments, p.adjustments_total, p.amount = total, adj, adj_total, cash
    p.save()
    p.lines.all().delete()
    VendorPaymentLine.objects.bulk_create([VendorPaymentLine(payment=p, amount=a, project_id=b.project_id,
                                                             **({'material_bill': b} if p.party == 'supplier' else {'contractor_bill': b})) for b, a in clean])


def _rows(p): return [{'billId': str(L.material_bill_id or L.contractor_bill_id), 'amount': L.amount} for L in p.lines.all()]


def _vendor(entity, vid):
    from vendors.models import Vendor
    v = Vendor.objects.filter(pk=vid, org_id=entity.org_id).first() if vid else None
    if not v: raise bad('Choose a vendor', 'vendorId')
    return v


@transaction.atomic
def vp_create(user, authz, entity, d, rows, adjustments):
    if not books_ready(entity): raise DomainError('Set up the books first', code='NO_BOOKS', status=409)
    p = VendorPayment(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, party=d.get('party') or '', vendor=_vendor(entity, d.get('vendorId')),
                      bank_account_id=d.get('bankAccountId'), pay_date=d.get('payDate'), mode=d.get('mode') or 'NEFT', on_account=r2(d.get('onAccount')),
                      on_account_reason=(d.get('onAccountReason') or '').strip()[:500], remarks=d.get('remarks') or '')
    need(authz, p, 'create_draft')
    if p.bank_account_id and not GlAccount.objects.filter(pk=p.bank_account_id, entity=entity).exists(): raise bad('Choose a bank account of this company', 'bankAccountId')
    out = _check(p, rows, adjustments)
    p.document_no = next_document_no(entity, VendorPayment.DOC_TYPE, p.pay_date)
    _apply(p, *out)
    audit('vendor_payment.create', p, actor=user)
    return p


@transaction.atomic
def vp_update(user, authz, p, version, d, rows=None, adjustments=None):
    p = VendorPayment.objects.select_for_update().get(pk=p.pk)
    editable(user, authz, p, version)
    if 'vendorId' in d: p.vendor = _vendor(p.entity, d['vendorId'])
    if 'party' in d: p.party = d['party']
    if 'bankAccountId' in d: p.bank_account_id = d['bankAccountId']
    if 'payDate' in d: p.pay_date = d['payDate']
    for k, f in (('mode', 'mode'), ('remarks', 'remarks')):
        if k in d: setattr(p, f, d[k] or '')
    if 'onAccount' in d: p.on_account = r2(d['onAccount'])
    if 'onAccountReason' in d: p.on_account_reason = (d['onAccountReason'] or '').strip()[:500]
    if p.bank_account_id and not GlAccount.objects.filter(pk=p.bank_account_id, entity_id=p.entity_id).exists(): raise bad('Choose a bank account of this company', 'bankAccountId')
    out = _check(p, rows if rows is not None else _rows(p), adjustments if adjustments is not None else p.adjustments)
    _apply(p, *out)
    return stamp(p, user, 'update')


def _recheck(p):
    out = _check(p, _rows(p), p.adjustments)
    if (out[2], out[3], out[4]) != (p.allocated, p.adjustments_total, p.amount):
        raise DomainError('Bill balances changed — return and re-allocate', code='FINANCIAL_BASIS_CHANGED', status=409)


def _free(p):
    p.lines.update(active=False)


@transaction.atomic
def vp_transition(user, authz, p, version, action, note=''):
    p = VendorPayment.objects.select_for_update().get(pk=p.pk)
    check_version(p, version)
    p.updated_by = user
    if action == 'submit' and p.status in EDITABLE:
        need(authz, p, 'submit')
        if p.created_by_id != user.pk: raise Forbidden('Only the maker can submit')
        _recheck(p)
        p.lines.update(active=True)
        extra = p.on_account
        if p.source_po_id and p.on_account:  # client 2027-01-01: paying a PO within its balance / approved advance needs only the finance checker
            from procurement.po_api import payment_calc
            if p.on_account <= Decimal(payment_calc(p.source_po)["balance"]) or p.source_po.advances.filter(payment=p).exists(): extra = Z
        engine.submit(p, user, amount=extra)  # the on-account stage applies only when cash goes beyond open payables
        p.status = 'in_review'
        return stamp(p, user, 'submit', note)
    out = flow(user, authz, p, action, note, on_approve=lambda o: _recheck(o),
               on_close=lambda o, outcome: _free(o) if outcome in ('rejected', 'cancelled') else None)
    if out.status == 'returned': out.lines.update(active=True)
    return out


@transaction.atomic
def vp_release(user, authz, p, version, reference, on=None):
    """Treasury records the bank instruction (UTR / cheque no.). A reference is never reused in this company."""
    p = VendorPayment.objects.select_for_update().get(pk=p.pk)
    need(authz, p, 'release')
    check_version(p, version)
    if p.status not in ('approved', 'failed'): raise DomainError('Release an approved (or failed, to retry) payment', code='INVALID_TRANSITION', status=409)
    key = ref_key(reference)
    if len(key) < 4: raise bad('Enter the bank reference (UTR / cheque no.)', 'reference')
    if VendorPaymentAttempt.objects.filter(entity_id=p.entity_id, reference_key=key).exists():
        raise DomainError('This bank reference is already used by a vendor payment', code='DUPLICATE_CLEARING_REF', status=409, field_errors={'reference': ['Duplicate']})
    from contracts.models import ContractorSettlement
    if any(ref_key(r) == key for r in ContractorSettlement.objects.filter(entity_id=p.entity_id).exclude(status__in=['cancelled', 'rejected']).values_list('reference', flat=True)):
        raise DomainError('This bank reference is already used by a contractor settlement', code='DUPLICATE_CLEARING_REF', status=409, field_errors={'reference': ['Duplicate']})
    on = on or business_date()
    if on > business_date() or on < p.pay_date: raise bad('Release date must be between the payment date and today', 'on')
    if p.status == 'failed': p.lines.update(active=True); _recheck(p)
    VendorPaymentAttempt.objects.create(entity_id=p.entity_id, payment=p, reference=reference.strip()[:100], reference_key=key, released_on=on, released_by=user)
    p.status, p.clearing_ref, p.released_at, p.released_by, p.failure_reason = 'released', reference.strip()[:100], timezone.now(), user, ''
    return stamp(p, user, 'release', reference)


@transaction.atomic
def vp_outcome(user, authz, p, version, outcome, on=None, reason=''):
    """Bank result. paid → bills settled + one ledger voucher on the cleared date; failed → attempt retained, bills freed for retry."""
    from .services import post_event
    p = VendorPayment.objects.select_for_update().select_related('entity', 'vendor', 'bank_account').get(pk=p.pk)
    need(authz, p, 'outcome')
    check_version(p, version)
    if p.status != 'released': raise DomainError('Record the bank result of a released payment', code='INVALID_TRANSITION', status=409)
    att = p.attempts.filter(outcome='pending').order_by('-at').first()
    if outcome == 'failed':
        if not (reason or '').strip(): raise bad('Record the bank failure / return reason', 'reason')
        att.outcome, att.reason, att.decided_by, att.decided_at = 'failed', reason.strip()[:500], user, timezone.now()
        att.save()
        p.status, p.failure_reason = 'failed', reason.strip()[:500]
        p.lines.update(active=False)
        return stamp(p, user, 'failed', reason)
    if outcome != 'paid': raise bad('Outcome is paid or failed', 'outcome')
    on = on or business_date()
    if on > business_date() or on < att.released_on: raise bad('Cleared date must be on / after release and not in the future', 'on')
    _recheck(p)
    for L in p.lines.select_related('material_bill', 'contractor_bill'):
        if L.contractor_bill_id:
            from contracts.models import ContractorBill
            b = ContractorBill.objects.select_for_update().get(pk=L.contractor_bill_id)
            b.paid_amount += L.amount
            if b.paid_amount >= b.net_payable: b.status = 'paid'
            b.save(update_fields=['paid_amount', 'status'])
            audit('contractor_bill.payment', b, actor=user, reason=p.clearing_ref, data={'vendorPayment': p.document_no, 'amount': s2(L.amount)})
        else:
            audit('material_bill.payment', L.material_bill, actor=user, reason=p.clearing_ref, data={'vendorPayment': p.document_no, 'amount': s2(L.amount)})
        _cash(user, p, L, on)
    p.lines.update(effective=True)
    att.outcome, att.decided_by, att.decided_at = 'paid', user, timezone.now()
    att.save()
    p.status, p.cleared_on, p.posted_at = 'paid', on, timezone.now()
    entries = [{'key': PAYABLE_KEY[p.party], 'debit': s2(L.amount), 'credit': '0.00', 'projectId': str(L.project_id) if L.project_id else None} for L in p.lines.all()]
    if p.on_account: entries.append({'key': PAYABLE_KEY[p.party], 'debit': s2(p.on_account), 'credit': '0.00', 'projectId': None})
    for a in p.adjustments: entries.append({'key': f'Adjustment · {a["accountCode"]}', 'accountId': a['accountId'], 'debit': '0.00', 'credit': a['amount'], 'projectId': None})
    entries.append({'key': f'Bank · {p.bank_account.code}', 'accountId': str(p.bank_account_id), 'debit': '0.00', 'credit': s2(p.amount), 'projectId': None})
    ev = SourceEvent.objects.create(org_id=p.org_id, entity_id=p.entity_id, source_type='vendor_payment', source_key=f'vendor-payment:{p.pk}:paid', kind='payment',
                                    on=on, doc_ref=p.document_no, link=f'/accounts/vendor-payments/{p.pk}', narrative=f'Payment to {p.vendor.legal_name} · {p.clearing_ref}'[:300],
                                    entries=entries, total=p.allocated + p.on_account, actor=user)
    ev = post_event(ev, user)
    if ev.status == 'posted': p.voucher = ev.voucher
    from .paid_notice import queue as paid_notice
    paid_notice(p.pk)  # vendor mail (UTR + screenshot) and the purchaser told
    return stamp(p, user, 'paid', p.clearing_ref, {'voucher': ev.voucher.document_no if ev.voucher_id else None, 'ledger': ev.status, 'error': ev.error_code})


def _cash(user, p, L, on):
    from contracts.models import CashMovement
    if not L.project_id: return
    CashMovement.objects.get_or_create(operation_id=f'vpy:{p.pk.hex}:{L.pk.hex[:12]}', defaults=dict(
        org_id=p.org_id, entity_id=p.entity_id, project_id=L.project_id, direction='out', category='contractor' if p.party == 'contractor' else 'supplier',
        amount=L.amount, value_date=on, mode=p.mode, reference=p.clearing_ref, party=p.vendor.legal_name, source_type='accounting.vendorpayment', source_id=p.pk, actor=user))


@transaction.atomic
def vp_void(user, authz, p, version, reason):
    p = VendorPayment.objects.select_for_update().get(pk=p.pk)
    need(authz, p, 'release')
    check_version(p, version)
    if p.status not in ('approved', 'failed'): raise DomainError('Only an approved or failed (unpaid) payment can be voided', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise bad('Record the reason', 'reason')
    p.status = 'voided'
    _free(p)
    return stamp(p, user, 'void', reason)


def split_amount(entity, d, amount, advance_only=False):
    """One 'amount paid' → the vendor's open bills oldest first; whatever is left is on account (advance) with a reason."""
    amount = r2(amount)
    if amount <= 0: raise bad('Enter the amount paid', 'amountPaid')
    rows, left = [], amount
    if not advance_only:
        for it in open_items(entity, d.get('party') or 'supplier', _vendor(entity, d.get('vendorId'))):
            a = min(left, Decimal(it['available']))
            if a > 0: rows.append({'billId': it['billId'], 'amount': a}); left -= a
            if left <= 0: break
    d = {**d, 'onAccount': left}
    if left > 0 and not (d.get('onAccountReason') or '').strip(): d['onAccountReason'] = 'Advance' if advance_only else 'Paid beyond open bills (advance)'
    return rows, d


@transaction.atomic
def vp_record_paid(user, authz, entity, d, rows, adjustments, reference='', proof=False, po=None, advance_id=None):
    """Client 2026-12-30: the accounts team records a payment already made from the bank — one submit takes it to paid and posts the ledger.
    Needs create + release + outcome rights (accountant / finance checker); the UTR (or the screenshot uploaded with it) is the evidence."""
    ref = (reference or '').strip()
    if len(ref_key(ref)) < 4 and not proof: raise bad('Enter the UTR / cheque no. or attach the payment screenshot', 'reference')
    if d.get('payDate') and d['payDate'] > business_date(): raise bad('Payment date cannot be in the future', 'payDate')
    p = vp_create(user, authz, entity, d, rows, adjustments)
    need(authz, p, 'release'); need(authz, p, 'outcome')
    if p.amount <= 0: raise bad('Enter the amount paid', 'onAccount')
    if po and po.vendor_id == p.vendor_id:
        VendorPayment.objects.filter(pk=p.pk).update(source_po=po)
        if advance_id: po.advances.filter(pk=advance_id, payment__isnull=True).update(payment=p)
    VendorPayment.objects.filter(pk=p.pk).update(status='approved', approved_at=timezone.now())
    audit('vendor_payment.recorded_paid', p, actor=user, reason=ref or 'screenshot')
    p.refresh_from_db()
    p = vp_release(user, authz, p, p.version, ref if len(ref_key(ref)) >= 4 else p.document_no, p.pay_date)
    p.refresh_from_db()
    return vp_outcome(user, authz, p, p.version, 'paid', p.pay_date)


def vp_transitions(p, authz, user):
    out = base_transitions(p, authz, user)
    if p.status in ('approved', 'failed') and authz.can(p.RESOURCE, 'release', p).allowed: out += ['release', 'void']
    if p.status == 'released' and authz.can(p.RESOURCE, 'outcome', p).allowed: out += ['paid', 'failed']
    return out
