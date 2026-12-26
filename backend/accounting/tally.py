"""TL-01 Tally Excel export (E2E-08: BridgeLink ledger is authoritative, Tally a controlled export target).

draft batch (posted vouchers of the period not yet in a live batch) → dry run (ledger mapping, module-posting exceptions,
journals in review) → submit → finance checker freezes (rows + control totals snapshotted with stable voucher IDs) →
Excel download (identical on every re-export) → Tally import acknowledgement per voucher → reconciliation. Anything posted
later, or rejected by Tally, goes into a delta batch; a voucher is never in two live batches.
"""
import hashlib
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from assets.services import need, stamp, flow, transitions as base_transitions
from core.services import DomainError, audit, business_date, check_version, next_document_no
from .models import GlAccount, Voucher, VoucherLine, SourceEvent, Z
from .services import r2, s2, bad
from .statements import line_map
from . import xlsx

TALLY_GROUP = {'equity_share_capital': 'Capital Account', 'other_equity': 'Reserves & Surplus', 'long_term_borrowings': 'Loans (Liability)',
               'other_non_current_liabilities': 'Loans (Liability)', 'short_term_borrowings': 'Bank OD A/c', 'trade_payables': 'Sundry Creditors',
               'other_current_liabilities': 'Current Liabilities', 'short_term_provisions': 'Provisions', 'ppe': 'Fixed Assets', 'cwip': 'Fixed Assets',
               'non_current_investments': 'Investments', 'long_term_loans_advances': 'Loans & Advances (Asset)', 'inventories': 'Stock-in-Hand',
               'trade_receivables': 'Sundry Debtors', 'cash_and_equivalents': 'Bank Accounts', 'short_term_loans_advances': 'Loans & Advances (Asset)',
               'other_current_assets': 'Current Assets', 'revenue_from_operations': 'Sales Accounts', 'other_income': 'Indirect Incomes',
               'cost_of_materials': 'Purchase Accounts', 'subcontract_cost': 'Direct Expenses', 'employee_benefits': 'Indirect Expenses',
               'finance_costs': 'Indirect Expenses', 'depreciation': 'Indirect Expenses', 'other_expenses': 'Indirect Expenses', 'tax_expense': 'Indirect Expenses'}
KIND_GROUP = {'tax': 'Duties & Taxes', 'cash': 'Cash-in-Hand', 'bank': 'Bank Accounts'}


def uid(v): return f'BL-{v.entity.code}-{str(v.pk)[:8].upper()}'


def vtype(lines, cash_ids):
    cash = [L for L in lines if L.account_id in cash_ids]
    if not cash: return 'Journal'
    if len(cash) == len(lines): return 'Contra'
    net = sum((L.debit - L.credit for L in cash), Z)
    return 'Receipt' if net > 0 else 'Payment'


def checksum(v, lines):
    base = '|'.join([str(v.pk), str(v.voucher_date), s2(v.debit_total)] + [f'{L.account_id}:{s2(L.debit)}:{s2(L.credit)}:{L.project_id or ""}' for L in lines])
    return hashlib.sha256(base.encode()).hexdigest()[:16]


def suggest_mappings(user, authz, entity, overwrite=False):
    from .models import TallyLedgerMap
    if not authz.check('tally_export', 'create_draft', entity_id=entity.pk).allowed: raise DomainError('Not permitted', code='FORBIDDEN', status=403)
    lm, made = line_map(entity), 0
    for aid, (line, nature, gname, a) in lm.items():
        m = TallyLedgerMap.objects.filter(account=a).first()
        if m and not overwrite: continue
        grp = KIND_GROUP.get(a.kind) or TALLY_GROUP.get(line) or ('Indirect Expenses' if nature == 'expense' else 'Indirect Incomes' if nature == 'income' else 'Suspense A/c')
        TallyLedgerMap.objects.update_or_create(account=a, defaults={'entity': entity, 'tally_name': a.name[:200], 'tally_group': grp, 'updated_by': user})
        made += 1
    audit('tally.mapping_suggest', entity, actor=user, object_type='core.legalentity', object_id=entity.pk, org_id=entity.org_id, data={'mapped': made})
    return made


def dry_run(b):
    """Blocking problems before freeze: missing ledger mapping, module postings still in exception, journals awaiting approval."""
    from .models import TallyLedgerMap
    items = list(b.items.filter(live=True).select_related('voucher'))
    used = set(VoucherLine.objects.filter(voucher_id__in=[i.voucher_id for i in items]).values_list('account_id', flat=True))
    mapped = set(TallyLedgerMap.objects.filter(account_id__in=used).exclude(tally_name='').values_list('account_id', flat=True))
    missing = [{'accountId': str(a.pk), 'code': a.code, 'name': a.name} for a in GlAccount.objects.filter(pk__in=used - mapped).order_by('code')]
    ex = SourceEvent.objects.filter(entity=b.entity, status__in=['pending', 'exception'], on__range=(b.period_start, b.period_end))
    rev = Voucher.objects.filter(entity=b.entity, status='in_review', voucher_date__range=(b.period_start, b.period_end)).count()
    dr = sum((i.voucher.debit_total for i in items), Z)
    errors = ([{'code': 'MISSING_MAPPING', 'message': f'{len(missing)} ledger(s) have no Tally ledger name'}] if missing else []) + \
             ([{'code': 'POSTING_EXCEPTIONS', 'message': f'{ex.count()} module posting(s) of this period are not in the books'}] if ex.exists() else []) + \
             ([{'code': 'JOURNALS_PENDING', 'message': f'{rev} journal(s) of this period await approval'}] if rev else []) + \
             ([{'code': 'EMPTY', 'message': 'No new posted vouchers in this period'}] if not items else [])
    return {'vouchers': len(items), 'debit': s2(dr), 'credit': s2(sum((i.voucher.credit_total for i in items), Z)), 'missingMappings': missing,
            'postingExceptions': [{'ref': e.doc_ref, 'error': e.error_code or e.status, 'source': e.source_type} for e in ex[:50]], 'journalsPending': rev,
            'errors': errors, 'ok': not errors, 'at': timezone.now().isoformat()}


@transaction.atomic
def batch_create(user, authz, entity, start, end, note=''):
    from .models import TallyBatch, TallyBatchItem
    if start > end or end > business_date(): raise bad('Choose a period up to today', 'to')
    b = TallyBatch(org_id=entity.org_id, entity=entity, period_start=start, period_end=end, note=(note or '')[:500], created_by=user, updated_by=user)
    need(authz, b, 'create_draft')
    prior = TallyBatch.objects.filter(entity=entity, status__in=['approved', 'exported', 'acknowledged'], period_start__lte=end, period_end__gte=start).order_by('-created_at').first()
    b.kind, b.base = ('delta', prior) if prior else ('full', None)
    b.document_no = next_document_no(entity, TallyBatch.DOC_TYPE, end)
    b.save()
    taken = TallyBatchItem.objects.filter(live=True, voucher__entity=entity).values_list('voucher_id', flat=True)
    vs = Voucher.objects.filter(entity=entity, status__in=['posted', 'reversed'], voucher_date__range=(start, end)).exclude(pk__in=taken).exclude(source_type='tally').order_by('voucher_date', 'document_no')
    for v in vs:
        try:
            with transaction.atomic(): TallyBatchItem.objects.create(batch=b, voucher=v, voucher_uid=uid(v))
        except IntegrityError: pass  # taken by a concurrent batch
    b.dry_run = dry_run(b)
    b.save(update_fields=['dry_run'])
    audit('tally_export.create', b, actor=user, data={'vouchers': b.dry_run['vouchers'], 'kind': b.kind})
    return b


def _freeze_rows(b):
    from .models import TallyLedgerMap
    lm = line_map(b.entity)
    cash = {aid for aid, (line, nature, _, a) in lm.items() if a.kind in ('bank', 'cash') or line == 'cash_and_equivalents'}
    maps = {m.account_id: m for m in TallyLedgerMap.objects.filter(entity=b.entity)}
    ctrl = {'vouchers': 0, 'lines': 0, 'debit': Z, 'credit': Z, 'byType': {}}
    for it in b.items.filter(live=True).select_related('voucher').order_by('voucher__voucher_date', 'voucher__document_no'):
        v = it.voucher
        ls = list(v.lines.select_related('account', 'project').order_by('seq'))
        t = vtype(ls, cash)
        it.vtype, it.checksum = t, checksum(v, ls)
        it.lines = [{'ledger': maps[L.account_id].tally_name, 'group': maps[L.account_id].tally_group, 'code': L.account.code, 'drcr': 'Dr' if L.debit else 'Cr',
                     'amount': s2(L.debit or L.credit), 'costCentre': L.project.code if L.project_id else ''} for L in ls]
        it.save(update_fields=['vtype', 'checksum', 'lines'])
        ctrl['vouchers'] += 1; ctrl['lines'] += len(ls); ctrl['debit'] += v.debit_total; ctrl['credit'] += v.credit_total
        ctrl['byType'][t] = ctrl['byType'].get(t, 0) + 1
    b.control = {**ctrl, 'debit': s2(ctrl['debit']), 'credit': s2(ctrl['credit'])}


def _gate(b):
    b.dry_run = dry_run(b)
    if not b.dry_run['ok']: raise DomainError('; '.join(e['message'] for e in b.dry_run['errors']), code='DRY_RUN_FAILED', status=409)


def _freeze(b):
    _gate(b)
    _freeze_rows(b)
    b.frozen_at = timezone.now()


@transaction.atomic
def batch_transition(user, authz, b, version, action, note=''):
    from .models import TallyBatch
    b = TallyBatch.objects.select_for_update().select_related('entity').get(pk=b.pk)
    check_version(b, version)
    b.updated_by = user
    if action == 'refresh':
        need(authz, b, 'edit_draft')
        if b.status not in ('draft', 'returned'): raise DomainError('A frozen batch is never recalculated — make a delta batch', code='INVALID_TRANSITION', status=409)
        b.dry_run = dry_run(b)
        return stamp(b, user, 'dry_run')
    out = flow(user, authz, b, action, note, on_submit=_gate, on_approve=_freeze,
               on_close=lambda o, outcome: o.items.update(live=False) if outcome in ('rejected', 'cancelled') else None)
    return out


def export_file(user, authz, b):
    """Excel batch: Vouchers (one row per ledger line, stable voucher IDs), Ledgers, Control totals. Same bytes on every re-export."""
    need(authz, b, 'export')
    if b.status not in ('approved', 'exported', 'acknowledged'): raise DomainError('Freeze the batch (finance checker) before exporting', code='NOT_FROZEN', status=409)
    head = ['Voucher ID', 'Date', 'Voucher Type', 'Voucher No', 'Ledger', 'Ledger Group', 'Dr/Cr', 'Amount', 'Cost Centre', 'Narration', 'Checksum']
    rows, ledgers = [head], {}
    for it in b.items.filter(live=True).select_related('voucher').order_by('voucher__voucher_date', 'voucher__document_no'):
        v = it.voucher
        for L in it.lines:
            rows.append([it.voucher_uid, v.voucher_date, it.vtype, v.document_no, L['ledger'], L['group'], L['drcr'], Decimal(L['amount']), L['costCentre'], v.narrative[:250], it.checksum])
            ledgers[L['ledger']] = (L['group'], L['code'])
    c = b.control
    control = [['Control', 'Value'], ['Batch', b.document_no], ['Company', b.entity.name], ['Period', f'{b.period_start:%d-%m-%Y} to {b.period_end:%d-%m-%Y}'],
               ['Batch type', 'Delta' if b.kind == 'delta' else 'Full'], ['Base batch', b.base.document_no if b.base_id else ''], ['Vouchers', c.get('vouchers', 0)],
               ['Lines', c.get('lines', 0)], ['Total debit', Decimal(c.get('debit', '0'))], ['Total credit', Decimal(c.get('credit', '0'))],
               ['Frozen at', b.frozen_at.strftime('%d-%m-%Y %H:%M') if b.frozen_at else '']] + [[f'{k} vouchers', n] for k, n in sorted(c.get('byType', {}).items())]
    data = xlsx.workbook([('Vouchers', rows), ('Ledgers', [['Tally Ledger', 'Under Group', 'BridgeLink Code']] + [[k, g, cd] for k, (g, cd) in sorted(ledgers.items())]),
                          ('Control', control)])
    from .models import TallyBatch
    with transaction.atomic():
        x = TallyBatch.objects.select_for_update().get(pk=b.pk)
        x.export_count += 1
        x.exported_at = x.exported_at or timezone.now()
        if x.status == 'approved': x.status = 'exported'
        x.save(update_fields=['export_count', 'exported_at', 'status'])
        audit('tally_export.download', x, actor=user, data={'count': x.export_count})
    return data, f'{b.document_no.replace("/", "-")}.xlsx'


@transaction.atomic
def acknowledge(user, authz, b, version, tally_ref, rejected=None, tally_nos=None):
    """Record Tally's import result. Rejected vouchers leave this batch (live=False) and go into the next delta batch."""
    from .models import TallyBatch
    b = TallyBatch.objects.select_for_update().get(pk=b.pk)
    need(authz, b, 'acknowledge')
    check_version(b, version)
    if b.status != 'exported': raise DomainError('Acknowledge an exported batch', code='INVALID_TRANSITION', status=409)
    if not (tally_ref or '').strip(): raise bad('Enter the Tally import reference / log', 'tallyRef')
    rej = {r['voucherUid']: r.get('reason', '')[:300] for r in rejected or []}
    nos = tally_nos or {}
    items = {i.voucher_uid: i for i in b.items.filter(live=True)}
    unknown = [u for u in list(rej) + list(nos) if u not in items]
    if unknown: raise bad(f'Not in this batch: {", ".join(unknown[:5])}', 'rejected')
    acc_dr = Z
    for u, it in items.items():
        if u in rej:
            it.status, it.error, it.live = 'rejected', rej[u] or 'Rejected by Tally', False
        else:
            it.status, it.tally_no = 'accepted', str(nos.get(u, ''))[:60]
            acc_dr += it.voucher.debit_total
        it.save(update_fields=['status', 'error', 'live', 'tally_no'])
    b.status, b.ack_ref, b.ack_at, b.ack_by = 'acknowledged', tally_ref.strip()[:200], timezone.now(), user
    b.reconciliation = {'accepted': len(items) - len(rej), 'rejected': len(rej), 'acceptedDebit': s2(acc_dr), 'controlDebit': b.control.get('debit'),
                        'ties': not rej and s2(acc_dr) == b.control.get('debit')}
    return stamp(b, user, 'acknowledge', tally_ref, {'rejected': len(rej)})


def batch_transitions(b, authz, user):
    out = base_transitions(b, authz, user)
    if b.status in ('draft', 'returned') and authz.can(b.RESOURCE, 'edit_draft', b).allowed: out.append('refresh')
    if b.status in ('approved', 'exported', 'acknowledged') and authz.can(b.RESOURCE, 'export', b).allowed: out.append('export')
    if b.status == 'exported' and authz.can(b.RESOURCE, 'acknowledge', b).allowed: out.append('acknowledge')
    return out
