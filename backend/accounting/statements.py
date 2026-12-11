"""AC-07 Profit & Loss, AC-09 Balance Sheet, AC-10 Cash Flow, AC-12 Expense Tracking and ⭐ project-wise P&L.

All figures come from posted voucher lines only (the same basis as the trial balance), grouped by the Schedule III statement
line of each account's group (inherited from the nearest parent). A signed snapshot freezes the figures; the balance sheet
cannot be signed while an account with a balance has no statement line.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from assets.services import need, stamp, flow, transitions as base_transitions
from core.models import Project
from core.services import DomainError, audit, business_date, check_version, next_document_no
from .models import AccountGroup, GlAccount, VoucherLine, Voucher, Z
from .services import r2, s2, bad, fy_start, RETAINED

PL_LINES = [('revenue_from_operations', 'Revenue from operations', 'income'), ('other_income', 'Other income', 'income'),
            ('cost_of_materials', 'Cost of materials consumed', 'expense'), ('subcontract_cost', 'Sub-contract & work cost', 'expense'),
            ('employee_benefits', 'Employee benefits expense', 'expense'), ('finance_costs', 'Finance costs', 'expense'),
            ('depreciation', 'Depreciation & amortisation', 'expense'), ('other_expenses', 'Other expenses', 'expense'), ('tax_expense', 'Tax expense', 'expense')]
BS_LINES = [  # (section, line, label)
    ('equity', 'equity_share_capital', 'Share capital'), ('equity', 'other_equity', 'Other equity (reserves & surplus)'),
    ('non_current_liabilities', 'long_term_borrowings', 'Long-term borrowings'), ('non_current_liabilities', 'other_non_current_liabilities', 'Other non-current liabilities'),
    ('current_liabilities', 'short_term_borrowings', 'Short-term borrowings'), ('current_liabilities', 'trade_payables', 'Trade payables'),
    ('current_liabilities', 'other_current_liabilities', 'Other current liabilities'), ('current_liabilities', 'short_term_provisions', 'Short-term provisions'),
    ('non_current_assets', 'ppe', 'Property, plant & equipment'), ('non_current_assets', 'cwip', 'Capital work-in-progress'),
    ('non_current_assets', 'non_current_investments', 'Non-current investments'), ('non_current_assets', 'long_term_loans_advances', 'Long-term loans & advances'),
    ('current_assets', 'inventories', 'Inventories'), ('current_assets', 'trade_receivables', 'Trade receivables'),
    ('current_assets', 'cash_and_equivalents', 'Cash & cash equivalents'), ('current_assets', 'short_term_loans_advances', 'Short-term loans & advances'),
    ('current_assets', 'other_current_assets', 'Other current assets')]
SECTIONS = {'equity': 'Equity', 'non_current_liabilities': 'Non-current liabilities', 'current_liabilities': 'Current liabilities',
            'non_current_assets': 'Non-current assets', 'current_assets': 'Current assets'}
# AC-10 default classification by statement line of the counter-account (AS 3 / Ind AS 7, non-financial company)
INVESTING = {'ppe', 'cwip', 'non_current_investments', 'long_term_loans_advances', 'other_income_investing'}
FINANCING = {'equity_share_capital', 'long_term_borrowings', 'short_term_borrowings', 'finance_costs'}


def line_map(entity):
    """account id → (statement line, nature, group name). Line inherited from the nearest group that has one."""
    groups = {g.pk: g for g in AccountGroup.objects.filter(entity=entity)}

    def line_of(g):
        while g:
            if g.line: return g.line
            g = groups.get(g.parent_id)
        return ''
    return {a.pk: (line_of(groups.get(a.group_id)), a.group.nature, a.group.name, a) for a in GlAccount.objects.filter(entity=entity).exclude(status='cancelled').select_related('group')}


def _period(entity, start, end, project_id=None):
    qs = VoucherLine.objects.filter(entity=entity, posted=True, on__range=(start, end))
    if project_id: qs = qs.filter(project_id=project_id)
    return {r['account_id']: (r['dr'] or Z, r['cr'] or Z) for r in qs.values('account_id').annotate(dr=Sum('debit'), cr=Sum('credit'))}


# ---- AC-07 P&L -----------------------------------------------------------------------------------------------------------
def pnl(entity, start, end, project_id=None):
    lm = line_map(entity)
    sums = _period(entity, start, end, project_id)
    lines = {k: {'line': k, 'label': lbl, 'nature': nat, 'amount': Z, 'accounts': []} for k, lbl, nat in PL_LINES}
    unclassified, tb_check = [], Z
    for aid, (dr, cr) in sums.items():
        line, nature, gname, a = lm.get(aid, ('', '', '', None))
        if nature not in ('income', 'expense'): continue
        amt = (cr - dr) if nature == 'income' else (dr - cr)
        tb_check += (cr - dr)
        if not amt: continue
        row = {'accountId': str(aid), 'code': a.code, 'name': a.name, 'amount': s2(amt)}
        if line in lines and lines[line]['nature'] == nature:
            lines[line]['amount'] += amt; lines[line]['accounts'].append(row)
        else:
            unclassified.append({**row, 'group': gname, 'nature': nature})
    inc = sum((l['amount'] for l in lines.values() if l['nature'] == 'income'), Z)
    exp = sum((l['amount'] for k, l in lines.items() if l['nature'] == 'expense' and k != 'tax_expense'), Z)
    tax = lines['tax_expense']['amount']
    un_net = sum(((Decimal(u['amount']) if u['nature'] == 'income' else -Decimal(u['amount'])) for u in unclassified), Z)
    profit = inc - exp - tax + un_net
    out = [{**l, 'amount': s2(l['amount']), 'accounts': sorted(l['accounts'], key=lambda x: x['code'])} for l in lines.values()]
    return {'from': start, 'to': end, 'projectId': project_id, 'lines': out, 'income': s2(inc), 'expenses': s2(exp), 'profitBeforeTax': s2(inc - exp + un_net),
            'tax': s2(tax), 'profit': s2(profit), 'unclassified': unclassified, 'trialBalanceProfit': s2(tb_check), 'reconciled': r2(tb_check) == r2(profit),
            'basis': 'Posted vouchers only (drafts, in-review journals and module postings still in exception excluded); accrual basis per approved posting policy.'}


def project_pnl(entity, start, end):
    """⭐ Project-wise P&L: income and cost by project (cost centre); lines without a project stay visible as head-office / unallocated."""
    lm = line_map(entity)
    qs = VoucherLine.objects.filter(entity=entity, posted=True, on__range=(start, end)).values('project_id', 'account_id').annotate(dr=Sum('debit'), cr=Sum('credit'))
    cols = ['revenue', 'materials', 'subcontract', 'employee', 'finance', 'depreciation', 'other']
    col_of = {'revenue_from_operations': 'revenue', 'other_income': 'revenue', 'cost_of_materials': 'materials', 'subcontract_cost': 'subcontract',
              'employee_benefits': 'employee', 'finance_costs': 'finance', 'depreciation': 'depreciation'}
    rows = defaultdict(lambda: {c: Z for c in cols})
    for r in qs:
        line, nature, _, a = lm.get(r['account_id'], ('', '', '', None))
        if nature not in ('income', 'expense'): continue
        amt = (r['cr'] or Z) - (r['dr'] or Z) if nature == 'income' else (r['dr'] or Z) - (r['cr'] or Z)
        rows[r['project_id']][col_of.get(line, 'revenue' if nature == 'income' else 'other')] += amt
    projects = {p.pk: p for p in Project.objects.filter(pk__in=[k for k in rows if k])}
    out = []
    for pid, v in rows.items():
        cost = sum((v[c] for c in cols if c != 'revenue'), Z)
        p = projects.get(pid)
        out.append({'projectId': str(pid) if pid else None, 'project': p.code if p else 'HO / unallocated', 'name': p.name if p else 'Not charged to a project',
                    **{c: s2(v[c]) for c in cols}, 'cost': s2(cost), 'profit': s2(v['revenue'] - cost),
                    'marginPct': s2((v['revenue'] - cost) * 100 / v['revenue']) if v['revenue'] else None})
    out.sort(key=lambda x: (x['projectId'] is None, x['project']))
    tot = {c: s2(sum((Decimal(x[c]) for x in out), Z)) for c in cols + ['cost', 'profit']}
    return {'from': start, 'to': end, 'rows': out, 'totals': tot, 'columns': cols}


# ---- AC-09 balance sheet -------------------------------------------------------------------------------------------------
def balance_sheet(entity, as_of):
    lm = line_map(entity)
    fy0 = fy_start(entity, as_of)
    qs = VoucherLine.objects.filter(entity=entity, posted=True, on__lte=as_of).values('account_id').annotate(dr=Sum('debit'), cr=Sum('credit'))
    lines = {k: {'section': sec, 'line': k, 'label': lbl, 'amount': Z, 'accounts': []} for sec, k, lbl in BS_LINES}
    unclassified, prior_pl, cur_pl = [], Z, Z
    pl_cur = {r['account_id']: (r['dr'] or Z, r['cr'] or Z) for r in VoucherLine.objects.filter(entity=entity, posted=True, on__range=(fy0, as_of))
              .values('account_id').annotate(dr=Sum('debit'), cr=Sum('credit'))}
    for r in qs:
        line, nature, gname, a = lm.get(r['account_id'], ('', '', '', None))
        dr, cr = r['dr'] or Z, r['cr'] or Z
        if nature in ('income', 'expense'):
            cdr, ccr = pl_cur.get(r['account_id'], (Z, Z))
            cur_pl += ccr - cdr
            prior_pl += (cr - dr) - (ccr - cdr)
            continue
        bal = (dr - cr) if nature == 'asset' else (cr - dr)
        if not bal: continue
        row = {'accountId': str(a.pk), 'code': a.code, 'name': a.name, 'amount': s2(bal)}
        if line in lines and ((nature == 'asset') == lines[line]['section'].endswith('assets')):
            lines[line]['amount'] += bal; lines[line]['accounts'].append(row)
        else:
            unclassified.append({**row, 'group': gname, 'nature': nature})
    # retained earnings rule: earlier years' P&L into reserves & surplus; current year shown as profit for the period
    oe = lines['other_equity']
    if prior_pl: oe['amount'] += prior_pl; oe['accounts'].append({'accountId': None, 'code': RETAINED, 'name': 'Surplus brought forward (earlier years)', 'amount': s2(prior_pl)})
    if cur_pl: oe['amount'] += cur_pl; oe['accounts'].append({'accountId': None, 'code': '', 'name': f'Profit / (loss) for the period from {fy0:%d %b %Y}', 'amount': s2(cur_pl)})
    secs = {}
    for sec in SECTIONS:
        ls = [{**l, 'amount': s2(l['amount']), 'accounts': sorted(l['accounts'], key=lambda x: x['code'])} for l in lines.values() if l['section'] == sec]
        secs[sec] = {'key': sec, 'label': SECTIONS[sec], 'lines': ls, 'total': s2(sum((Decimal(l['amount']) for l in ls), Z))}
    assets = sum((Decimal(secs[s]['total']) for s in ('non_current_assets', 'current_assets')), Z)
    eq_li = sum((Decimal(secs[s]['total']) for s in ('equity', 'non_current_liabilities', 'current_liabilities')), Z)
    un_a = sum((Decimal(u['amount']) for u in unclassified if u['nature'] == 'asset'), Z)
    un_l = sum((Decimal(u['amount']) for u in unclassified if u['nature'] != 'asset'), Z)
    return {'asOf': as_of, 'fyStart': fy0, 'sections': list(secs.values()), 'totalAssets': s2(assets), 'totalEquityLiabilities': s2(eq_li),
            'balanced': assets + un_a == eq_li + un_l, 'difference': s2((assets + un_a) - (eq_li + un_l)), 'unclassified': unclassified,
            'profitForPeriod': s2(cur_pl), 'basis': 'Schedule III (Division I) vertical format; posted vouchers only; profit for the period carried to reserves & surplus.'}


# ---- AC-10 cash flow (direct method from actual bank / cash postings) ------------------------------------------------------
def cash_flow(entity, start, end):
    lm = line_map(entity)
    cash = {aid for aid, (line, nature, _, a) in lm.items() if line == 'cash_and_equivalents' or a.kind in ('bank', 'cash')}

    def bal(upto):
        agg = VoucherLine.objects.filter(entity=entity, posted=True, account_id__in=cash, on__lte=upto).aggregate(d=Sum('debit'), c=Sum('credit'))
        return (agg['d'] or Z) - (agg['c'] or Z)
    opening, closing = bal(start - timedelta(days=1)), bal(end)
    vids = VoucherLine.objects.filter(entity=entity, posted=True, account_id__in=cash, on__range=(start, end)).values_list('voucher_id', flat=True).distinct()
    acts = {k: defaultdict(lambda: Z) for k in ('operating', 'investing', 'financing')}
    transfers, unknown = [], []
    for v in Voucher.objects.filter(pk__in=set(vids)).prefetch_related('lines'):
        ls = [L for L in v.lines.all() if L.posted]
        others = [L for L in ls if L.account_id not in cash]
        if not others:
            transfers.append({'voucherId': str(v.pk), 'voucherNo': v.document_no, 'date': v.voucher_date, 'amount': s2(sum((L.debit for L in ls), Z)), 'narrative': v.narrative})
            continue
        for L in others:
            line, nature, gname, a = lm.get(L.account_id, ('', '', '', None))
            flow_amt = L.credit - L.debit  # cash in when the counter-account is credited
            act = 'investing' if line in INVESTING else 'financing' if line in FINANCING else 'operating'
            label = a.name if a else 'Unknown'
            if not line:
                unknown.append({'voucherId': str(v.pk), 'voucherNo': v.document_no, 'account': f'{a.code} {a.name}' if a else '?', 'amount': s2(flow_amt)})
                label = f'Unclassified · {label}'
            acts[act][label] += flow_amt
    out, net = [], Z
    for k in ('operating', 'investing', 'financing'):
        items = [{'label': lbl, 'amount': s2(v)} for lbl, v in sorted(acts[k].items(), key=lambda x: -abs(x[1])) if v]
        t = sum(acts[k].values(), Z); net += t
        out.append({'key': k, 'label': f'Cash flow from {k} activities', 'items': items, 'total': s2(t)})
    return {'from': start, 'to': end, 'activities': out, 'netFlow': s2(net), 'opening': s2(opening), 'closing': s2(closing),
            'ties': opening + net == closing, 'difference': s2(closing - opening - net), 'internalTransfers': transfers, 'unclassified': unknown,
            'basis': 'Direct method from posted bank / cash lines; the counter-account\'s statement line decides operating / investing (PPE, CWIP, investments, long-term advances) / financing (capital, borrowings, finance costs). Transfers between own bank / cash accounts are excluded from net movement.'}


# ---- AC-12 expense tracking ----------------------------------------------------------------------------------------------
def expenses(entity, start, end, project_id=None, account_id=None, source=None):
    lm = line_map(entity)
    exp_ids = [aid for aid, (_, nature, _, _) in lm.items() if nature == 'expense']
    qs = VoucherLine.objects.filter(entity=entity, posted=True, on__range=(start, end), account_id__in=exp_ids).select_related('voucher', 'account', 'project')
    if project_id == 'none': qs = qs.filter(project__isnull=True)
    elif project_id: qs = qs.filter(project_id=project_id)
    if account_id: qs = qs.filter(account_id=account_id)
    if source: qs = qs.filter(voucher__source_type=source) if source != 'manual' else qs.filter(voucher__kind__in=['manual', 'opening', 'reversal'])
    rows, by_src, by_acct, by_proj, missing = [], defaultdict(lambda: Z), defaultdict(lambda: Z), defaultdict(lambda: Z), 0
    for L in qs.order_by('on', 'voucher__document_no')[:5000]:
        v, amt = L.voucher, L.debit - L.credit
        src = v.source_type or ('reversal' if v.kind == 'reversal' else 'manual')
        rows.append({'id': str(L.pk), 'date': L.on, 'voucherId': str(v.pk), 'voucherNo': v.document_no, 'source': src, 'sourceRef': v.source_ref, 'sourceLink': v.source_link,
                     'sourceKey': v.source_key, 'account': f'{L.account.code} {L.account.name}', 'accountId': str(L.account_id), 'project': L.project.code if L.project_id else None,
                     'line': lm.get(L.account_id, ('',))[0], 'amount': s2(amt), 'narrative': L.narration or v.narrative,
                     'dimensionMissing': not L.project_id and L.account.requires_project})
        by_src[src] += amt; by_acct[f'{L.account.code} {L.account.name}'] += amt; by_proj[L.project.code if L.project_id else 'HO / unallocated'] += amt
        if not L.project_id: missing += 1
    return {'from': start, 'to': end, 'rows': rows, 'total': s2(sum((Decimal(r['amount']) for r in rows), Z)), 'withoutProject': missing,
            'bySource': [{'source': k, 'amount': s2(v)} for k, v in sorted(by_src.items())], 'byAccount': [{'account': k, 'amount': s2(v)} for k, v in sorted(by_acct.items())],
            'byProject': [{'project': k, 'amount': s2(v)} for k, v in sorted(by_proj.items())], 'duplicates': duplicate_paths(entity, start, end)}


def duplicate_paths(entity, start, end):
    """One expense per unique source: a staff claim reimbursed through payroll must not also be settled by bank (and vice versa);
    the same supplier / contractor document must not reach the books through two different vouchers."""
    from hr.payroll_models import PayrollInputUse
    out = []
    settled = set(Voucher.objects.filter(entity=entity, source_key__startswith='expense-claim:', status='posted').values_list('source_key', flat=True))
    claim_ids = {k.split(':')[1] for k in settled}
    for u in PayrollInputUse.objects.filter(source_key__startswith='CLM:', run__entity=entity).select_related('run'):
        cid = u.source_key.split(':')[1]
        if cid in claim_ids: out.append({'kind': 'claim', 'ref': cid, 'message': f'Claim paid by bank and also included in payroll {u.run.document_no}'})
    seen = defaultdict(set)
    for v in Voucher.objects.filter(entity=entity, kind='system', status='posted', voucher_date__range=(start, end)).exclude(source_ref='').only('source_ref', 'source_type', 'source_key', 'document_no'):
        if v.source_type in ('procurement_ap', 'contractor_ap') and (':post' in v.source_key or v.source_key.endswith(':posted')):
            seen[(v.source_type, v.source_ref)].add(v.document_no)
    for (st, ref), vs in seen.items():
        if len(vs) > 1: out.append({'kind': st, 'ref': ref, 'message': f'{ref} recognised by {len(vs)} vouchers: {", ".join(sorted(vs))}'})
    return out


# ---- signed statement snapshots ------------------------------------------------------------------------------------------
KINDS = {'pnl': 'Profit & Loss', 'bs': 'Balance Sheet', 'cf': 'Cash Flow Statement', 'project_pnl': 'Project-wise P&L'}


def compute(kind, entity, start, end, project_id=None):
    if kind == 'pnl': return pnl(entity, start, end, project_id)
    if kind == 'bs': return balance_sheet(entity, end)
    if kind == 'cf': return cash_flow(entity, start, end)
    if kind == 'project_pnl': return project_pnl(entity, start, end)
    raise bad('Unknown statement', 'kind')


def _json(d):
    import json
    from django.core.serializers.json import DjangoJSONEncoder
    return json.loads(json.dumps(d, cls=DjangoJSONEncoder))


def _gate(o):
    d = compute(o.kind, o.entity, o.period_start, o.period_end, o.project_id)
    if o.kind == 'bs' and d['unclassified']:
        raise DomainError(f'{len(d["unclassified"])} account(s) with a balance have no statement line — map their groups first', code='UNCLASSIFIED_ACCOUNTS', status=409)
    if o.kind == 'bs' and not d['balanced']: raise DomainError(f'Assets and equity + liabilities differ by ₹{d["difference"]}', code='NOT_BALANCED', status=409)
    if o.kind == 'cf' and not d['ties']: raise DomainError(f'Opening + net flow ≠ closing by ₹{d["difference"]}', code='NOT_BALANCED', status=409)
    if o.kind == 'pnl' and not d['reconciled']: raise DomainError('P&L does not reconcile to the trial balance', code='NOT_BALANCED', status=409)
    from .models import Voucher as V
    if V.objects.filter(entity=o.entity, status='in_review', voucher_date__lte=o.period_end).exists():
        raise DomainError('Journals dated in this period are still awaiting approval', code='JOURNALS_PENDING', status=409)
    o.data = _json(d)
    o.generated_at = timezone.now()


@transaction.atomic
def statement_create(user, authz, entity, kind, start, end, project_id=None, note=''):
    from .models import FinancialStatement
    if kind not in KINDS: raise bad('Choose a statement', 'kind')
    if kind == 'bs': start = fy_start(entity, end)
    if start > end: raise bad('From must be on or before To', 'from')
    if end > business_date(): raise bad('Statements are prepared up to today', 'to')
    o = FinancialStatement(org_id=entity.org_id, entity=entity, kind=kind, period_start=start, period_end=end, project_id=project_id or None, note=(note or '')[:500],
                           created_by=user, updated_by=user)
    need(authz, o, 'create_draft')
    o.data = _json(compute(kind, entity, start, end, project_id))
    o.generated_at = timezone.now()
    o.document_no = next_document_no(entity, FinancialStatement.DOC_TYPE, end)
    o.save()
    audit('financial_statement.create', o, actor=user)
    return o


@transaction.atomic
def statement_transition(user, authz, o, version, action, note=''):
    from .models import FinancialStatement
    o = FinancialStatement.objects.select_for_update().select_related('entity').get(pk=o.pk)
    check_version(o, version)
    o.updated_by = user
    if action == 'refresh':
        need(authz, o, 'edit_draft')
        if o.status not in ('draft', 'returned'): raise DomainError('A signed statement is never recalculated — prepare a new one', code='INVALID_TRANSITION', status=409)
        o.data = _json(compute(o.kind, o.entity, o.period_start, o.period_end, o.project_id)); o.generated_at = timezone.now()
        return stamp(o, user, 'refresh')
    return flow(user, authz, o, action, note, on_submit=_gate, on_approve=_gate)


def statement_transitions(o, authz, user):
    out = base_transitions(o, authz, user)
    if o.status in ('draft', 'returned') and authz.can(o.RESOURCE, 'edit_draft', o).allowed: out.append('refresh')
    return out
