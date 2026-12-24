"""⭐ GST reverse-charge register: self-invoice numbering, tax split, month summary for GSTR-3B 3.1(d) / 4A(3)."""
from decimal import Decimal, ROUND_HALF_UP

from core.services import DomainError, audit
from .report_models import RcmEntry

# category → (label, default GST %, ITC normally eligible)
CATEGORIES = {'gta': ('GTA freight (goods transport agency)', Decimal('5'), False), 'gta12': ('GTA freight — 12 % option', Decimal('12'), True),
              'legal': ('Advocate / legal fees', Decimal('18'), True), 'security': ('Security services (non-company supplier)', Decimal('18'), True),
              'vehicle': ('Motor vehicle hire (non-company supplier)', Decimal('5'), False), 'govt': ('Services by Govt / local authority', Decimal('18'), True),
              'director': ('Director sitting fees', Decimal('18'), True), 'sponsorship': ('Sponsorship', Decimal('18'), True),
              'renting': ('Renting of commercial property from unregistered owner', Decimal('18'), True),
              'unregistered': ('Notified supply from unregistered person (sec 9(4))', Decimal('18'), True), 'import': ('Import of services', Decimal('18'), True)}
q = lambda v: Decimal(v).quantize(Decimal('0.01'), ROUND_HALF_UP)


def _fy(d): return f'{d.year % 100:02d}{(d.year + 1) % 100:02d}' if d.month >= 4 else f'{(d.year - 1) % 100:02d}{d.year % 100:02d}'


def create(user, entity, d):
    cat = d['category']
    if cat not in CATEGORIES: raise DomainError('Pick a reverse-charge category', field_errors={'category': ['Invalid']})
    taxable = q(d['taxable'])
    if taxable <= 0: raise DomainError('Taxable value must be more than zero', field_errors={'taxable': ['Invalid']})
    rate = q(d.get('rate') if d.get('rate') is not None else CATEGORIES[cat][1])
    own = (entity.gstin or '')[:2]
    sup_state = (d.get('supplierGstin') or '')[:2] or d.get('supplierState') or own
    tax = q(taxable * rate / 100)
    inter = bool(own and sup_state and sup_state != own) or cat == 'import'
    cg, z = (Decimal('0.00') if inter else q(tax / 2)), Decimal('0.00')
    fy = _fy(d['supplyDate'])
    n = RcmEntry.objects.filter(entity=entity, self_invoice_no__startswith=f'RCM/{entity.code}/{fy}/').count() + 1
    x = RcmEntry.objects.create(entity=entity, project_id=d.get('projectId'), self_invoice_no=f'RCM/{entity.code}/{fy}/{n:04d}', supply_date=d['supplyDate'],
                                category=cat, supplier=d['supplier'], supplier_gstin=(d.get('supplierGstin') or '').upper(), supplier_state=sup_state if not d.get('supplierGstin') else '',
                                invoice_ref=d.get('invoiceRef') or '', taxable=taxable, rate=rate, igst=tax if inter else z, cgst=cg, sgst=z if inter else tax - cg,
                                itc_eligible=d.get('itcEligible', CATEGORIES[cat][2]), paid_challan=d.get('paidChallan') or '', note=d.get('note') or '', created_by=user)
    audit('rcm.created', x, actor=user, org_id=entity.org_id, data={'no': x.self_invoice_no, 'tax': str(tax)})
    return x


def out(x):
    return {'id': str(x.pk), 'selfInvoiceNo': x.self_invoice_no, 'date': x.supply_date, 'category': x.category, 'categoryLabel': CATEGORIES.get(x.category, (x.category,))[0],
            'supplier': x.supplier, 'supplierGstin': x.supplier_gstin, 'invoiceRef': x.invoice_ref, 'taxable': str(x.taxable), 'rate': str(x.rate),
            'igst': str(x.igst), 'cgst': str(x.cgst), 'sgst': str(x.sgst), 'tax': str(x.igst + x.cgst + x.sgst), 'itcEligible': x.itc_eligible,
            'paidChallan': x.paid_challan, 'note': x.note, 'project': x.project.name if x.project_id else None}


def month(entity, start, end):
    rows = list(RcmEntry.objects.filter(entity=entity, supply_date__range=(start, end)).select_related('project'))
    tot = lambda f, rs: str(sum((getattr(r, f) for r in rs), Decimal(0)))
    elig = [r for r in rows if r.itc_eligible]
    return {'rows': [out(r) for r in rows],
            'summary': {'taxable': tot('taxable', rows), 'igst': tot('igst', rows), 'cgst': tot('cgst', rows), 'sgst': tot('sgst', rows),
                        'liability': str(sum((r.igst + r.cgst + r.sgst for r in rows), Decimal(0))),
                        'itc': str(sum((r.igst + r.cgst + r.sgst for r in elig), Decimal(0))),
                        'unpaid': sum(1 for r in rows if not r.paid_challan)}}
