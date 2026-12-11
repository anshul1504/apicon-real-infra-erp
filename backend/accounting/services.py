"""Phase E ledger services — chart, posting policy, periods, source-event posting, journals and trial balance.

Invariants
- Only posted vouchers carry ledger lines; a posted voucher is balanced, dated in an open period and never edited.
- One voucher per source key (DB unique) — a module event is recognised exactly once; one posted opening per entity.
- Every system posting goes through the finance-approved posting policy; an unmapped key, a closed account, a missing
  project dimension or a locked period leaves the event as a visible exception with nothing posted.
- Corrections are reversals (linked both ways); system vouchers are corrected in their source module.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from assets.services import need, stamp, flow, with_precheck, transitions as base_transitions, editable, who, EDITABLE
from core.models import LegalEntity, Project
from core.services import DomainError, Forbidden, audit, business_date, check_version, fiscal_year, next_document_no
from .models import (AccountGroup, GlAccount, FiscalPeriod, PostingPolicy, Voucher, VoucherLine, SourceEvent, Z, NATURES, DEBIT_NATURES,
                     ACCOUNT_KINDS, STATEMENT_LINES)

D2 = Decimal('0.01')
def r2(v): return Decimal(v or 0).quantize(D2)
def s2(v): return f'{r2(v)}'
def bad(msg, field, code='VALIDATION_FAILED', status=422): return DomainError(msg, code=code, status=status, field_errors={field: [msg]})


# ---- default chart (Schedule III, construction contractor) ---------------------------------------------------------------
# code, name, nature, parent, statement, line
GROUPS = [
    ('EQ', 'Shareholders\' funds', 'equity', None, 'bs', ''),
    ('EQ-SC', 'Share capital', 'equity', 'EQ', 'bs', 'equity_share_capital'),
    ('EQ-RS', 'Reserves & surplus', 'equity', 'EQ', 'bs', 'other_equity'),
    ('LI', 'Liabilities', 'liability', None, 'bs', ''),
    ('LI-LTB', 'Long-term borrowings', 'liability', 'LI', 'bs', 'long_term_borrowings'),
    ('LI-STB', 'Short-term borrowings (CC / OD)', 'liability', 'LI', 'bs', 'short_term_borrowings'),
    ('LI-TP', 'Trade payables', 'liability', 'LI', 'bs', 'trade_payables'),
    ('LI-DT', 'Duties & taxes', 'liability', 'LI', 'bs', 'other_current_liabilities'),
    ('LI-OCL', 'Other current liabilities', 'liability', 'LI', 'bs', 'other_current_liabilities'),
    ('LI-PRV', 'Short-term provisions', 'liability', 'LI', 'bs', 'short_term_provisions'),
    ('AS', 'Assets', 'asset', None, 'bs', ''),
    ('AS-PPE', 'Property, plant & equipment', 'asset', 'AS', 'bs', 'ppe'),
    ('AS-CWIP', 'Capital work in progress', 'asset', 'AS', 'bs', 'cwip'),
    ('AS-INV', 'Inventories', 'asset', 'AS', 'bs', 'inventories'),
    ('AS-TR', 'Trade receivables', 'asset', 'AS', 'bs', 'trade_receivables'),
    ('AS-CB', 'Cash & bank balances', 'asset', 'AS', 'bs', 'cash_and_equivalents'),
    ('AS-LA', 'Loans & advances', 'asset', 'AS', 'bs', 'short_term_loans_advances'),
    ('AS-OCA', 'Other current assets (taxes, retention, deposits)', 'asset', 'AS', 'bs', 'other_current_assets'),
    ('IN', 'Income', 'income', None, 'pl', ''),
    ('IN-OPS', 'Revenue from operations', 'income', 'IN', 'pl', 'revenue_from_operations'),
    ('IN-OTH', 'Other income', 'income', 'IN', 'pl', 'other_income'),
    ('EX', 'Expenses', 'expense', None, 'pl', ''),
    ('EX-MAT', 'Cost of materials consumed', 'expense', 'EX', 'pl', 'cost_of_materials'),
    ('EX-SUB', 'Sub-contract & work cost', 'expense', 'EX', 'pl', 'subcontract_cost'),
    ('EX-EMP', 'Employee benefits expense', 'expense', 'EX', 'pl', 'employee_benefits'),
    ('EX-FIN', 'Finance costs', 'expense', 'EX', 'pl', 'finance_costs'),
    ('EX-DEP', 'Depreciation', 'expense', 'EX', 'pl', 'depreciation'),
    ('EX-OTH', 'Other expenses (site & admin)', 'expense', 'EX', 'pl', 'other_expenses'),
]
RETAINED = '1100'
# code, name, group, kind, manual posting allowed, project required
ACCOUNTS = [
    ('1000', 'Equity share capital', 'EQ-SC', 'ledger', True, False),
    (RETAINED, 'Retained earnings (surplus in P&L)', 'EQ-RS', 'control', False, False),
    ('2000', 'Sundry creditors — material suppliers', 'LI-TP', 'payable', False, False),
    ('2010', 'Sundry creditors — sub-contractors', 'LI-TP', 'payable', False, False),
    ('2020', 'Retention payable — suppliers', 'LI-OCL', 'payable', False, False),
    ('2021', 'Retention payable — sub-contractors', 'LI-OCL', 'payable', False, False),
    ('2100', 'GST output payable', 'LI-DT', 'tax', True, False),
    ('2110', 'TDS payable — contractors & suppliers (194C / 194Q)', 'LI-DT', 'tax', True, False),
    ('2111', 'TDS payable — salary (192)', 'LI-DT', 'tax', True, False),
    ('2120', 'PF payable', 'LI-DT', 'tax', True, False),
    ('2121', 'ESI payable', 'LI-DT', 'tax', True, False),
    ('2122', 'Profession tax payable', 'LI-DT', 'tax', True, False),
    ('2200', 'Net salary payable', 'LI-OCL', 'control', False, False),
    ('2210', 'Mobilisation advance from client', 'LI-OCL', 'ledger', True, False),
    ('2220', 'Client on-account receipts', 'LI-OCL', 'control', False, False),
    ('2230', 'Other recoveries from staff (payable)', 'LI-OCL', 'ledger', True, False),
    ('2300', 'Provision for expenses', 'LI-PRV', 'ledger', True, False),
    ('2400', 'Cash credit / overdraft', 'LI-STB', 'bank', True, False),
    ('3000', 'Plant, machinery & equipment', 'AS-PPE', 'ledger', True, False),
    ('3010', 'Accumulated depreciation', 'AS-PPE', 'control', False, False),
    ('3100', 'Capital work in progress', 'AS-CWIP', 'ledger', True, False),
    ('3200', 'Construction material inventory', 'AS-INV', 'control', False, False),
    ('3300', 'Client receivable (running bills)', 'AS-TR', 'receivable', False, False),
    ('3310', 'Retention receivable from client', 'AS-OCA', 'receivable', False, False),
    ('3320', 'Security deposit with client', 'AS-OCA', 'receivable', True, False),
    ('3400', 'Bank — main current account', 'AS-CB', 'bank', True, False),
    ('3401', 'Bank payment clearing', 'AS-CB', 'control', True, False),
    ('3402', 'Bank receipt clearing', 'AS-CB', 'control', True, False),
    ('3410', 'Cash in hand (site imprest)', 'AS-CB', 'cash', True, False),
    ('3500', 'Staff loans & advances', 'AS-LA', 'control', False, False),
    ('3510', 'Advances to sub-contractors', 'AS-LA', 'control', False, False),
    ('3600', 'Input CGST', 'AS-OCA', 'tax', True, False),
    ('3601', 'Input SGST', 'AS-OCA', 'tax', True, False),
    ('3602', 'Input IGST', 'AS-OCA', 'tax', True, False),
    ('3603', 'Input GST — sub-contract services', 'AS-OCA', 'tax', True, False),
    ('3610', 'TDS receivable (income tax, 194C by client)', 'AS-OCA', 'tax', True, False),
    ('3611', 'GST TDS credit receivable (s.51)', 'AS-OCA', 'tax', True, False),
    ('4000', 'Contract revenue (govt works)', 'IN-OPS', 'ledger', True, True),
    ('4100', 'Interest on staff loans', 'IN-OTH', 'ledger', True, False),
    ('4110', 'Other income', 'IN-OTH', 'ledger', True, False),
    ('5000', 'Material consumed at site', 'EX-MAT', 'ledger', True, True),
    ('5100', 'Sub-contract work cost', 'EX-SUB', 'ledger', True, True),
    ('5110', 'Recoveries from sub-contractors', 'EX-SUB', 'ledger', True, False),
    ('5200', 'Salaries & wages', 'EX-EMP', 'ledger', True, False),
    ('5210', 'Employer PF contribution', 'EX-EMP', 'ledger', True, False),
    ('5211', 'Employer ESI contribution', 'EX-EMP', 'ledger', True, False),
    ('5220', 'Staff travel & reimbursements', 'EX-EMP', 'ledger', True, False),
    ('5300', 'BOCW labour cess (1 %)', 'EX-OTH', 'ledger', True, False),
    ('5400', 'Interest & bank charges', 'EX-FIN', 'ledger', True, False),
    ('5500', 'Depreciation', 'EX-DEP', 'ledger', True, False),
    ('5900', 'Site & administrative expenses', 'EX-OTH', 'ledger', True, False),
    ('5910', 'Client deductions & recoveries', 'EX-OTH', 'ledger', True, False),
]
# module posting key → account code (E2E-07 proposed map; finance signs it off before anything posts)
DEFAULT_RULES = [
    # procurement AP (PR-10 material bills)
    ('goods_grni', '3200', 'Material bill goods value (GRN accrual off: inventory on invoice)'), ('input_cgst', '3600', ''), ('input_sgst', '3601', ''),
    ('input_igst', '3602', ''), ('vendor_payable', '2000', ''), ('retention_payable', '2020', 'Supplier retention'),
    ('withholding_payable', '2110', 'TDS on purchase bills'),
    # contractor AP (WK bills / settlements)
    ('CONTRACT_WORK_COST', '5100', ''), ('INPUT_GST', '3603', ''), ('CONTRACTOR_PAYABLE', '2010', ''), ('RETENTION_PAYABLE', '2021', ''),
    ('TDS_PAYABLE', '2110', ''), ('CONTRACTOR_ADVANCE', '3510', ''), ('CONTRACT_RECOVERIES', '5110', ''), ('BANK_CLEARING', '3401', ''),
    # client billing (SL certificates / receipts)
    ('Client receivable', '3300', ''), ('Retention receivable', '3310', ''), ('Security deposit receivable', '3320', ''),
    ('TDS receivable (income tax)', '3610', ''), ('GST TDS credit receivable', '3611', ''), ('Labour cess expense', '5300', ''),
    ('Contract revenue', '4000', ''), ('GST output payable', '2100', ''), ('Client on-account credit', '2220', ''),
    ('Mobilisation advance (liability)', '2210', ''), ('Other client recoveries', '5910', ''), ('Bank · *', '3400', 'Any client receipt bank label'),
    # payroll, loans, claims (HR)
    ('SALARY_AND_WAGES', '5200', ''), ('STAFF_REIMBURSEMENTS', '5220', ''), ('EMPLOYER_PF_CONTRIBUTION', '5210', ''),
    ('EMPLOYER_ESI_CONTRIBUTION', '5211', ''), ('NET_SALARY_PAYABLE', '2200', ''), ('PF_PAYABLE', '2120', ''), ('ESI_PAYABLE', '2121', ''),
    ('PROFESSION_TAX_PAYABLE', '2122', ''), ('TDS_PAYABLE_SALARY', '2111', ''), ('EMPLOYEE_LOANS_ADVANCES', '3500', ''),
    ('OTHER_RECOVERIES', '2230', ''), ('BANK_PAYMENT_CLEARING', '3401', ''), ('BANK_RECEIPT_CLEARING', '3402', ''),
    ('INTEREST_ON_STAFF_LOANS', '4100', ''),
    # stores consumption (PR issues / returns, stock-count adjustments) and plant fuel / spares (MC) — own stock only
    ('INVENTORY', '3200', 'Stock value out of stores'), ('MATERIAL_CONSUMED', '5000', 'Material issued to site, net of returns'),
    ('PLANT_RUNNING_COST', '5000', 'Fuel and spare parts issued to machines'), ('STOCK_ADJUSTMENT', '5900', 'Stock-count shortage / excess'),
    # assets (AS-01 capitalisation, AS-04 disposal, AS-05 depreciation)
    ('FIXED_ASSET_COST', '3000', ''), ('ASSET_ACQUISITION_CLEARING', '3200', 'Asset bought through a material bill moves out of inventory'),
    ('DEPRECIATION', '5500', ''), ('ACCUMULATED_DEPRECIATION', '3010', ''), ('ASSET_DISPOSAL_PROCEEDS', '3402', 'Sale proceeds to be received in bank'),
    ('ASSET_DISPOSAL_GAIN', '4110', ''), ('ASSET_DISPOSAL_LOSS', '5900', ''),
    # departmental labour wages (LB-05 / LB-06)
    ('LABOUR_WAGES', '5200', 'Direct-pay site labour'), ('LABOUR_WAGES_PAYABLE', '2200', 'Net wages payable to workers'),
    ('LABOUR_ADVANCE_RECOVERY', '3500', ''), ('CASH_IN_HAND', '3410', 'Cash wage payments'),
]


def with_default_rules(entity, rules):
    """A policy revision keeps every signed mapping and proposes the standard account for module keys added since (finance still signs)."""
    have = {r['key'] for r in rules}
    accts = {a.code: a for a in GlAccount.objects.filter(entity=entity).exclude(status='cancelled')}
    extra = [{'key': k, 'accountId': str(accts[c].pk), 'accountCode': c, 'note': n or 'Proposed default for a new module posting key'}
             for k, c, n in DEFAULT_RULES if k not in have and c in accts]
    return list(rules) + extra


def books_ready(entity): return AccountGroup.objects.filter(entity=entity).exists()


@transaction.atomic
def install_chart(user, authz, entity):
    """Installs the default group tree and accounts (approved, audited) and a DRAFT posting policy for finance sign-off."""
    if not authz.check('gl_account', 'configure', entity_id=entity.pk).allowed: raise Forbidden('Not permitted to set up the books')
    LegalEntity.objects.select_for_update().get(pk=entity.pk)
    if books_ready(entity): raise DomainError('Books are already set up for this company', code='ALREADY_SET_UP', status=409)
    groups = {}
    for i, (code, name, nature, parent, st, line) in enumerate(GROUPS):
        groups[code] = AccountGroup.objects.create(org_id=entity.org_id, entity=entity, code=code, name=name, nature=nature, parent=groups.get(parent),
                                                   statement=st, line=line, sort=i, created_by=user)
    now = timezone.now()
    accts = {}
    for code, name, g, kind, manual, proj in ACCOUNTS:
        a = GlAccount(org_id=entity.org_id, entity=entity, code=code, name=name, group=groups[g], kind=kind, posting_allowed=manual,
                      requires_project=proj, is_system=True, status='approved', approved_at=now, created_by=user, updated_by=user)
        a.document_no = f'GL-{entity.code}-{code}'
        a.save()
        accts[code] = a
    pol = PostingPolicy(org_id=entity.org_id, entity=entity, effective_from=date(2020, 4, 1), created_by=user, updated_by=user,
                        notes='Default map proposed by BridgeLink — finance checker must sign off before any module event posts (E2E-07).',
                        rules=[{'key': k, 'accountId': str(accts[c].pk), 'accountCode': c, 'note': n} for k, c, n in DEFAULT_RULES])
    pol.document_no = next_document_no(entity, PostingPolicy.DOC_TYPE)
    pol.save()
    audit('accounting.chart_install', entity, actor=user, object_type='core.legalentity', object_id=entity.pk, org_id=entity.org_id,
          data={'groups': len(groups), 'accounts': len(accts), 'policy': pol.document_no})
    return pol


# ---- AC-02 groups ---------------------------------------------------------------------------------------------------------
def leaf(g): return not g.children.exists()


def group_save(user, authz, entity, d, g=None):
    if not authz.check('gl_account', 'configure', entity_id=entity.pk).allowed: raise Forbidden('Not permitted to change the group tree')
    if g:
        g = AccountGroup.objects.select_for_update().get(pk=g.pk)
        check_version(g, d.pop('expected_version', None))
    else:
        g = AccountGroup(org_id=entity.org_id, entity=entity, created_by=user)
    new = g._state.adding
    parent = d.pop('parent') if 'parent' in d else g.parent
    for k in ('code', 'name', 'nature', 'statement', 'line', 'sort', 'is_active'):
        if k in d: setattr(g, k, d[k])
    g.code = (g.code or '').strip().upper()
    g.name = (g.name or '').strip()
    if not g.code: raise bad('Enter the group code', 'code')
    if not g.name: raise bad('Enter the group name', 'name')
    if parent:
        if parent.entity_id != entity.pk: raise bad('Parent belongs to another company', 'parentId')
        g.nature = parent.nature
        g.statement = parent.statement
        # acyclic: walking up from the new parent must never reach this group
        node = parent
        while node:
            if not new and node.pk == g.pk: raise bad('This parent would create a loop in the group tree', 'parentId', code='GROUP_CYCLE', status=409)
            node = node.parent
        if parent.accounts.exclude(status='cancelled').exists(): raise bad('The parent group holds accounts — choose a group without accounts', 'parentId')
    g.parent = parent
    if g.nature not in NATURES: raise bad('Choose the nature', 'nature')
    g.statement = 'pl' if g.nature in ('income', 'expense') else 'bs'
    if g.line and g.line not in STATEMENT_LINES[g.statement]: raise bad('This statement line does not fit the group nature', 'line')
    if not new and not g.is_active and GlAccount.objects.filter(group=g, status='approved', closed_from__isnull=True).exists():
        raise bad('Close or move the open accounts before deactivating the group', 'isActive')
    if not new and AccountGroup.objects.filter(pk=g.pk).exclude(nature=g.nature).exists() and (g.accounts.exists() or g.children.exists()):
        raise bad('Nature cannot change once the group has accounts or sub-groups', 'nature')
    g.version = 1 if new else g.version + 1
    try:
        with transaction.atomic(): g.save()
    except IntegrityError: raise bad('This group code already exists', 'code', code='DUPLICATE', status=409)
    audit('accounting.group_save', g, actor=user, object_type='accounting.accountgroup', object_id=g.pk, org_id=g.org_id)
    return g


def group_path(g):
    out = []
    while g:
        out.insert(0, g.name)
        g = g.parent
    return out


# ---- AC-01 accounts -------------------------------------------------------------------------------------------------------
def _account_validate(a):
    a.code = (a.code or '').strip().upper()
    a.name = (a.name or '').strip()
    if not a.code: raise bad('Enter the account code', 'code')
    if not a.name: raise bad('Enter the account name', 'name')
    if not a.group_id or a.group.entity_id != a.entity_id: raise bad('Choose a group of this company', 'groupId')
    if not a.group.is_active: raise bad('This group is inactive', 'groupId')
    if a.group.children.exists(): raise bad('Choose a lowest-level group (it has sub-groups)', 'groupId')
    if a.kind not in ACCOUNT_KINDS: raise bad('Choose the account type', 'kind')
    if a.kind in ('bank', 'cash') and a.group.nature not in ('asset', 'liability'): raise bad('Bank / cash accounts sit under assets or borrowings', 'groupId')
    if a.kind == 'bank':
        if not a.bank_name: raise bad('Enter the bank name', 'bankName')
        if a.bank_account_last4 and not (len(a.bank_account_last4) == 4 and a.bank_account_last4.isdigit()): raise bad('Last 4 digits only', 'bankAccountLast4')
    if a.ifsc and not (len(a.ifsc) == 11 and a.ifsc[4] == '0'): raise bad('Enter a valid IFSC', 'ifsc')
    if a.requires_project and a.group.nature not in ('income', 'expense'): raise bad('Only income / expense accounts carry a project dimension', 'requiresProject')
    dup = GlAccount.objects.filter(entity_id=a.entity_id, code=a.code).exclude(status='cancelled').exclude(pk=a.pk).first()
    if dup: raise bad(f'Code {a.code} is already used by {dup.name}', 'code', code='DUPLICATE', status=409)


FIELDS = ['code', 'name', 'kind', 'posting_allowed', 'requires_project', 'bank_name', 'bank_account_last4', 'ifsc', 'description']


def account_create(user, authz, entity, d):
    a = GlAccount(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user)
    need(authz, a, 'create_draft')
    for k in FIELDS + ['group']:
        if k in d: setattr(a, k, d[k])
    _account_validate(a)
    a.document_no = next_document_no(entity, GlAccount.DOC_TYPE)
    try:
        with transaction.atomic(): a.save()
    except IntegrityError: raise bad('This code already exists', 'code', code='DUPLICATE', status=409)
    audit('gl_account.create', a, actor=user)
    return a


@transaction.atomic
def account_update(user, authz, a, version, d):
    a = GlAccount.objects.select_for_update().get(pk=a.pk)
    editable(user, authz, a, version)
    for k in FIELDS + ['group']:
        if k in d: setattr(a, k, d[k])
    _account_validate(a)
    return stamp(a, user, 'update')


@transaction.atomic
def account_transition(user, authz, a, version, action, note):
    a = GlAccount.objects.select_for_update().get(pk=a.pk)
    check_version(a, version)
    return flow(user, authz, a, action, note, on_submit=_account_validate)


def has_postings(a): return VoucherLine.objects.filter(account=a).exists()


@transaction.atomic
def account_close(user, authz, a, version, closed_from, reason):
    """Prospective close: postings dated on / after the date are refused; history stays."""
    a = GlAccount.objects.select_for_update().get(pk=a.pk)
    need(authz, a, 'close')
    check_version(a, version)
    if a.status != 'approved': raise DomainError('Only an open (approved) account can be closed', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise bad('Record why the account is closed', 'reason')
    if closed_from < business_date(): raise bad('Close from today or a later date', 'closedFrom')
    last = VoucherLine.objects.filter(account=a, posted=True).order_by('-on').values_list('on', flat=True).first()
    if last and closed_from <= last: raise bad(f'Postings exist up to {last:%d %b %Y} — close after that', 'closedFrom')
    if VoucherLine.objects.filter(account=a, voucher__status__in=['draft', 'in_review', 'returned']).exists():
        raise DomainError('Draft journals still use this account', code='ACCOUNT_IN_USE', status=409)
    pol = active_policy(a.entity_id, closed_from)
    if pol and any(r['accountId'] == str(a.pk) for r in pol.rules):
        raise DomainError('The signed posting policy still maps module events to this account — remap it first', code='ACCOUNT_MAPPED', status=409)
    a.closed_from, a.close_reason = closed_from, reason.strip()[:300]
    return stamp(a, user, 'close', reason, {'closedFrom': str(closed_from)})


@transaction.atomic
def account_reopen(user, authz, a, version, reason):
    a = GlAccount.objects.select_for_update().get(pk=a.pk)
    need(authz, a, 'close')
    check_version(a, version)
    if not a.closed_from: raise DomainError('The account is not closed', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise bad('Record why the account is reopened', 'reason')
    a.closed_from, a.close_reason = None, ''
    return stamp(a, user, 'reopen', reason)


@transaction.atomic
def account_delete(user, authz, a):
    """AC-01: an account with postings (or any journal line) cannot be physically deleted."""
    a = GlAccount.objects.select_for_update().get(pk=a.pk)
    need(authz, a, 'edit_draft')
    if a.is_system: raise DomainError('Default chart accounts are closed, not deleted', code='SYSTEM_ACCOUNT', status=409)
    if has_postings(a): raise DomainError('This account has journal lines — close it instead; it cannot be deleted', code='ACCOUNT_HAS_POSTINGS', status=409)
    if a.status not in EDITABLE + ('cancelled',): raise DomainError('Only a draft account can be deleted — close an approved one', code='INVALID_TRANSITION', status=409)
    audit('gl_account.delete', a, actor=user, data={'code': a.code})
    from workflow.models import WorkflowInstance
    WorkflowInstance.objects.filter(object_type=a._meta.label_lower, object_id=str(a.pk)).delete()
    a.delete()


def account_open_on(a, on):
    return a.status == 'approved' and (not a.closed_from or on < a.closed_from)


# ---- periods --------------------------------------------------------------------------------------------------------------
def month_bounds(on):
    start = on.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return start, end


def ensure_period(entity_id, on):
    start, end = month_bounds(on)
    p = FiscalPeriod.objects.filter(entity_id=entity_id, start=start).first()
    if p: return p
    ent = LegalEntity.objects.select_related('org').get(pk=entity_id)
    try:
        with transaction.atomic():
            return FiscalPeriod.objects.create(org_id=ent.org_id, entity_id=entity_id, start=start, end=end,
                                               fiscal_year=fiscal_year(start, ent.org.financial_year_start_month))
    except IntegrityError:
        return FiscalPeriod.objects.get(entity_id=entity_id, start=start)


def open_period(entity_id, on, field='voucherDate'):
    p = ensure_period(entity_id, on)
    if p.status != 'open': raise bad(f'{p.start:%b %Y} is locked — choose a date in an open period', field, code='PERIOD_LOCKED', status=409)
    return p


@transaction.atomic
def period_lock(user, authz, p, reason=''):
    p = FiscalPeriod.objects.select_for_update().get(pk=p.pk)
    if not authz.check('fiscal_period', 'lock', entity_id=p.entity_id).allowed: raise Forbidden('Only the finance checker locks a period')
    if p.status == 'locked': raise DomainError('Already locked', code='INVALID_TRANSITION', status=409)
    if p.end >= business_date(): raise DomainError('A period is locked only after it ends', code='PERIOD_NOT_ENDED', status=409)
    first = FiscalPeriod.objects.filter(entity_id=p.entity_id, start__lt=p.start, status='open').order_by('start').first()
    if first:
        raise DomainError(f'Lock {first.start:%b %Y} first — periods lock in order', code='EARLIER_PERIOD_OPEN', status=409)
    pending = Voucher.objects.filter(entity_id=p.entity_id, voucher_date__range=(p.start, p.end), status__in=['in_review'])
    if pending.exists(): raise DomainError(f'{pending.count()} journal(s) dated in this period await approval', code='PENDING_JOURNALS', status=409)
    sync(p.entity_id)
    ex = SourceEvent.objects.filter(entity_id=p.entity_id, status__in=['pending', 'exception']).filter(
        Q(post_on__isnull=True, on__range=(p.start, p.end)) | Q(post_on__range=(p.start, p.end)))
    if ex.exists(): raise DomainError(f'{ex.count()} module posting(s) of this period are not in the ledger — clear the exceptions first',
                                      code='SOURCE_EXCEPTIONS', status=409)
    p.status, p.locked_at, p.locked_by = 'locked', timezone.now(), user
    p.mapping_snapshot = {g.code: {'name': g.name, 'statement': g.statement, 'line': g.line, 'parent': g.parent.code if g.parent_id else None}
                          for g in AccountGroup.objects.filter(entity_id=p.entity_id).select_related('parent')}
    p.history = (p.history or []) + [{'action': 'lock', 'by': who(user), 'at': timezone.now().isoformat(), 'note': reason}]
    p.version += 1
    p.save()
    audit('fiscal_period.lock', p, actor=user, reason=reason, object_type='accounting.fiscalperiod', object_id=p.pk, org_id=p.org_id)
    return p


@transaction.atomic
def period_unlock(user, authz, p, reason):
    p = FiscalPeriod.objects.select_for_update().get(pk=p.pk)
    if not authz.check('fiscal_period', 'unlock', entity_id=p.entity_id).allowed: raise Forbidden('Not permitted to reopen a period')
    if p.status != 'locked': raise DomainError('The period is open', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise bad('Record why the period is reopened', 'reason')
    later = FiscalPeriod.objects.filter(entity_id=p.entity_id, start__gt=p.start, status='locked').order_by('-start').first()
    if later: raise DomainError(f'Reopen {later.start:%b %Y} first — periods reopen from the latest', code='LATER_PERIOD_LOCKED', status=409)
    p.status = 'open'
    p.history = (p.history or []) + [{'action': 'unlock', 'by': who(user), 'at': timezone.now().isoformat(), 'note': reason}]
    p.version += 1
    p.save()
    audit('fiscal_period.unlock', p, actor=user, reason=reason, object_type='accounting.fiscalperiod', object_id=p.pk, org_id=p.org_id)
    return p


# ---- E2E-07 posting policy ------------------------------------------------------------------------------------------------
def active_policy(entity_id, on):
    return PostingPolicy.objects.filter(entity_id=entity_id, status='approved', effective_from__lte=on).order_by('-effective_from', '-approved_at').first()


def resolve(rules, key):
    """Exact key first, then the longest wildcard prefix ('Bank · *')."""
    exact = {r['key']: r for r in rules}
    if key in exact: return exact[key]
    best = None
    for r in rules:
        k = r['key']
        if k.endswith('*') and key.startswith(k[:-1]) and (not best or len(k) > len(best['key'])): best = r
    return best


def _policy_validate(p):
    if not p.effective_from: raise bad('Enter the effective date', 'effectiveFrom')
    seen, clean = set(), []
    for i, r in enumerate(p.rules or []):
        key = (r.get('key') or '').strip()
        if not key: raise bad('Enter the posting key', f'rules[{i}]')
        if key in seen: raise bad(f'{key} is mapped twice', f'rules[{i}]')
        seen.add(key)
        a = GlAccount.objects.filter(pk=r.get('accountId'), entity_id=p.entity_id).first()
        if not a: raise bad(f'{key}: choose an account of this company', f'rules[{i}]')
        if a.status != 'approved' or (a.closed_from and a.closed_from <= p.effective_from): raise bad(f'{key}: {a.code} is not open', f'rules[{i}]')
        if a.group.children.exists(): raise bad(f'{key}: {a.code} is a group-level account', f'rules[{i}]')
        clean.append({'key': key, 'accountId': str(a.pk), 'accountCode': a.code, 'note': (r.get('note') or '')[:200]})
    if not clean: raise bad('Map at least one posting key', 'rules')
    p.rules = clean


def policy_create(user, authz, entity, d):
    p = PostingPolicy(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, effective_from=d.get('effective_from'),
                      rules=d.get('rules') or [], notes=d.get('notes', ''))
    need(authz, p, 'create_draft')
    _policy_validate(p)
    p.document_no = next_document_no(entity, PostingPolicy.DOC_TYPE)
    p.save()
    audit('posting_policy.create', p, actor=user)
    return p


@transaction.atomic
def policy_update(user, authz, p, version, d):
    p = PostingPolicy.objects.select_for_update().get(pk=p.pk)
    editable(user, authz, p, version, maker_only=False)
    for k in ('effective_from', 'rules', 'notes'):
        if k in d: setattr(p, k, d[k])
    _policy_validate(p)
    return stamp(p, user, 'update')


def _policy_approved(p):
    # earlier approved versions from the same date are superseded (history kept)
    PostingPolicy.objects.filter(entity_id=p.entity_id, status='approved', effective_from__gte=p.effective_from).exclude(pk=p.pk).update(status='superseded')
    p.approved_at = timezone.now()


@transaction.atomic
def policy_transition(user, authz, p, version, action, note):
    p = PostingPolicy.objects.select_for_update().get(pk=p.pk)
    check_version(p, version)
    out = flow(user, authz, p, action, note, on_submit=_policy_validate, on_approve=_policy_approved, maker_only=False)
    if out.status == 'approved': transaction.on_commit(lambda: sync(p.entity_id))
    return out


def unmapped_keys(entity_id):
    keys = defaultdict(int)
    for ev in SourceEvent.objects.filter(entity_id=entity_id, status='exception', error_code='UNMAPPED_KEY'):
        for k in ev.missing_keys: keys[k] += 1
    return [{'key': k, 'events': n} for k, n in sorted(keys.items())]


# ---- source events → ledger -----------------------------------------------------------------------------------------------
def _local(dt):
    from zoneinfo import ZoneInfo
    return timezone.localtime(dt, ZoneInfo(settings.DISPLAY_TIME_ZONE)).date()


def _norm(entries, project_id=None):
    out = []
    for e in entries:
        out.append({'key': str(e['account']), 'debit': s2(e.get('debit') or 0), 'credit': s2(e.get('credit') or 0),
                    'projectId': str(e.get('projectId') or project_id) if (e.get('projectId') or project_id) else None})
    return out


def _link(resource, pk):
    from workflow.engine import record_link
    return record_link(resource, pk)


def _collect_procurement(seen):
    from procurement.models import ProcurementApEvent
    for e in ProcurementApEvent.objects.exclude(source_key__in=seen).select_related('bill'):
        b = e.bill
        yield dict(org_id=b.org_id, entity_id=b.entity_id, source_type='procurement_ap', source_key=e.source_key, kind=e.kind, on=_local(e.at),
                   doc_ref=b.document_no, link=_link(b.RESOURCE, b.pk), actor_id=e.actor_id, total=e.debit_total,
                   narrative=f'Material bill {b.invoice_no} ({e.kind})', entries=_norm(e.entries, b.project_id))


def _collect_contractor(seen):
    from contracts.models import ContractorApEvent, ContractorSettlement
    for e in ContractorApEvent.objects.exclude(source_key__in=seen).select_related('wo', 'bill'):
        doc, link, on = e.wo.document_no, _link(e.wo.RESOURCE, e.wo.pk), _local(e.at)
        if e.bill_id:
            doc, link = e.bill.document_no, _link(e.bill.RESOURCE, e.bill.pk)
        elif e.source_key.startswith('contractor-settlement:'):
            st = ContractorSettlement.objects.filter(pk=e.source_key.split(':')[1]).first()
            if st: doc, link = st.document_no, _link(st.RESOURCE, st.pk)
        yield dict(org_id=e.wo.org_id, entity_id=e.wo.entity_id, source_type='contractor_ap', source_key=e.source_key, kind=e.kind, on=on,
                   doc_ref=doc, link=link, actor_id=e.actor_id, total=e.debit_total, narrative=f'Contractor {e.kind} · {e.wo.document_no}',
                   entries=_norm(e.entries, e.wo.project_id))


def _collect_receivable(seen):
    from sales.models import ReceivableEvent
    for e in ReceivableEvent.objects.exclude(source_key__in=seen).select_related('certificate', 'receipt'):
        src = e.certificate or e.receipt
        yield dict(org_id=e.org_id, entity_id=e.entity_id, source_type='receivable', source_key=e.source_key, kind=e.kind, on=e.on,
                   doc_ref=src.document_no if src else '', link=_link(src.RESOURCE, src.pk) if src else '', actor_id=e.actor_id,
                   total=e.debit_total, narrative=f'Client {e.kind}', entries=_norm(e.entries, e.project_id))


def _collect_payroll(seen):
    from hr.payroll_models import PayrollPosting
    for e in PayrollPosting.objects.exclude(source_key__in=seen).select_related('run', 'loan'):
        src = e.run or e.loan
        yield dict(org_id=e.org_id, entity_id=e.entity_id, source_type='payroll', source_key=e.source_key, kind=e.kind, on=e.on,
                   doc_ref=src.document_no if src else '', link=_link(src.RESOURCE, src.pk) if src else '', actor_id=e.actor_id,
                   total=e.debit_total, narrative=e.kind.replace('_', ' ').capitalize(), entries=_norm(e.entries))


def _pair(dr_key, cr_key, amount, project_id=None):
    a = s2(abs(amount))
    if amount < 0: dr_key, cr_key = cr_key, dr_key
    return [{'key': dr_key, 'debit': a, 'credit': '0.00', 'projectId': str(project_id) if project_id else None},
            {'key': cr_key, 'debit': '0.00', 'credit': a, 'projectId': str(project_id) if project_id else None}]


def _collect_stores(seen):
    """Value leaving / returning to own stock: site issues and returns (material consumed), fuel and spares issued to machines
    (plant running cost) and stock-count adjustments. Receipts are valued by the supplier bill (inventory on invoice); transfers
    and quality moves do not change value; client free-issue stock has no book value."""
    from procurement.models import StockEvent, StockAdjustment, MaterialIssue, MaterialReturn
    from plant.models import FuelIssue, RepairJob
    kinds = {'issue': ('MATERIAL_CONSUMED', MaterialIssue, 'Material issue'), 'return': ('MATERIAL_CONSUMED', MaterialReturn, 'Material return to stores'),
             'fuel': ('PLANT_RUNNING_COST', FuelIssue, 'Fuel issued to machine'), 'repair': ('PLANT_RUNNING_COST', RepairJob, 'Spares issued to repair'),
             'adjustment': ('STOCK_ADJUSTMENT', StockAdjustment, 'Stock-count adjustment')}
    qs = StockEvent.objects.filter(lot__ownership='own').filter(Q(*[Q(source_key__startswith=f'{k}:') for k in kinds], _connector=Q.OR)).select_related('lot', 'lot__item')
    for e in qs:
        key = f'stock:{e.source_key}'
        if key in seen: continue
        prefix, ref = e.source_key.split(':')[:2]
        cost_key, model, label = kinds[prefix]
        doc = model.objects.filter(pk=ref).first()
        if prefix == 'adjustment' and (not doc or doc.kind != 'count'): continue  # opening stock comes through the opening journal
        value = r2(-e.qty * e.unit_cost)  # positive = stock went out
        if not value: continue
        lot = e.lot
        yield dict(org_id=lot.org_id, entity_id=lot.entity_id, source_type='stores', source_key=key, kind=prefix, on=_local(e.at),
                   doc_ref=getattr(doc, 'document_no', '') or lot.document_no, link=_link(doc.RESOURCE, doc.pk) if doc and getattr(doc, 'RESOURCE', '') else '',
                   actor_id=e.actor_id, total=abs(value), narrative=f'{label} · {lot.item.name} {abs(e.qty).normalize():f}'[:300],
                   entries=_pair(cost_key, 'INVENTORY', value, lot.project_id))


def _collect_assets(seen):
    from assets.models import Asset, DepreciationRun, AssetDisposal
    # capitalisation once finance has verified cost (migrated assets with opening depreciation come through the opening journal)
    for a in Asset.objects.filter(approved_at__isnull=False, opening_as_of__isnull=True, opening_accumulated=0).exclude(status__in=['cancelled', 'rejected']):
        key = f'asset:{a.pk}:capitalise'
        if key in seen: continue
        yield dict(org_id=a.org_id, entity_id=a.entity_id, source_type='assets', source_key=key, kind='capitalise', on=a.acquisition_date if a.acquisition_date <= _local(a.approved_at) else _local(a.approved_at),
                   doc_ref=a.document_no or a.tag, link=_link(a.RESOURCE, a.pk), actor_id=a.updated_by_id, total=a.cost,
                   narrative=f'Asset capitalised · {a.tag} {a.name}'[:300], entries=_pair('FIXED_ASSET_COST', 'ASSET_ACQUISITION_CLEARING', a.cost, a.project_id))
    for run in DepreciationRun.objects.filter(status__in=['posted', 'reversed']).prefetch_related('lines__asset'):
        by = defaultdict(lambda: Z)
        for l in run.lines.all():
            if l.posted or l.reversed: by[l.asset.project_id] += l.charge
        for kind, on, sign in (('post', run.period_end, 1), ('reverse', _local(run.reversed_at) if run.reversed_at else None, -1)):
            key = f'asset_depreciation:{run.pk}:{kind}'
            if key in seen or not on or not by: continue
            entries = [row for pid, amt in by.items() if amt for row in _pair('DEPRECIATION', 'ACCUMULATED_DEPRECIATION', sign * amt, pid)]
            yield dict(org_id=run.org_id, entity_id=run.entity_id, source_type='assets', source_key=key, kind=f'depreciation_{kind}', on=on,
                       doc_ref=run.document_no, link=_link(run.RESOURCE, run.pk), actor_id=run.updated_by_id, total=sum(by.values(), Z),
                       narrative=f'Depreciation {run.period_start:%d %b} – {run.period_end:%d %b %Y}' + (' (reversal)' if sign < 0 else ''), entries=entries)
    for d in AssetDisposal.objects.filter(status='approved', cost_at__isnull=False).select_related('asset'):
        key = f'asset_disposal:{d.pk}:post'
        if key in seen: continue
        a, pid = d.asset, d.asset.project_id
        gst = r2(d.value * (d.gst_rate or 0) / 100)
        row = lambda k, dr, cr: {'key': k, 'debit': s2(dr), 'credit': s2(cr), 'projectId': str(pid) if pid else None}
        entries = [row('ACCUMULATED_DEPRECIATION', d.accumulated_at, 0), row('FIXED_ASSET_COST', 0, d.cost_at)]
        if d.value + gst: entries.append(row('ASSET_DISPOSAL_PROCEEDS', d.value + gst, 0))
        if gst: entries.append(row('GST output payable', 0, gst))
        gl = d.gain_loss or Z
        if gl > 0: entries.append(row('ASSET_DISPOSAL_GAIN', 0, gl))
        if gl < 0: entries.append(row('ASSET_DISPOSAL_LOSS', -gl, 0))
        entries = [x for x in entries if Decimal(x['debit']) or Decimal(x['credit'])]
        yield dict(org_id=d.org_id, entity_id=d.entity_id, source_type='assets', source_key=key, kind='disposal', on=d.effective_date or _local(d.approved_at),
                   doc_ref=d.document_no, link=_link(d.RESOURCE, d.pk), actor_id=d.updated_by_id, total=sum((Decimal(x['debit']) for x in entries), Z),
                   narrative=f'Asset {d.disposal_type} · {a.tag} {a.name}'[:300], entries=entries)


def _collect_labour(seen):
    from labour.models import WageRun, PaymentAttempt
    for run in WageRun.objects.filter(status='approved', responsibility='direct').prefetch_related('lines'):
        key = f'labour_wage:{run.pk}:accrue'
        if key in seen: continue
        ls = [l for l in run.lines.all() if not l.exception]
        t = {k: sum((getattr(l, k) for l in ls), Z) for k in ('gross', 'pf', 'esi', 'advance', 'other_deduction', 'net')}
        if not t['gross']: continue
        pid = str(run.project_id) if run.project_id else None
        row = lambda k, dr, cr: {'key': k, 'debit': s2(dr), 'credit': s2(cr), 'projectId': pid}
        entries = [row('LABOUR_WAGES', t['gross'], 0), row('PF_PAYABLE', 0, t['pf']), row('ESI_PAYABLE', 0, t['esi']),
                   row('LABOUR_ADVANCE_RECOVERY', 0, t['advance']), row('OTHER_RECOVERIES', 0, t['other_deduction']), row('LABOUR_WAGES_PAYABLE', 0, t['net'])]
        entries = [x for x in entries if Decimal(x['debit']) or Decimal(x['credit'])]
        yield dict(org_id=run.org_id, entity_id=run.entity_id, source_type='labour', source_key=key, kind='wage_accrual', on=run.period_to,
                   doc_ref=run.document_no, link=_link(run.RESOURCE, run.pk), actor_id=run.updated_by_id, total=t['gross'],
                   narrative=f'Site labour wages {run.period_from:%d %b} – {run.period_to:%d %b %Y}', entries=entries)
    for at in PaymentAttempt.objects.filter(outcome='success').select_related('line__batch', 'line__wage_line'):
        key = f'labour_payment:{at.pk}'
        if key in seen: continue
        b = at.line.batch
        yield dict(org_id=b.org_id, entity_id=b.entity_id, source_type='labour', source_key=key, kind='wage_payment', on=b.pay_date,
                   doc_ref=b.document_no, link=_link(b.RESOURCE, b.pk), actor_id=at.by_id, total=at.line.amount,
                   narrative=f'Wage payment {at.reference}'[:300],
                   entries=_pair('LABOUR_WAGES_PAYABLE', 'CASH_IN_HAND' if b.mode == 'cash' else 'BANK_PAYMENT_CLEARING', at.line.amount, b.project_id))


COLLECTORS = {'procurement_ap': _collect_procurement, 'contractor_ap': _collect_contractor, 'receivable': _collect_receivable, 'payroll': _collect_payroll,
              'stores': _collect_stores, 'assets': _collect_assets, 'labour': _collect_labour}
SOURCE_LABELS = {'stores': 'Stores issues, fuel & stock adjustments', 'assets': 'Asset capitalisation, depreciation & disposal', 'labour': 'Site labour wages & payments',
                 'vendor_payment': 'Vendor payments (AC-04)', 'procurement_ap': 'Material bills (AP)', 'contractor_ap': 'Contractor bills & payments', 'receivable': 'Client certificates & receipts',
                 'payroll': 'Payroll, loans & claims'}


def discover():
    made = 0
    for st, fn in COLLECTORS.items():
        seen = set(SourceEvent.objects.filter(source_type=st).values_list('source_key', flat=True))
        for row in fn(seen):
            try:
                with transaction.atomic():
                    SourceEvent.objects.create(**row)
                    made += 1
            except IntegrityError:
                pass  # discovered concurrently
    return made


def _fail(ev, code, msg, missing=None):
    ev.status, ev.error_code, ev.error, ev.missing_keys, ev.attempted_at = 'exception', code, msg[:500], missing or [], timezone.now()
    ev.save(update_fields=['status', 'error_code', 'error', 'missing_keys', 'attempted_at'])
    return ev


def post_event(ev, user=None):
    """Exactly one posted system voucher per source event, or a visible exception (nothing posted)."""
    with transaction.atomic():
        ev = SourceEvent.objects.select_for_update().get(pk=ev.pk)
        if ev.status in ('posted', 'ignored'): return ev
        on = ev.post_on or ev.on
        if not books_ready(ev.entity): return _fail(ev, 'NO_BOOKS', 'Books are not set up for this company')
        pol = active_policy(ev.entity_id, on)
        if not pol: return _fail(ev, 'NO_POLICY', 'No signed-off posting policy effective on this date')
        period = ensure_period(ev.entity_id, on)
        if period.status != 'open': return _fail(ev, 'PERIOD_LOCKED', f'{period.start:%b %Y} is locked — finance can post it in an open period')
        missing, lines = [], []
        accounts = {str(a.pk): a for a in GlAccount.objects.filter(entity_id=ev.entity_id)}
        projects = {}
        banks = {}
        for a in accounts.values():
            if a.kind in ('bank', 'cash'):
                for lbl in (a.code, a.name, f'{a.code} · {a.name}'): banks.setdefault(lbl.strip().lower(), a)
        for i, e in enumerate(ev.entries):
            # A line may name its account directly (bank / adjustment chosen on an accounting document), or a module
            # receipt may name an approved bank account ("Bank · 3400 · SBI CC"); everything else goes through the policy.
            direct = accounts.get(str(e.get('accountId'))) if e.get('accountId') else None
            if not direct and e['key'].startswith('Bank · '): direct = banks.get(e['key'][7:].strip().lower())
            r = {'accountId': str(direct.pk), 'accountCode': direct.code} if direct else resolve(pol.rules, e['key'])
            if not r:
                if e['key'] not in missing: missing.append(e['key'])
                continue
            a = accounts.get(r['accountId'])
            if not a or not account_open_on(a, on): return _fail(ev, 'ACCOUNT_CLOSED', f'{e["key"]} → {r["accountCode"]} is not open on {on:%d %b %Y}')
            pid = e.get('projectId')
            if pid and pid not in projects: projects[pid] = Project.objects.filter(pk=pid, entity_id=ev.entity_id).first()
            if a.requires_project and not (pid and projects.get(pid)):
                return _fail(ev, 'PROJECT_REQUIRED', f'{a.code} {a.name} needs a project, the source line has none')
            lines.append((a, r2(e['debit']), r2(e['credit']), projects.get(pid) if pid else None, e['key']))
        if missing: return _fail(ev, 'UNMAPPED_KEY', f'No account mapped for: {", ".join(missing)}', missing)
        dr, cr = sum(x[1] for x in lines), sum(x[2] for x in lines)
        if dr != cr or dr <= 0: return _fail(ev, 'UNBALANCED', f'Source entries do not balance (Dr {dr} / Cr {cr})')
        v = Voucher(org_id=ev.org_id, entity_id=ev.entity_id, kind='system', voucher_date=on, narrative=ev.narrative or ev.source_type,
                    source_type=ev.source_type, source_key=ev.source_key, source_ref=ev.doc_ref, source_link=ev.link, period=period,
                    debit_total=dr, credit_total=cr, status='posted', posted_at=timezone.now(), posted_by=user, approved_at=timezone.now(),
                    created_by_id=ev.actor_id, updated_by_id=ev.actor_id)
        v.document_no = next_document_no(ev.entity, 'SV', on)
        try:
            with transaction.atomic():
                v.save()
                VoucherLine.objects.bulk_create([VoucherLine(voucher=v, seq=i + 1, account=a, debit=d, credit=c, project=p, source_account_key=k,
                                                             entity_id=ev.entity_id, on=on, posted=True) for i, (a, d, c, p, k) in enumerate(lines)])
        except IntegrityError:
            return _fail(ev, 'DUPLICATE_SOURCE', 'A voucher already exists for this source key')
        ev.status, ev.voucher, ev.error_code, ev.error, ev.missing_keys, ev.attempted_at = 'posted', v, '', '', [], timezone.now()
        ev.save(update_fields=['status', 'voucher', 'error_code', 'error', 'missing_keys', 'attempted_at'])
        audit('journal.system_post', v, actor=user, data={'sourceKey': ev.source_key, 'sourceType': ev.source_type})
        return ev


def sync(entity_id=None, user=None):
    """Discover new module events and (re)try every unposted one. Safe to run any number of times."""
    discover()
    qs = SourceEvent.objects.filter(status__in=['pending', 'exception'])
    if entity_id: qs = qs.filter(entity_id=entity_id)
    out = {'posted': 0, 'exceptions': 0}
    for ev in qs.order_by('on', 'discovered_at'):
        ev = post_event(ev, user)
        out['posted' if ev.status == 'posted' else 'exceptions'] += 1
    return out


@transaction.atomic
def event_repost_on(user, authz, ev, on, reason):
    """Finance moves a locked-period module event into an open period (the source date stays on record)."""
    ev = SourceEvent.objects.select_for_update().get(pk=ev.pk)
    if not authz.check('journal', 'approve', entity_id=ev.entity_id).allowed: raise Forbidden('Only the finance checker re-dates a module posting')
    if ev.status not in ('pending', 'exception'): raise DomainError('Already in the ledger', code='INVALID_TRANSITION', status=409)
    if not (reason or '').strip(): raise bad('Record why the posting date changes', 'reason')
    if on < ev.on: raise bad('Post on or after the source date', 'postOn')
    open_period(ev.entity_id, on, 'postOn')
    ev.post_on = on
    ev.save(update_fields=['post_on'])
    audit('source_event.redate', ev.entity, actor=user, reason=reason, object_type='accounting.sourceevent', object_id=ev.pk, org_id=ev.org_id,
          data={'from': str(ev.on), 'to': str(on), 'sourceKey': ev.source_key})
    transaction.on_commit(lambda: post_event(ev, user))
    return ev


# ---- AC-13 journal vouchers -----------------------------------------------------------------------------------------------
def _lines_validate(v, rows):
    if v.kind not in ('manual', 'opening'): raise bad('Choose journal or opening balance', 'kind')
    if not v.voucher_date: raise bad('Enter the voucher date', 'voucherDate')
    v.narrative = (v.narrative or '').strip()
    if not v.narrative: raise bad('Enter the narration', 'narrative')
    if not rows or len(rows) < 2: raise bad('A journal needs at least two lines', 'lines')
    accounts = {str(a.pk): a for a in GlAccount.objects.filter(entity_id=v.entity_id).select_related('group')}
    out, dr, cr = [], Z, Z
    for i, r in enumerate(rows):
        f = f'lines[{i}]'
        a = accounts.get(str(r.get('accountId')))
        if not a: raise bad('Choose an account of this company', f)
        if not account_open_on(a, v.voucher_date): raise bad(f'{a.code} {a.name} is not open on this date', f, code='ACCOUNT_CLOSED', status=409)
        if not a.posting_allowed: raise bad(f'{a.code} {a.name} is a control account — it is posted only by its module', f, code='CONTROL_ACCOUNT')
        if v.kind == 'opening' and a.group.nature in ('income', 'expense'): raise bad('Opening balances are for balance-sheet accounts only', f)
        d, c = r2(r.get('debit')), r2(r.get('credit'))
        if d < 0 or c < 0: raise bad('Amounts cannot be negative', f)
        if (d > 0) == (c > 0): raise bad('Enter either a debit or a credit on each line', f)
        p = None
        if r.get('projectId'):
            p = Project.objects.filter(pk=r['projectId'], entity_id=v.entity_id).first()
            if not p: raise bad('Project belongs to another company', f)
        if a.requires_project and not p: raise bad(f'{a.code} {a.name} needs a project', f, code='PROJECT_REQUIRED')
        out.append({'account': a, 'debit': d, 'credit': c, 'project': p, 'narration': (r.get('narration') or '')[:300]})
        dr, cr = dr + d, cr + c
    if dr != cr: raise DomainError(f'Debits ₹{dr:,.2f} and credits ₹{cr:,.2f} do not balance — nothing was saved', code='UNBALANCED', status=422,
                                   field_errors={'lines': [f'Difference ₹{abs(dr - cr):,.2f}']})
    v.debit_total, v.credit_total = dr, cr
    return out


def _write_lines(v, rows):
    v.lines.all().delete()
    VoucherLine.objects.bulk_create([VoucherLine(voucher=v, seq=i + 1, account=r['account'], debit=r['debit'], credit=r['credit'], project=r['project'],
                                                 narration=r['narration'], entity_id=v.entity_id, on=v.voucher_date) for i, r in enumerate(rows)])


def _row_dicts(v):
    return [{'accountId': str(L.account_id), 'debit': L.debit, 'credit': L.credit, 'projectId': str(L.project_id) if L.project_id else None,
             'narration': L.narration} for L in v.lines.all()]


@transaction.atomic
def jv_create(user, authz, entity, d, rows):
    v = Voucher(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, kind=d.get('kind') or 'manual',
                voucher_date=d.get('voucher_date'), narrative=d.get('narrative', ''))
    need(authz, v, 'create_draft')
    clean = _lines_validate(v, rows)
    v.period = open_period(entity.pk, v.voucher_date)
    if v.kind == 'opening' and Voucher.objects.filter(entity=entity, kind='opening', status__in=['posted', 'in_review']).exists():
        raise DomainError('Opening balances are already posted / in review for this company — correct them with a journal', code='OPENING_EXISTS', status=409)
    v.document_no = next_document_no(entity, Voucher.DOC_TYPE, v.voucher_date)
    v.save()
    _write_lines(v, clean)
    audit('journal.create', v, actor=user)
    return v


@transaction.atomic
def jv_update(user, authz, v, version, d, rows=None):
    v = Voucher.objects.select_for_update().get(pk=v.pk)
    if v.kind not in ('manual', 'opening'): raise DomainError('System vouchers are corrected in their source module', code='SOURCE_OWNED', status=409)
    editable(user, authz, v, version)
    for k in ('voucher_date', 'narrative', 'kind'):
        if k in d: setattr(v, k, d[k])
    clean = _lines_validate(v, rows if rows is not None else _row_dicts(v))
    v.period = open_period(v.entity_id, v.voucher_date)
    _write_lines(v, clean)
    return stamp(v, user, 'update')


def _jv_recheck(v):
    """Re-validated at submit and again at posting — accounts may have closed or the period locked meanwhile."""
    clean = _lines_validate(v, _row_dicts(v))
    v.period = open_period(v.entity_id, v.voucher_date)
    if v.kind == 'opening' and Voucher.objects.filter(entity_id=v.entity_id, kind='opening', status__in=['posted', 'in_review']).exclude(pk=v.pk).exists():
        raise DomainError('Opening balances are already posted for this company', code='OPENING_EXISTS', status=409)
    return clean


def _jv_post(v):
    _jv_recheck(v)
    v.status, v.posted_at = 'posted', timezone.now()
    v.posted_by_id = v.updated_by_id
    VoucherLine.objects.filter(voucher=v).update(posted=True, on=v.voucher_date, entity_id=v.entity_id)


@transaction.atomic
def jv_transition(user, authz, v, version, action, note):
    v = Voucher.objects.select_for_update().get(pk=v.pk)
    if v.kind not in ('manual', 'opening'): raise DomainError('System vouchers follow their source module', code='SOURCE_OWNED', status=409)
    check_version(v, version)
    v.updated_by = user
    try:
        return flow(user, authz, v, action, note, on_submit=_jv_recheck, on_approve=with_precheck(_jv_post, _jv_recheck))
    except IntegrityError:
        raise DomainError('Opening balances are already posted for this company', code='OPENING_EXISTS', status=409)


@transaction.atomic
def jv_reverse(user, authz, v, version, on, reason):
    """Correction by reversal: a new posted voucher with swapped sides in an open period, linked to the original."""
    v = Voucher.objects.select_for_update().get(pk=v.pk)
    need(authz, v, 'reverse')
    check_version(v, version)
    if v.kind == 'system': raise DomainError('Module postings are reversed in their source module (e.g. payroll reversal, bill reversal)', code='SOURCE_OWNED', status=409)
    if v.kind == 'reversal': raise DomainError('A reversal cannot be reversed — post a fresh journal', code='INVALID_TRANSITION', status=409)
    if v.status != 'posted': raise DomainError('Only a posted voucher is reversed', code='INVALID_TRANSITION', status=409)
    if hasattr(v, 'reversed_by'): raise DomainError('Already reversed', code='ALREADY_REVERSED', status=409)
    if not (reason or '').strip(): raise bad('Record the reason', 'reason')
    on = on or business_date()
    if on < v.voucher_date: raise bad('Reverse on or after the original date', 'on')
    period = open_period(v.entity_id, on, 'on')
    for L in v.lines.select_related('account'):
        if not account_open_on(L.account, on): raise bad(f'{L.account.code} is closed on {on:%d %b %Y}', 'on', code='ACCOUNT_CLOSED', status=409)
    r = Voucher(org_id=v.org_id, entity_id=v.entity_id, kind='reversal', voucher_date=on, narrative=f'Reversal of {v.document_no}: {reason.strip()}'[:500],
                period=period, debit_total=v.credit_total, credit_total=v.debit_total, reversal_of=v, status='posted', posted_at=timezone.now(),
                posted_by=user, approved_at=timezone.now(), created_by=user, updated_by=user)
    r.document_no = next_document_no(v.entity, Voucher.DOC_TYPE, on)
    r.save()
    VoucherLine.objects.bulk_create([VoucherLine(voucher=r, seq=L.seq, account=L.account, debit=L.credit, credit=L.debit, project=L.project,
                                                 narration=L.narration, entity_id=v.entity_id, on=on, posted=True) for L in v.lines.all()])
    v.status = 'reversed'
    stamp(v, user, 'reverse', reason, {'reversalId': str(r.pk), 'on': str(on)})
    audit('journal.reversal', r, actor=user, reason=reason, data={'originalId': str(v.pk)})
    return r


def jv_transitions(v, authz, user):
    if v.kind not in ('manual', 'opening'): return []
    out = base_transitions(v, authz, user)
    if v.status == 'posted' and v.kind != 'reversal' and not hasattr(v, 'reversed_by') and authz.can('journal', 'reverse', v).allowed: out.append('reverse')
    return out


# ---- AC-08 trial balance / ledger -----------------------------------------------------------------------------------------
def fy_start(entity, on):
    m = entity.org.financial_year_start_month
    y = on.year if on.month >= m else on.year - 1
    return date(y, m, 1)


def _sums(qs):
    return {r['account_id']: (r['dr'] or Z, r['cr'] or Z) for r in qs.values('account_id').annotate(dr=Sum('debit'), cr=Sum('credit'))}


def signed(nature, dr, cr): return (dr - cr) if nature in DEBIT_NATURES else (cr - dr)


def trial_balance(entity, start, end, project_id=None, include_zero=False):
    """Opening / period debit & credit / closing per account. P&L accounts open at the financial-year start; earlier P&L
    results are carried in retained earnings. Only posted lines count (drafts, in-review and failed source events never do)."""
    base = VoucherLine.objects.filter(entity=entity, posted=True)
    if project_id: base = base.filter(project_id=project_id)
    fy0 = fy_start(entity, start)
    accounts = list(GlAccount.objects.filter(entity=entity).exclude(status='cancelled').select_related('group'))
    pl_ids = {a.pk for a in accounts if a.group.nature in ('income', 'expense')}
    before_bs = _sums(base.filter(on__lt=start).exclude(account_id__in=pl_ids))
    before_pl = _sums(base.filter(on__gte=fy0, on__lt=start, account_id__in=pl_ids))
    prior_pl = base.filter(on__lt=fy0, account_id__in=pl_ids).aggregate(dr=Sum('debit'), cr=Sum('credit'))
    carried = (prior_pl['cr'] or Z) - (prior_pl['dr'] or Z)  # prior-year profit → retained earnings (credit)
    moves = _sums(base.filter(on__range=(start, end)))
    rows, tot = [], defaultdict(lambda: Z)
    for a in sorted(accounts, key=lambda x: x.code):
        odr, ocr = (before_pl if a.pk in pl_ids else before_bs).get(a.pk, (Z, Z))
        if a.code == RETAINED and carried and not project_id:
            if carried > 0: ocr += carried
            else: odr += -carried
        ob = odr - ocr  # debit-positive
        mdr, mcr = moves.get(a.pk, (Z, Z))
        cb = ob + mdr - mcr
        if not include_zero and not (ob or mdr or mcr or cb): continue
        row = {'accountId': str(a.pk), 'code': a.code, 'name': a.name, 'groupId': str(a.group_id), 'group': a.group.name, 'nature': a.group.nature,
               'kind': a.kind, 'closed': bool(a.closed_from), 'openingDr': s2(max(ob, Z)), 'openingCr': s2(max(-ob, Z)), 'debit': s2(mdr),
               'credit': s2(mcr), 'closingDr': s2(max(cb, Z)), 'closingCr': s2(max(-cb, Z))}
        rows.append(row)
        for k in ('openingDr', 'openingCr', 'debit', 'credit', 'closingDr', 'closingCr'): tot[k] += Decimal(row[k])
    totals = {k: s2(v) for k, v in tot.items()} or {k: '0.00' for k in ('openingDr', 'openingCr', 'debit', 'credit', 'closingDr', 'closingCr')}
    balanced = tot['debit'] == tot['credit'] and tot['closingDr'] == tot['closingCr'] and tot['openingDr'] == tot['openingCr']
    unposted = SourceEvent.objects.filter(entity=entity, status__in=['pending', 'exception'], on__lte=end).count()
    return {'rows': rows, 'totals': totals, 'balanced': balanced, 'groups': group_tree(entity, rows), 'fyStart': fy0, 'unpostedEvents': unposted,
            'pendingJournals': Voucher.objects.filter(entity=entity, status='in_review', voucher_date__lte=end).count()}


def group_tree(entity, rows):
    """AC-02 group view: every group rolls up its accounts and sub-groups; the top level equals the account totals."""
    groups = list(AccountGroup.objects.filter(entity=entity).order_by('sort', 'code'))
    by_id = {str(g.pk): {'id': str(g.pk), 'code': g.code, 'name': g.name, 'nature': g.nature, 'line': g.line, 'parentId': str(g.parent_id) if g.parent_id else None,
                         'debit': Z, 'credit': Z, 'closingDr': Z, 'closingCr': Z, 'children': [], 'accounts': 0} for g in groups}
    for r in rows:
        gid = r['groupId']
        while gid:
            n = by_id[gid]
            n['debit'] += Decimal(r['debit']); n['credit'] += Decimal(r['credit'])
            n['closingDr'] += Decimal(r['closingDr']); n['closingCr'] += Decimal(r['closingCr'])
            n['accounts'] += 1
            gid = n['parentId']
    roots = []
    for g in groups:
        n = by_id[str(g.pk)]
        (by_id[n['parentId']]['children'] if n['parentId'] else roots).append(n)

    def fmt(n):
        net = n['closingDr'] - n['closingCr']
        return {**n, 'debit': s2(n['debit']), 'credit': s2(n['credit']), 'closingDr': s2(max(net, Z)), 'closingCr': s2(max(-net, Z)),
                'children': [fmt(c) for c in n['children'] if c['accounts']]}
    return [fmt(n) for n in roots if n['accounts']]


def ledger(account, start, end, project_id=None):
    base = VoucherLine.objects.filter(account=account, posted=True)
    if project_id: base = base.filter(project_id=project_id)
    pl = account.group.nature in ('income', 'expense')
    o = base.filter(on__lt=start, **({'on__gte': fy_start(account.entity, start)} if pl else {})).aggregate(dr=Sum('debit'), cr=Sum('credit'))
    bal = (o['dr'] or Z) - (o['cr'] or Z)
    opening = bal
    rows = []
    for L in base.filter(on__range=(start, end)).select_related('voucher', 'project').order_by('on', 'voucher__document_no', 'seq'):
        bal += L.debit - L.credit
        v = L.voucher
        rows.append({'on': L.on, 'voucherId': str(v.pk), 'documentNo': v.document_no, 'kind': v.kind, 'narrative': L.narration or v.narrative,
                     'sourceRef': v.source_ref, 'sourceLink': v.source_link, 'project': L.project.code if L.project_id else None,
                     'debit': s2(L.debit), 'credit': s2(L.credit), 'balance': s2(abs(bal)), 'side': 'Dr' if bal >= 0 else 'Cr'})
    return {'opening': s2(abs(opening)), 'openingSide': 'Dr' if opening >= 0 else 'Cr', 'rows': rows,
            'debit': s2(sum(Decimal(r['debit']) for r in rows)), 'credit': s2(sum(Decimal(r['credit']) for r in rows)),
            'closing': s2(abs(bal)), 'closingSide': 'Dr' if bal >= 0 else 'Cr'}
