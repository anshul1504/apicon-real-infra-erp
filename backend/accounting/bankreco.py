"""AC-05 bank reconciliation: statement import with row fingerprints (re-import never disturbs a match), 1:1 and split
suggestions, clerk-proposed / checker-accepted matches, reversal with reason, and a monthly BRS that must tie before lock."""
import csv
import hashlib
import io
import re
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import combinations

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from assets.services import need, stamp, flow, transitions as base_transitions
from core.services import DomainError, Forbidden, audit, business_date, check_version, next_document_no
from .models import (GlAccount, VoucherLine, Voucher, BankStatement, BankStatementLine, BankMatch, BankMatchItem, BankReconciliation, Z)
from .services import r2, s2, bad, month_bounds

WINDOW = 10  # days either side for suggestions
FEE_WORDS = re.compile(r'\b(CHG|CHGS|CHARGES?|FEE|FEES|COMMISSION|COMM|GST ON|SMS|AMC|DEBIT CARD|PENAL|INT\.? ?DR|INTEREST DEBIT)\b', re.I)
INT_WORDS = re.compile(r'\b(INT\.? ?CR|INTEREST CREDIT|INT PAID|INTEREST)\b', re.I)
ALIASES = {
    'date': ['date', 'txn date', 'transaction date', 'tran date', 'posting date', 'trans date'],
    'value_date': ['value date', 'value dt', 'valuedate'],
    'description': ['description', 'narration', 'particulars', 'remarks', 'details', 'transaction remarks', 'transaction details'],
    'reference': ['reference', 'ref', 'ref no', 'ref no.', 'chq / ref no', 'chq/ref no', 'cheque no', 'chq no', 'chq./ref.no.', 'utr', 'utr no', 'reference no'],
    'withdrawal': ['withdrawal', 'withdrawals', 'debit', 'dr', 'withdrawal amt', 'withdrawal amount', 'debit amount', 'withdrawal (dr)'],
    'deposit': ['deposit', 'deposits', 'credit', 'cr', 'deposit amt', 'deposit amount', 'credit amount', 'deposit (cr)'],
    'balance': ['balance', 'closing balance', 'running balance', 'balance (inr)'],
}


def _bank(entity_id, account_id):
    a = GlAccount.objects.filter(pk=account_id, entity_id=entity_id, kind__in=['bank', 'cash']).first()
    if not a: raise bad('Choose a bank account of this company', 'accountId')
    return a


def _date(v):
    v = (v or '').strip()
    for f in ('%d-%m-%Y', '%d/%m/%Y', '%Y-%m-%d', '%d-%b-%Y', '%d %b %Y', '%d/%m/%y', '%d-%m-%y', '%d-%b-%y', '%d.%m.%Y'):
        try: return datetime.strptime(v, f).date()
        except ValueError: pass
    return None


def _amt(v):
    v = (v or '').replace(',', '').replace('₹', '').strip()
    if v.upper().endswith(('CR', 'DR')): v = v[:-2].strip()
    if not v or v == '-': return Z
    try: return r2(Decimal(v))
    except InvalidOperation: raise ValueError(v)


def _norm(s): return re.sub(r'\s+', ' ', (s or '').strip().upper())


def parse(content):
    """CSV with a header row (bank exports vary: date / narration / ref / withdrawal / deposit / balance)."""
    text = content.decode('utf-8-sig', errors='replace') if isinstance(content, bytes) else content
    rows = list(csv.reader(io.StringIO(text)))
    head_i = next((i for i, r in enumerate(rows[:30]) if any(c.strip().lower() in ALIASES['date'] for c in r)), None)
    if head_i is None: raise DomainError('No header row with a Date column found', code='VALIDATION_FAILED', field_errors={'file': ['Unrecognised format']})
    head = [c.strip().lower() for c in rows[head_i]]
    col = {k: next((head.index(a) for a in al if a in head), None) for k, al in ALIASES.items()}
    if col['withdrawal'] is None and col['deposit'] is None: raise DomainError('Need Withdrawal / Deposit (or Debit / Credit) columns', field_errors={'file': ['No amount columns']})
    out, errors = [], []
    for n, r in enumerate(rows[head_i + 1:], start=head_i + 2):
        if not any(c.strip() for c in r): continue
        g = lambda k: r[col[k]] if col[k] is not None and col[k] < len(r) else ''
        d = _date(g('date'))
        if not d:
            if out and not g('withdrawal') and not g('deposit'): continue  # footer / totals
            errors.append(f'Row {n}: unreadable date "{g("date")}"'); continue
        try: w, dep, bal = _amt(g('withdrawal')), _amt(g('deposit')), (_amt(g('balance')) if g('balance').strip() else None)
        except ValueError as e:
            errors.append(f'Row {n}: unreadable amount "{e}"'); continue
        if (w > 0) == (dep > 0):
            errors.append(f'Row {n}: needs exactly one of withdrawal / deposit'); continue
        out.append({'txn_date': d, 'value_date': _date(g('value_date')), 'description': g('description').strip()[:300], 'reference': g('reference').strip()[:100],
                    'withdrawal': w, 'deposit': dep, 'balance': bal})
    if errors: raise DomainError(f'{len(errors)} row(s) could not be read — nothing imported', code='VALIDATION_FAILED', field_errors={'file': errors[:20]})
    if not out: raise DomainError('The file has no transactions', field_errors={'file': ['Empty']})
    return out


def fingerprint(account_id, row, nth):
    base = '|'.join([str(account_id), row['txn_date'].isoformat(), s2(row['withdrawal']), s2(row['deposit']), _norm(row['reference']),
                     _norm(row['description']), s2(row['balance']) if row['balance'] is not None else '', str(nth)])
    return hashlib.sha256(base.encode()).hexdigest()


@transaction.atomic
def import_statement(user, authz, entity, account_id, file_name, content):
    """Idempotent per row: identical rows already imported (same fingerprint) are skipped and keep their match."""
    if not authz.check('bank_reconciliation', 'create_draft', entity_id=entity.pk).allowed: raise Forbidden('Not permitted to import bank statements')
    acc = _bank(entity.pk, account_id)
    rows = parse(content)
    st = BankStatement.objects.create(org_id=entity.org_id, entity=entity, account=acc, file_name=(file_name or 'statement.csv')[:200], imported_by=user,
                                      rows_total=len(rows), date_from=min(r['txn_date'] for r in rows), date_to=max(r['txn_date'] for r in rows))
    seen, new, dup = Counter(), 0, 0
    for r in rows:
        k = (r['txn_date'], r['withdrawal'], r['deposit'], _norm(r['reference']), _norm(r['description']), r['balance'])
        seen[k] += 1
        fp = fingerprint(acc.pk, r, seen[k])
        try:
            with transaction.atomic():
                BankStatementLine.objects.create(entity=entity, account=acc, statement=st, fingerprint=fp, **r)
                new += 1
        except IntegrityError:
            dup += 1
    st.rows_new, st.rows_duplicate = new, dup
    st.save(update_fields=['rows_new', 'rows_duplicate'])
    audit('bank_statement.import', acc, actor=user, data={'file': st.file_name, 'rows': len(rows), 'new': new, 'duplicates': dup})
    return st


# ---- ledger side ---------------------------------------------------------------------------------------------------------
def _signed_line(L): return L.debit - L.credit  # + money in (deposit), − money out


def _signed_stmt(s): return s.deposit - s.withdrawal


def open_ledger(account, upto=None):
    qs = VoucherLine.objects.filter(account=account, posted=True).exclude(bank_items__active=True).select_related('voucher')
    if upto: qs = qs.filter(on__lte=upto)
    return qs.order_by('on', 'voucher__document_no')


def open_statement(account, upto=None):
    qs = BankStatementLine.objects.filter(account=account, match__isnull=True)
    if upto: qs = qs.filter(txn_date__lte=upto)
    return qs.order_by('txn_date', 'id')


def _compact(s): return re.sub(r'[^A-Z0-9]', '', (s or '').upper())


def _refs(L):
    """Everything a bank narration could quote for this ledger line: voucher / source numbers and the UTR on the source document."""
    from sales.models import ClientReceipt
    from .models import VendorPayment
    v = L.voucher
    parts = [v.source_ref, v.narrative, v.document_no, L.narration]
    if v.source_type == 'receivable' and v.source_ref:
        parts += list(ClientReceipt.objects.filter(entity_id=v.entity_id, document_no=v.source_ref).values_list('bank_ref', flat=True))
    vp = VendorPayment.objects.filter(voucher_id=v.pk).first()
    if vp: parts += [vp.clearing_ref] + list(vp.attempts.values_list('reference', flat=True))
    return _compact(' '.join(p or '' for p in parts))


def _ref_hit(stmt, txt):
    toks = [_compact(t) for t in re.split(r'[\s/|,;]+', f'{stmt.reference} {stmt.description}')]
    whole = _compact(stmt.reference)
    return (len(whole) >= 6 and whole in txt) or any(len(t) >= 6 and t in txt for t in toks)


def suggest(account, limit=50):
    """1:1 (same amount and direction, date within ±10 days; bank reference first) and split matches (2–3 lines ↔ 1)."""
    stmts = list(open_statement(account)[:400])
    ledger = list(open_ledger(account)[:600])
    refs = {L.pk: _refs(L) for L in ledger}
    used_s, used_l, out = set(), set(), []
    for s in stmts:
        amt = _signed_stmt(s)
        cands = [L for L in ledger if L.pk not in used_l and _signed_line(L) == amt and abs((L.on - s.txn_date).days) <= WINDOW]
        if not cands: continue
        cands.sort(key=lambda L: (not _ref_hit(s, refs[L.pk]), abs((L.on - s.txn_date).days)))
        L = cands[0]
        used_s.add(s.pk); used_l.add(L.pk)
        out.append({'kind': 'one', 'statementIds': [str(s.pk)], 'ledgerIds': [str(L.pk)], 'amount': s2(abs(amt)), 'referenceMatch': _ref_hit(s, refs[L.pk]),
                    'statement': [_srow(s)], 'ledger': [_lrow(L)]})
        if len(out) >= limit: return out
    for s in stmts:  # one statement line = several ledger lines (e.g. one bank transfer paying several bills)
        if s.pk in used_s: continue
        amt = _signed_stmt(s)
        pool = [L for L in ledger if L.pk not in used_l and abs((L.on - s.txn_date).days) <= WINDOW and (_signed_line(L) > 0) == (amt > 0)][:14]
        hit = next((c for n in (2, 3) for c in combinations(pool, n) if sum(_signed_line(x) for x in c) == amt), None)
        if hit:
            used_s.add(s.pk); used_l.update(x.pk for x in hit)
            out.append({'kind': 'split', 'statementIds': [str(s.pk)], 'ledgerIds': [str(x.pk) for x in hit], 'amount': s2(abs(amt)), 'referenceMatch': False,
                        'statement': [_srow(s)], 'ledger': [_lrow(x) for x in hit]})
    for L in ledger:  # several statement lines = one ledger line (bank split a credit)
        if L.pk in used_l: continue
        amt = _signed_line(L)
        pool = [s for s in stmts if s.pk not in used_s and abs((L.on - s.txn_date).days) <= WINDOW and (_signed_stmt(s) > 0) == (amt > 0)][:14]
        hit = next((c for n in (2, 3) for c in combinations(pool, n) if sum(_signed_stmt(x) for x in c) == amt), None)
        if hit:
            used_l.add(L.pk); used_s.update(x.pk for x in hit)
            out.append({'kind': 'split', 'statementIds': [str(x.pk) for x in hit], 'ledgerIds': [str(L.pk)], 'amount': s2(abs(amt)), 'referenceMatch': False,
                        'statement': [_srow(x) for x in hit], 'ledger': [_lrow(L)]})
    return out[:limit]


def exceptions(account):
    """Statement lines with no ledger counterpart that look like bank charges / interest — need a journal before matching."""
    out = []
    for s in open_statement(account)[:400]:
        txt = f'{s.description} {s.reference}'
        k = 'fee' if s.withdrawal and FEE_WORDS.search(txt) else 'interest' if s.deposit and INT_WORDS.search(txt) else None
        if k: out.append({**_srow(s), 'exception': k})
    return out


def _srow(s):
    return {'id': str(s.pk), 'date': s.txn_date.isoformat(), 'description': s.description, 'reference': s.reference, 'withdrawal': s2(s.withdrawal), 'deposit': s2(s.deposit),
            'balance': s2(s.balance) if s.balance is not None else None, 'matchId': str(s.match_id) if s.match_id else None}


def _lrow(L):
    v = L.voucher
    return {'id': str(L.pk), 'date': L.on.isoformat(), 'voucherId': str(v.pk), 'voucherNo': v.document_no, 'narrative': v.narrative, 'sourceRef': v.source_ref,
            'sourceLink': v.source_link, 'debit': s2(L.debit), 'credit': s2(L.credit)}


def _locked(account, on):
    return BankReconciliation.objects.filter(account=account, status='approved', period_start__lte=on, period_end__gte=on).exists()


# ---- matches -------------------------------------------------------------------------------------------------------------
@transaction.atomic
def match_create(user, authz, entity, account_id, statement_ids, ledger_ids, note=''):
    if not authz.check('bank_reconciliation', 'match', entity_id=entity.pk).allowed: raise Forbidden('Not permitted to match bank lines')
    acc = GlAccount.objects.select_for_update().get(pk=_bank(entity.pk, account_id).pk)
    ss = list(BankStatementLine.objects.select_for_update().filter(pk__in=statement_ids, account=acc))
    ls = list(VoucherLine.objects.select_for_update().filter(pk__in=ledger_ids, account=acc, posted=True))
    if len(ss) != len(set(statement_ids)) or len(ls) != len(set(ledger_ids)) or not ss or not ls:
        raise bad('Choose statement and ledger lines of this bank account', 'statementIds')
    if any(s.match_id for s in ss): raise DomainError('A statement line is already matched', code='ALREADY_MATCHED', status=409)
    if BankMatchItem.objects.filter(voucher_line__in=ls, active=True).exists(): raise DomainError('A ledger line is already matched', code='ALREADY_MATCHED', status=409)
    st, lt = sum(_signed_stmt(s) for s in ss), sum(_signed_line(L) for L in ls)
    if st != lt:
        raise DomainError(f'Statement ₹{s2(st)} and ledger ₹{s2(lt)} differ by ₹{s2(st - lt)} — post a journal for the bank charge / difference first',
                          code='MATCH_DIFFERENCE', status=409)
    cleared = max(s.txn_date for s in ss)
    if _locked(acc, cleared) or any(_locked(acc, L.on) for L in ls): raise DomainError('That month is reconciled and locked', code='RECONCILIATION_LOCKED', status=409)
    m = BankMatch.objects.create(org_id=entity.org_id, entity=entity, account=acc, kind='one' if len(ss) == len(ls) == 1 else 'split', amount=abs(st),
                                 cleared_on=cleared, note=(note or '')[:500], proposed_by=user)
    BankStatementLine.objects.filter(pk__in=[s.pk for s in ss]).update(match=m)
    BankMatchItem.objects.bulk_create([BankMatchItem(match=m, voucher_line=L) for L in ls])
    audit('bank_match.propose', acc, actor=user, data={'match': str(m.pk), 'amount': s2(m.amount)})
    return m


@transaction.atomic
def match_accept(user, authz, m, ids=None):
    m = BankMatch.objects.select_for_update().get(pk=m.pk)
    if not authz.check('bank_reconciliation', 'approve', entity_id=m.entity_id).allowed: raise Forbidden('Not permitted to accept matches')
    if m.status != 'proposed': raise DomainError('Only a proposed match is accepted', code='INVALID_TRANSITION', status=409)
    if m.proposed_by_id == user.pk: raise Forbidden('The person who proposed a match cannot accept it')
    m.status, m.accepted_by, m.accepted_at = 'accepted', user, timezone.now()
    m.save()
    _mark_sources(user, m)
    audit('bank_match.accept', m.account, actor=user, data={'match': str(m.pk)})
    return m


def _mark_sources(user, m):
    """A matched receipt / vendor payment shows as bank-reconciled in its own module too."""
    from sales.models import ClientReceipt
    from .models import VendorPayment
    ref = ', '.join(s.reference or s.description[:40] for s in m.statement_lines.all())[:200] or 'Bank statement'
    for it in m.items.select_related('voucher_line__voucher'):
        v = it.voucher_line.voucher
        ev = getattr(v, 'source_event', None)
        if ev and ev.source_type == 'receivable' and ev.source_key.startswith('receipt:') and ev.source_key.endswith(':post'):
            ClientReceipt.objects.filter(pk=ev.source_key.split(':')[1], reconciled_on__isnull=True).update(reconciled_on=m.cleared_on, statement_ref=ref, reconciled_by=user)
        VendorPayment.objects.filter(voucher=v, reconciled_on__isnull=True).update(reconciled_on=m.cleared_on)


@transaction.atomic
def match_reverse(user, authz, m, reason):
    """Undo a wrong match with an audit trail; the lines become open again. Not inside a locked month."""
    m = BankMatch.objects.select_for_update().get(pk=m.pk)
    can_check = authz.check('bank_reconciliation', 'approve', entity_id=m.entity_id).allowed
    if m.status == 'reversed': raise DomainError('Already reversed', code='INVALID_TRANSITION', status=409)
    if m.status == 'accepted' and not can_check: raise Forbidden('Only a checker reverses an accepted match')
    if m.status == 'proposed' and not (can_check or m.proposed_by_id == user.pk): raise Forbidden('Not permitted')
    if not (reason or '').strip(): raise bad('Record why the match is wrong', 'reason')
    if _locked(m.account, m.cleared_on) or any(_locked(m.account, it.voucher_line.on) for it in m.items.select_related('voucher_line')):
        raise DomainError('That month is reconciled and locked — reopen the reconciliation first', code='RECONCILIATION_LOCKED', status=409)
    was = m.status
    m.status, m.reversed_by, m.reversed_at, m.reverse_reason = 'reversed', user, timezone.now(), reason.strip()[:500]
    m.save()
    m.statement_lines.update(match=None)
    m.items.update(active=False)
    if was == 'accepted':
        from sales.models import ClientReceipt
        from .models import VendorPayment
        vids = [it.voucher_line.voucher_id for it in m.items.select_related('voucher_line')]
        VendorPayment.objects.filter(voucher_id__in=vids).update(reconciled_on=None)
        for v in Voucher.objects.filter(pk__in=vids).select_related('source_event'):
            ev = getattr(v, 'source_event', None)
            if ev and ev.source_key.startswith('receipt:') and ev.source_key.endswith(':post'):
                ClientReceipt.objects.filter(pk=ev.source_key.split(':')[1]).update(reconciled_on=None, statement_ref='', reconciled_by=None)
    audit('bank_match.reverse', m.account, actor=user, reason=reason, data={'match': str(m.pk), 'was': was})
    return m


@transaction.atomic
def charge_journal(user, authz, entity, statement_id, account_id, narrative=''):
    """Draft journal for a bank charge / interest line (Dr charges Cr bank, or Dr bank Cr income) — approved as any JV, then matched."""
    from .services import jv_create
    s = BankStatementLine.objects.select_related('account').filter(pk=statement_id, entity=entity, match__isnull=True).first()
    if not s: raise bad('Choose an unmatched statement line', 'statementId')
    other = GlAccount.objects.filter(pk=account_id, entity=entity).first()
    if not other: raise bad('Choose the charges / interest account', 'accountId')
    amt = s.withdrawal or s.deposit
    rows = ([{'accountId': str(other.pk), 'debit': amt, 'credit': Z, 'narration': s.description[:200]}, {'accountId': str(s.account_id), 'debit': Z, 'credit': amt, 'narration': s.reference}]
            if s.withdrawal else
            [{'accountId': str(s.account_id), 'debit': amt, 'credit': Z, 'narration': s.reference}, {'accountId': str(other.pk), 'debit': Z, 'credit': amt, 'narration': s.description[:200]}])
    return jv_create(user, authz, entity, {'voucher_date': s.txn_date, 'narrative': (narrative or f'Bank {"charges" if s.withdrawal else "interest"} · {s.description}')[:500]}, rows)


# ---- monthly BRS ---------------------------------------------------------------------------------------------------------
def compute(account, start, end, statement_balance):
    """Book balance vs statement balance with the items in transit — the BRS ties when the difference is nil."""
    agg = VoucherLine.objects.filter(account=account, posted=True, on__lte=end).aggregate(d=Sum('debit'), c=Sum('credit'))
    book = (agg['d'] or Z) - (agg['c'] or Z)
    accepted_upto = Q(bank_items__active=True, bank_items__match__status='accepted', bank_items__match__cleared_on__lte=end)
    uncleared = VoucherLine.objects.filter(account=account, posted=True, on__lte=end).exclude(accepted_upto).select_related('voucher')
    in_transit_pay = [L for L in uncleared if L.credit > 0]   # issued, not yet debited by the bank
    in_transit_rec = [L for L in uncleared if L.debit > 0]    # deposited, not yet credited by the bank
    stmt_only = BankStatementLine.objects.filter(account=account, txn_date__lte=end).filter(Q(match__isnull=True) | ~Q(match__status='accepted') | Q(match__cleared_on__gt=end))
    sb_dr = sum((s.withdrawal for s in stmt_only), Z)  # bank debited, not in books (charges etc.)
    sb_cr = sum((s.deposit for s in stmt_only), Z)     # bank credited, not in books
    pay, rec = sum((L.credit for L in in_transit_pay), Z), sum((L.debit for L in in_transit_rec), Z)
    expected = book + pay - rec - sb_dr + sb_cr
    cleared = BankMatch.objects.filter(account=account, status='accepted', cleared_on__range=(start, end)).aggregate(n=Sum('amount'))['n'] or Z
    proposed = BankMatch.objects.filter(account=account, status='proposed', cleared_on__lte=end).count()
    return {'bookBalance': s2(book), 'statementBalance': s2(statement_balance), 'unpresentedPayments': s2(pay), 'uncreditedReceipts': s2(rec),
            'bankDebitsNotInBooks': s2(sb_dr), 'bankCreditsNotInBooks': s2(sb_cr), 'adjustedBalance': s2(expected),
            'difference': s2(r2(statement_balance) - expected), 'clearedTotal': s2(cleared), 'proposedMatches': proposed,
            'items': {'unpresented': [_lrow(L) for L in in_transit_pay][:200], 'uncredited': [_lrow(L) for L in in_transit_rec][:200],
                      'statementOnly': [_srow(s) for s in stmt_only[:200]]}}


def statement_balance_on(account, end):
    s = BankStatementLine.objects.filter(account=account, txn_date__lte=end, balance__isnull=False).order_by('-txn_date', '-statement__at', '-id').first()
    return s.balance if s else None


@transaction.atomic
def brs_create(user, authz, entity, account_id, month, statement_balance=None):
    acc = _bank(entity.pk, account_id)
    start, end = month_bounds(month)
    o = BankReconciliation(org_id=entity.org_id, entity=entity, account=acc, period_start=start, period_end=end, created_by=user, updated_by=user,
                           statement_balance=Z)
    need(authz, o, 'create_draft')
    if end > business_date(): raise bad('Reconcile a month after it ends', 'month')
    bal = r2(statement_balance) if statement_balance is not None else statement_balance_on(acc, end)
    if bal is None: raise bad('Enter the statement closing balance (the imported statement has no balance column)', 'statementBalance')
    if BankReconciliation.objects.filter(account=acc, period_start=start).exclude(status__in=['cancelled', 'rejected', 'reopened']).exists():
        raise DomainError('A reconciliation for this account and month already exists', code='DUPLICATE', status=409)
    o.statement_balance = bal
    _refresh(o)
    o.document_no = next_document_no(entity, BankReconciliation.DOC_TYPE, end)
    o.save()
    audit('bank_reconciliation.create', o, actor=user)
    return o


def _refresh(o):
    c = compute(o.account, o.period_start, o.period_end, o.statement_balance)
    o.book_balance, o.cleared_total, o.difference, o.snapshot = Decimal(c['bookBalance']), Decimal(c['clearedTotal']), Decimal(c['difference']), c
    return c


def _tie(o):
    c = _refresh(o)
    if c['proposedMatches']: raise DomainError(f'{c["proposedMatches"]} proposed match(es) still need a checker', code='MATCHES_PENDING', status=409)
    if Decimal(c['difference']) != 0: raise DomainError(f'The BRS does not tie — difference ₹{c["difference"]}', code='NOT_RECONCILED', status=409)


@transaction.atomic
def brs_transition(user, authz, o, version, action, note=''):
    o = BankReconciliation.objects.select_for_update().get(pk=o.pk)
    check_version(o, version)
    o.updated_by = user
    if action == 'refresh':
        need(authz, o, 'edit_draft')
        if o.status not in ('draft', 'returned'): raise DomainError('Only a draft is refreshed', code='INVALID_TRANSITION', status=409)
        _refresh(o)
        return stamp(o, user, 'refresh')
    if action == 'reopen':
        need(authz, o, 'approve')
        if o.status != 'approved': raise DomainError('Only a locked reconciliation is reopened', code='INVALID_TRANSITION', status=409)
        if not (note or '').strip(): raise bad('Record the reason', 'note')
        later = BankReconciliation.objects.filter(account=o.account, status='approved', period_start__gt=o.period_start).exists()
        if later: raise DomainError('Reopen the later month first', code='LATER_PERIOD_LOCKED', status=409)
        o.status, o.reopen_reason = 'reopened', note.strip()[:500]
        return stamp(o, user, 'reopen', note)
    return flow(user, authz, o, action, note, on_submit=_tie, on_approve=lambda x: _tie(x))


def brs_transitions(o, authz, user):
    out = base_transitions(o, authz, user)
    if o.status in ('draft', 'returned') and authz.can(o.RESOURCE, 'edit_draft', o).allowed: out.append('refresh')
    if o.status == 'approved' and authz.can(o.RESOURCE, 'approve', o).allowed: out.append('reopen')
    return out
