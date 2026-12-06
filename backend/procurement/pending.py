"""PR-16 project-wise pending transactions.

Every open procurement item in a project is placed in its pipeline stage with the *current owner* (who must act now)
and an explicit ageing basis:
  - ``due``          ageing = cutoff − due date (need-by, required-by, PO delivery schedule, bid deadline, approval SLA);
                     a future due date is "Not yet due";
  - ``stage_entry``  ageing = cutoff − the time the item entered its current stage (approval, posting, arrival, dispatch).
Each source is filtered by the caller's own RBAC scope, so a stage only appears for users who may view its records.
"""
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from iam.catalogue import ROLES
from workflow.engine import record_link
from workflow.models import WorkflowInstance, WorkflowTask
from . import models as m

STAGES = [
    ('demand', 'Unmet demand'), ('sourcing', 'Sourcing & award'), ('po', 'Purchase orders'), ('receipt', 'Receipt pending'),
    ('qc', 'QC hold'), ('invoice', 'Invoice pending'), ('returns', 'Unapplied returns'), ('transit', 'In transit'),
]
STAGE_LABEL = dict(STAGES)
BANDS = [('not_due', 'Not yet due'), ('0_7', '0–7 days'), ('8_15', '8–15 days'), ('16_30', '16–30 days'), ('31_60', '31–60 days'), ('60_plus', '60+ days')]
BAND_LABEL = dict(BANDS)


def role_label(code):
    return ROLES.get(code, (code.replace('_', ' ').title(),))[0]


def band(age):
    if age < 0:return 'not_due'
    for limit, key in [(7, '0_7'), (15, '8_15'), (30, '16_30'), (60, '31_60')]:
        if age <= limit:return key
    return '60_plus'


def _day(v):
    if v is None:return None
    if isinstance(v, datetime):return timezone.localtime(v).date()
    return v


def _q(v):
    return None if v is None else f'{Decimal(v).normalize():f}'


def _who(u):
    return (u.get_full_name() or u.username) if u else None


class Builder:
    def __init__(self, authz, project, cutoff):
        self.authz, self.project, self.cutoff, self.rows = authz, project, cutoff, []
        # Current approval step of every in-review document in the project: (object_type, id) -> pending task.
        self.tasks = {}
        for t in WorkflowTask.objects.filter(status='pending', instance__status='in_review', instance__project_id=project.pk).select_related('instance'):
            self.tasks[(t.instance.object_type, t.instance.object_id)] = t

    def scoped(self, model, **filters):
        return model.objects.filter(project=self.project, **filters).filter(self.authz.scope_q(model.RESOURCE, 'view'))

    def approved_at(self, doc):
        inst = WorkflowInstance.objects.filter(object_type=doc._meta.label_lower, object_id=doc.pk, status='approved').order_by('-closed_at').first()
        return inst.closed_at if inst and inst.closed_at else doc.updated_at

    def add(self, stage, doc, action, *, owner_roles=(), owner_user=None, due=None, entered=None, line='', qty=None, uom='', value=None, key=''):
        task = self.tasks.get((doc._meta.label_lower, doc.pk)) if doc.status == 'in_review' else None
        if task:
            # In approval: the approver role owns it; SLA due date is the ageing basis.
            owner_roles, owner_user, action = task.roles, None, f'Approve — {task.stage_name}'
            due, entered = task.due_at, None
        basis, basis_date = ('due', _day(due)) if due else ('stage_entry', _day(entered or doc.updated_at))
        age = (self.cutoff - basis_date).days
        self.rows.append({
            'key': f'{doc._meta.label_lower}:{doc.pk}{":" + key if key else ""}', 'stage': stage, 'stageLabel': STAGE_LABEL[stage],
            'resource': doc.RESOURCE, 'recordId': str(doc.pk), 'documentNo': doc.document_no or 'Draft', 'status': doc.status,
            'link': record_link(doc.RESOURCE, doc.pk), 'description': line, 'action': action,
            'qty': _q(qty), 'uom': uom, 'value': _q(value),
            'ownerRoles': [role_label(r) for r in owner_roles], 'ownerUser': _who(owner_user),
            'basis': basis, 'basisDate': basis_date.isoformat(), 'ageDays': age, 'band': band(age), 'bandLabel': BAND_LABEL[band(age)],
            'entityId': str(doc.entity_id), 'projectId': str(doc.project_id) if doc.project_id else None, 'siteId': str(doc.site_id) if doc.site_id else None,
        })

    # ---- stages -------------------------------------------------------------------------------------------
    def demand(self):
        for mr in self.scoped(m.MaterialRequest, status__in=['in_review', 'approved']).select_related('created_by').prefetch_related('lines__item', 'lines__uom'):
            if mr.status == 'in_review':
                self.add('demand', mr, 'Review material request', due=mr.need_by, line=f'{mr.lines.count()} line(s) · need by {mr.need_by:%d %b %Y}')
                continue
            for ln in mr.lines.all():
                if ln.open_to_indent > 0:
                    self.add('demand', mr, 'Raise indent', owner_roles=['PROCUREMENT_BUYER'], due=mr.need_by, key=str(ln.pk),
                             line=ln.item.name, qty=ln.open_to_indent, uom=ln.uom.code)
        for ind in self.scoped(m.Indent, status__in=['in_review', 'approved']).prefetch_related('lines__item', 'lines__uom'):
            if ind.status == 'in_review':
                self.add('demand', ind, 'Review indent', due=ind.required_by, line=f'{ind.lines.count()} line(s)')
                continue
            for ln in ind.lines.all():
                if ln.to_source > 0:
                    self.add('demand', ind, 'Source via RFQ / PO', owner_roles=['PROCUREMENT_BUYER'], due=ind.required_by, key=str(ln.pk),
                             line=ln.item.name, qty=ln.to_source, uom=ln.uom.code)

    def sourcing(self):
        for rfq in self.scoped(m.Rfq, status__in=['draft', 'published', 'opened']).select_related('created_by'):
            if rfq.status == 'published':
                self.add('sourcing', rfq, 'Vendors submitting sealed bids', owner_roles=['VENDOR_EXTERNAL'], due=rfq.bid_deadline, line=rfq.title)
            elif rfq.status == 'opened':
                self.add('sourcing', rfq, 'Compare quotations & award', owner_roles=['PROCUREMENT_BUYER'], owner_user=rfq.created_by,
                         entered=rfq.opened_at, line=rfq.title)
            else:
                self.add('sourcing', rfq, 'Publish RFQ', owner_roles=['PROCUREMENT_BUYER'], owner_user=rfq.created_by, entered=rfq.created_at, line=rfq.title)
        for aw in self.scoped(m.Award, status__in=['draft', 'returned', 'in_review', 'approved']).select_related('created_by').prefetch_related('lines__vendor', 'lines__rfq_line__item', 'lines__rfq_line__uom'):
            if aw.status in ('draft', 'returned', 'in_review'):
                self.add('sourcing', aw, 'Submit award for approval', owner_roles=['PROCUREMENT_BUYER'], owner_user=aw.created_by, entered=aw.updated_at)
                continue
            opened = [ln for ln in aw.lines.all() if ln.open_qty > 0]
            if opened:
                approved = self.approved_at(aw)
                for ln in opened:
                    self.add('sourcing', aw, 'Raise purchase order', owner_roles=['PROCUREMENT_BUYER'], entered=approved, key=str(ln.pk),
                             line=f'{ln.rfq_line.item.name} · {ln.vendor.legal_name}', qty=ln.open_qty, uom=ln.rfq_line.uom.code, value=ln.open_qty * ln.rate)

    def purchase_orders(self):
        pos = self.scoped(m.PurchaseOrder, status__in=['draft', 'returned', 'in_review', 'released', 'amending'])
        for po in pos.select_related('vendor', 'created_by').prefetch_related('lines__item', 'lines__uom', 'lines__schedule'):
            if po.status in ('draft', 'returned', 'in_review'):
                self.add('po', po, 'Submit PO for signature', owner_roles=['PROCUREMENT_BUYER'], owner_user=po.created_by, entered=po.updated_at,
                         line=po.vendor.legal_name, value=po.total)
                continue
            for ln in po.lines.all():
                if ln.outstanding <= 0:continue
                # Earliest schedule lot not yet covered by cumulative receipts is the delivery due date.
                due, cum = None, Decimal('0')
                for s in sorted(ln.schedule.all(), key=lambda s: s.due_date):
                    cum += s.qty
                    if cum > ln.received_qty:due = s.due_date;break
                self.add('po', po, 'Deliver against schedule', owner_roles=['VENDOR_EXTERNAL'], owner_user=None, due=due, entered=po.released_at,
                         key=str(ln.pk), line=f'{ln.item.name} · {po.vendor.legal_name}', qty=ln.outstanding, uom=ln.uom.code, value=ln.outstanding * ln.rate)

    def receipts(self):
        for g in self.scoped(m.GateEntry, status='draft').select_related('po__vendor', 'created_by'):
            grn = getattr(g, 'receipt', None)
            if grn and grn.status in ('cancelled', 'rejected'):grn = None
            doc = grn if grn and self.authz.can(grn.RESOURCE, 'view', grn).allowed else g
            action = 'Count & post GRN' if doc is g else ('Correct GRN' if doc.status == 'returned' else 'Complete GRN')
            self.add('receipt', doc, action, owner_roles=['STORE_KEEPER'], entered=g.created_at, line=f'{g.po.vendor.legal_name} · DC {g.challan_no} · {g.vehicle}')

    def quality(self):
        open_qi = {}
        for qi in self.scoped(m.QualityInspection, status__in=['draft', 'returned', 'in_review']).select_related('lot__item', 'lot__uom', 'created_by'):
            open_qi[qi.lot_id] = qi
            self.add('qc', qi, 'Record QC results', owner_roles=['QA_INSPECTOR'], owner_user=qi.created_by, entered=qi.created_at,
                     line=f'{qi.lot.item.name} · batch {qi.lot.batch}', qty=qi.sampled_qty, uom=qi.lot.uom.code)
        lots = self.scoped(m.StockLot).select_related('item', 'uom')
        held = {r['lot']: r['q'] for r in m.StockEvent.objects.filter(lot__in=lots, condition__in=['quarantine', 'hold']).values('lot').annotate(q=Sum('qty')) if r['q'] > 0}
        for lot in lots.filter(pk__in=held):
            if lot.pk in open_qi:continue
            self.add('qc', lot, 'Inspect / disposition held stock', owner_roles=['QA_INSPECTOR'], entered=lot.created_at,
                     line=f'{lot.item.name} · batch {lot.batch}{" · heat " + lot.heat if lot.heat else ""}', qty=held[lot.pk], uom=lot.uom.code)

    def invoices(self):
        from .billing_entitlements import accepted_base, posted_base
        from .material_billing import EXCLUDED
        grns = self.scoped(m.GoodsReceipt, status='posted').select_related('gate__po__vendor')
        # Unbilled accepted quantity is AP work: shown only to users who may view supplier bills in this project.
        if self.authz.check('material_bill', 'view', entity_id=self.project.entity_id, project_id=self.project.pk).allowed:
            for grn in grns:
                posted = self.approved_at(grn)
                for ln in grn.lines.filter(schedule__isnull=False).select_related('item', 'uom', 'schedule__line'):
                    factor = posted_base(ln) / ln.qty
                    accepted = accepted_base(ln) / factor
                    claimed = sum(ln.bill_lines.exclude(bill__status__in=EXCLUDED).values_list('qty', flat=True), Decimal('0'))
                    open_qty = accepted - claimed
                    if open_qty > 0:
                        self.add('invoice', grn, 'Book supplier invoice', owner_roles=['AP_AR_MAKER'], entered=posted, key=str(ln.pk),
                                 line=f'{ln.item.name} · {grn.gate.po.vendor.legal_name}', qty=open_qty, uom=ln.uom.code, value=open_qty * ln.schedule.line.rate)
        for bill in self.scoped(m.MaterialBill, status__in=['draft', 'on_hold', 'returned', 'in_review']).select_related('vendor', 'created_by'):
            action = 'Resolve match exceptions' if bill.status == 'on_hold' else 'Correct & resubmit' if bill.status == 'returned' else 'Match & submit invoice'
            self.add('invoice', bill, action, owner_roles=['AP_AR_MAKER'], owner_user=bill.created_by, entered=bill.updated_at,
                     line=f'{bill.vendor.legal_name} · inv {bill.invoice_no}', value=bill.net_payable)

    def returns(self):
        for r in self.scoped(m.PurchaseReturn, status__in=['draft', 'returned', 'in_review', 'approved']).select_related('vendor', 'created_by'):
            action, roles = ('Dispatch through gate', ['GATE_OPERATOR']) if r.status == 'approved' else ('Submit purchase return', ['STORE_KEEPER'])
            self.add('returns', r, action, owner_roles=roles, owner_user=None if r.status == 'approved' else r.created_by,
                     entered=self.approved_at(r) if r.status == 'approved' else r.updated_at, line=r.vendor.legal_name)
        for c in self.scoped(m.PurchaseReturnCredit, status__in=['awaiting_credit', 'returned', 'rejected', 'in_review']).select_related('vendor'):
            self.add('returns', c, 'Record vendor credit note', owner_roles=['AP_AR_MAKER'], entered=c.created_at, line=c.vendor.legal_name, value=c.expected_amount)

    def transit(self):
        qs = m.MaterialTransfer.objects.filter(status__in=['dispatched', 'part_received']).filter(self.authz.scope_q('material_transfer', 'view'))
        for t in qs.filter(Q(project=self.project) | Q(destination_project=self.project)).select_related('destination_project'):
            self.add('transit', t, 'Receive at destination store', owner_roles=['STORE_KEEPER'], entered=t.dispatched_at,
                     line=f'To {t.destination_project.code} · {t.vehicle or "vehicle not recorded"}')

    def build(self):
        for step in (self.demand, self.sourcing, self.purchase_orders, self.receipts, self.quality, self.invoices, self.returns, self.transit):step()
        order = {k: i for i, (k, _) in enumerate(STAGES)}
        self.rows.sort(key=lambda r: (order[r['stage']], -r['ageDays'], r['documentNo']))
        return self.rows


def apply_filters(rows, *, stage=None, band_key=None, overdue=False):
    out = rows
    if stage:out = [r for r in out if r['stage'] == stage]
    if band_key:out = [r for r in out if r['band'] == band_key]
    if overdue:out = [r for r in out if r['ageDays'] > 0 and r['basis'] == 'due']
    return out


def summarize(rows):
    stages = []
    for key, label in STAGES:
        rs = [r for r in rows if r['stage'] == key]
        stages.append({'stage': key, 'label': label, 'count': len(rs), 'value': _q(sum((Decimal(r['value']) for r in rs if r['value']), Decimal('0'))),
                       'bands': {b: sum(1 for r in rs if r['band'] == b) for b, _ in BANDS}})
    return {'total': len(rows), 'overdue': sum(1 for r in rows if r['basis'] == 'due' and r['ageDays'] > 0),
            'over30': sum(1 for r in rows if r['ageDays'] > 30), 'stages': stages}


def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()


def build(authz, project, cutoff: date):
    return Builder(authz, project, cutoff).build()
