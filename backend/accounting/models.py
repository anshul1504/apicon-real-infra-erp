"""Phase E in-house ledger (AC-01 / 02 / 08 / 13 + E2E-07 posting policy).

The ledger is the authoritative book (E2E-08 default): only posted vouchers carry lines into reports. Module source events
(procurement AP, contractor AP, client receivables, payroll) are discovered into SourceEvent once (unique source key) and
become exactly one system voucher through the finance-approved posting policy; an unmapped key keeps the event visible
as an exception instead of guessing an account. Corrections are reversal vouchers — posted lines are never edited.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from core.models import Envelope, TimeStamped

Z = Decimal('0')
NATURES = ['asset', 'liability', 'equity', 'income', 'expense']
DEBIT_NATURES = {'asset', 'expense'}
ACCOUNT_KINDS = ['ledger', 'bank', 'cash', 'receivable', 'payable', 'tax', 'control']
VOUCHER_KINDS = ['manual', 'opening', 'system', 'reversal']
PERIOD_STATUS = ['open', 'locked']
SOURCE_STATUS = ['pending', 'exception', 'posted', 'ignored']
# Schedule III statement lines a group can map to (balance sheet / P&L)
STATEMENT_LINES = {
    'bs': ['equity_share_capital', 'other_equity', 'long_term_borrowings', 'other_non_current_liabilities', 'short_term_borrowings',
           'trade_payables', 'other_current_liabilities', 'short_term_provisions', 'ppe', 'cwip', 'non_current_investments',
           'long_term_loans_advances', 'inventories', 'trade_receivables', 'cash_and_equivalents', 'short_term_loans_advances',
           'other_current_assets'],
    'pl': ['revenue_from_operations', 'other_income', 'cost_of_materials', 'subcontract_cost', 'employee_benefits', 'finance_costs',
           'depreciation', 'other_expenses', 'tax_expense'],
}


class AccountGroup(TimeStamped):
    """AC-02 acyclic roll-up hierarchy; leaf groups carry the statement line used by the BS / P&L."""
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    nature = models.CharField(max_length=10)
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='children')
    statement = models.CharField(max_length=2)  # bs / pl
    line = models.CharField(max_length=40, blank=True)
    sort = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['sort', 'code']
        constraints = [models.UniqueConstraint(fields=['entity', 'code'], name='unique_account_group_code')]

    def __str__(self): return f'{self.code} {self.name}'


class GlAccount(Envelope):
    """AC-01 ledger account: accountant drafts, finance checker approves (= open for posting); closes prospectively."""
    DOC_TYPE = 'GLA'
    RESOURCE = 'gl_account'
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=160)
    group = models.ForeignKey(AccountGroup, on_delete=models.PROTECT, related_name='accounts')
    kind = models.CharField(max_length=12, default='ledger')
    posting_allowed = models.BooleanField(default=True)  # control accounts accept system postings only
    requires_project = models.BooleanField(default=False)
    bank_name = models.CharField(max_length=120, blank=True)
    bank_account_last4 = models.CharField(max_length=4, blank=True)
    ifsc = models.CharField(max_length=11, blank=True)
    description = models.CharField(max_length=300, blank=True)
    closed_from = models.DateField(null=True, blank=True)  # no postings dated on / after
    close_reason = models.CharField(max_length=300, blank=True)
    is_system = models.BooleanField(default=False)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['code']
        constraints = [models.UniqueConstraint(fields=['entity', 'code'], condition=~Q(status='cancelled'), name='unique_gl_account_code')]

    @property
    def nature(self): return self.group.nature

    def __str__(self): return f'{self.code} {self.name}'


class FiscalPeriod(TimeStamped):
    """Monthly posting period; a locked period accepts no voucher and freezes the statement mapping used."""
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    start = models.DateField()
    end = models.DateField()
    fiscal_year = models.CharField(max_length=10)
    status = models.CharField(max_length=10, default='open')
    locked_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    mapping_snapshot = models.JSONField(default=dict, blank=True)  # group code → statement line at lock
    history = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['start']
        constraints = [models.UniqueConstraint(fields=['entity', 'start'], name='unique_fiscal_period')]


class PostingPolicy(Envelope):
    """E2E-07: module posting key → ledger account, signed off by the finance checker. Latest approved version effective on
    or before the voucher date applies; nothing is posted with an unmapped key."""
    DOC_TYPE = 'PPM'
    RESOURCE = 'posting_policy'
    effective_from = models.DateField()
    rules = models.JSONField(default=list)  # [{key, accountId, accountCode, note}]
    notes = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-effective_from', '-created_at']


class Voucher(Envelope):
    """AC-13 journal voucher (manual / opening) and system vouchers created from source events; reversal-only correction."""
    DOC_TYPE = 'JV'
    RESOURCE = 'journal'
    kind = models.CharField(max_length=10, default='manual')
    voucher_date = models.DateField()
    narrative = models.CharField(max_length=500)
    source_type = models.CharField(max_length=30, blank=True)
    source_key = models.CharField(max_length=200, blank=True)
    source_ref = models.CharField(max_length=80, blank=True)
    source_link = models.CharField(max_length=200, blank=True)
    period = models.ForeignKey(FiscalPeriod, on_delete=models.PROTECT, null=True, blank=True, related_name='vouchers')
    debit_total = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    credit_total = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    reversal_of = models.OneToOneField('self', on_delete=models.PROTECT, null=True, blank=True, related_name='reversed_by')
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    history = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-voucher_date', '-created_at']
        indexes = [models.Index(fields=['entity', 'status', 'voucher_date'], name='acct_voucher_entity_date')]
        constraints = [
            models.UniqueConstraint(fields=['source_key'], condition=~Q(source_key=''), name='one_voucher_per_source_key'),
            models.UniqueConstraint(fields=['entity'], condition=Q(kind='opening', status='posted'), name='one_posted_opening_per_entity'),
            models.CheckConstraint(condition=~Q(status='posted') | Q(debit_total=F('credit_total')), name='posted_voucher_balanced'),
        ]


class VoucherLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    voucher = models.ForeignKey(Voucher, on_delete=models.CASCADE, related_name='lines')
    seq = models.PositiveIntegerField(default=1)
    account = models.ForeignKey(GlAccount, on_delete=models.PROTECT, related_name='lines')
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    narration = models.CharField(max_length=300, blank=True)
    source_account_key = models.CharField(max_length=120, blank=True)
    # denormalised for fast ledger reads (copied at posting; posted vouchers never change)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    on = models.DateField()
    posted = models.BooleanField(default=False)

    class Meta:
        ordering = ['seq']
        indexes = [models.Index(fields=['account', 'posted', 'on'], name='acct_line_account_on'),
                   models.Index(fields=['entity', 'posted', 'on'], name='acct_line_entity_on')]
        constraints = [models.CheckConstraint(condition=Q(debit__gte=0, credit__gte=0) & (Q(debit=0) | Q(credit=0)), name='voucher_line_one_side')]


class SourceEvent(models.Model):
    """A balanced module posting discovered for the ledger — once per unique source key."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    source_type = models.CharField(max_length=30)
    source_key = models.CharField(max_length=200, unique=True)
    kind = models.CharField(max_length=30, blank=True)
    on = models.DateField()
    doc_ref = models.CharField(max_length=80, blank=True)
    link = models.CharField(max_length=200, blank=True)
    narrative = models.CharField(max_length=300, blank=True)
    entries = models.JSONField()  # [{key, debit, credit, projectId}]
    total = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=10, default='pending', db_index=True)
    error_code = models.CharField(max_length=40, blank=True)
    error = models.CharField(max_length=500, blank=True)
    missing_keys = models.JSONField(default=list, blank=True)
    post_on = models.DateField(null=True, blank=True)  # finance override when the source date sits in a locked period
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')  # who raised it in the module
    voucher = models.OneToOneField(Voucher, on_delete=models.PROTECT, null=True, blank=True, related_name='source_event')
    discovered_at = models.DateTimeField(auto_now_add=True)
    attempted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-on', '-discovered_at']
        indexes = [models.Index(fields=['entity', 'status'], name='acct_source_entity_status')]


# ---- AC-04 vendor payment -------------------------------------------------------------------------------------------------
class VendorPayment(Envelope):
    """AP payment against approved supplier (material) or contractor bills. Cash = allocations − adjustments + on-account.
    Posted to the ledger only when the bank confirms the transfer (outcome 'paid'); a failed transfer keeps its attempt."""
    DOC_TYPE = 'VPY'
    RESOURCE = 'vendor_payment'
    party = models.CharField(max_length=10)  # supplier / contractor
    vendor = models.ForeignKey('vendors.Vendor', on_delete=models.PROTECT, related_name='+')
    bank_account = models.ForeignKey(GlAccount, on_delete=models.PROTECT, related_name='+')
    pay_date = models.DateField()
    mode = models.CharField(max_length=10, default='NEFT')
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=Z)  # cash leaving the bank
    allocated = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    adjustments = models.JSONField(default=list, blank=True)  # [{accountId, accountCode, amount, note}]
    adjustments_total = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    on_account = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    on_account_reason = models.CharField(max_length=500, blank=True)
    remarks = models.TextField(blank=True)
    clearing_ref = models.CharField(max_length=100, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    cleared_on = models.DateField(null=True, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    voucher = models.OneToOneField(Voucher, on_delete=models.PROTECT, null=True, blank=True, related_name='vendor_payment')
    reconciled_on = models.DateField(null=True, blank=True)
    source_po = models.ForeignKey('procurement.PurchaseOrder', on_delete=models.SET_NULL, null=True, blank=True, related_name='vendor_payments')  # 'Send for vendor payment' (client 2026-12-29)

    class Meta(Envelope.Meta):
        constraints = [models.CheckConstraint(condition=Q(amount__gte=0), name='vendor_payment_non_negative')]


class VendorPaymentLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(VendorPayment, on_delete=models.CASCADE, related_name='lines')
    material_bill = models.ForeignKey('procurement.MaterialBill', on_delete=models.PROTECT, null=True, blank=True, related_name='vendor_payment_lines')
    contractor_bill = models.ForeignKey('contracts.ContractorBill', on_delete=models.PROTECT, null=True, blank=True, related_name='vendor_payment_lines')
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    active = models.BooleanField(default=True)  # reserves the bill's open amount while the payment is live
    effective = models.BooleanField(default=False)  # counts as paid once the bank confirms

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name='vendor_payment_line_positive'),
                       models.CheckConstraint(condition=Q(material_bill__isnull=False) ^ Q(contractor_bill__isnull=False), name='vendor_payment_line_one_bill')]


class VendorPaymentAttempt(models.Model):
    """Every bank release; the reference is unique per company for ever (a failed UTR is never reused)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    payment = models.ForeignKey(VendorPayment, on_delete=models.CASCADE, related_name='attempts')
    reference = models.CharField(max_length=100)
    reference_key = models.CharField(max_length=100)
    released_on = models.DateField()
    outcome = models.CharField(max_length=10, default='pending')  # pending / paid / failed
    reason = models.CharField(max_length=500, blank=True)
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['at']
        constraints = [models.UniqueConstraint(fields=['entity', 'reference_key'], name='unique_vendor_clearing_ref')]


# ---- AC-05 bank reconciliation --------------------------------------------------------------------------------------------
class BankStatement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    account = models.ForeignKey(GlAccount, on_delete=models.PROTECT, related_name='statements')
    file_name = models.CharField(max_length=200)
    rows_total = models.PositiveIntegerField(default=0)
    rows_new = models.PositiveIntegerField(default=0)
    rows_duplicate = models.PositiveIntegerField(default=0)
    date_from = models.DateField(null=True, blank=True)
    date_to = models.DateField(null=True, blank=True)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']


class BankMatch(models.Model):
    """Statement line(s) ↔ ledger line(s) on one bank account; proposed by the clerk, accepted by a checker, reversed with a reason."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    account = models.ForeignKey(GlAccount, on_delete=models.PROTECT, related_name='bank_matches')
    kind = models.CharField(max_length=10, default='one')  # one / split
    status = models.CharField(max_length=10, default='proposed', db_index=True)  # proposed / accepted / reversed
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    cleared_on = models.DateField()
    note = models.CharField(max_length=500, blank=True)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    accepted_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reversed_at = models.DateTimeField(null=True, blank=True)
    reverse_reason = models.CharField(max_length=500, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']


class BankStatementLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    account = models.ForeignKey(GlAccount, on_delete=models.PROTECT, related_name='statement_lines')
    statement = models.ForeignKey(BankStatement, on_delete=models.PROTECT, related_name='lines')
    txn_date = models.DateField()
    value_date = models.DateField(null=True, blank=True)
    description = models.CharField(max_length=300, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    withdrawal = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    deposit = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    balance = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    fingerprint = models.CharField(max_length=64)
    match = models.ForeignKey(BankMatch, on_delete=models.PROTECT, null=True, blank=True, related_name='statement_lines')

    class Meta:
        ordering = ['txn_date', 'id']
        constraints = [models.UniqueConstraint(fields=['account', 'fingerprint'], name='unique_statement_line_fingerprint'),
                       models.CheckConstraint(condition=(Q(withdrawal=0) & Q(deposit__gt=0)) | (Q(deposit=0) & Q(withdrawal__gt=0)), name='statement_line_one_side')]


class BankMatchItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    match = models.ForeignKey(BankMatch, on_delete=models.CASCADE, related_name='items')
    voucher_line = models.ForeignKey(VoucherLine, on_delete=models.PROTECT, related_name='bank_items')
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['voucher_line'], condition=Q(active=True), name='one_live_match_per_ledger_line')]


class BankReconciliation(Envelope):
    """Monthly BRS for one bank account — submitted when it ties to the statement, locked by the checker."""
    DOC_TYPE = 'BRS'
    RESOURCE = 'bank_reconciliation'
    account = models.ForeignKey(GlAccount, on_delete=models.PROTECT, related_name='reconciliations')
    period_start = models.DateField()
    period_end = models.DateField()
    statement_balance = models.DecimalField(max_digits=18, decimal_places=2)
    book_balance = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    cleared_total = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    difference = models.DecimalField(max_digits=18, decimal_places=2, default=Z)
    snapshot = models.JSONField(default=dict, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    reopen_reason = models.CharField(max_length=500, blank=True)

    class Meta(Envelope.Meta):
        constraints = [models.UniqueConstraint(fields=['account', 'period_start'], condition=~Q(status__in=['cancelled', 'rejected', 'reopened']),
                                               name='one_live_brs_per_account_month')]


from .report_models import *  # noqa: E402,F401,F403  AC-06/07/09..12, TL-01
