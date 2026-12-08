"""PL-03 material / labour / manpower estimate and PL-04 resource requirement & rate analysis.

Per estimate line (BOQ item / WBS / manual take-off) the estimator builds resources:
    qty_before_wastage = line quantity × norm            (norm = 1 / productivity when entered as productivity)
    qty                = qty_before_wastage × (1 + wastage %)
    cost               = qty × snapshot rate             (rate copied from the dated rate master; null = missing)
Rounding stages: resource quantities 3 dp, resource cost 2 dp, line direct cost = Σ rounded costs, overhead on the
direct cost 2 dp, unit rate = amount ÷ quantity 2 dp. A missing rate blocks submission. The approved revision is the
frozen baseline; later master-rate rows never recost it, and a new revision must explain its variance.
"""
import csv
import io
import uuid
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from core.models import Project, Site
from core.services import DomainError, audit, business_date, check_version, emit, next_document_no
from masters.models import Uom
from workflow import engine

from .models import (RESOURCE_TYPES, BillOfQuantities, BoqLine, EstimateLine, EstimateResource, ProjectEstimate, ResourceRate,
                     WbsNode)

EDITABLE = ('draft', 'returned', 'rejected')
OPEN = ('draft', 'returned', 'in_review')
Q3, Q2 = Decimal('0.001'), Decimal('0.01')


def r3(v):
    return Decimal(v).quantize(Q3, rounding=ROUND_HALF_UP)


def r2(v):
    return Decimal(v).quantize(Q2, rounding=ROUND_HALF_UP)


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


# ---- rate master -------------------------------------------------------------------------------------------------------
def rate_as_of(entity_id, code, on):
    return ResourceRate.objects.filter(entity_id=entity_id, code=code, effective_from__lte=on).order_by('-effective_from').first()


@transaction.atomic
def add_rate(user, authz, entity, data):
    if not authz.check('resource_rate', 'create_draft', entity_id=entity.pk).allowed:
        deny('Not permitted to maintain rates')
    t = data['resource_type']
    if t not in RESOURCE_TYPES:
        raise DomainError('Choose material, labour, equipment or subcontract', field_errors={'resourceType': ['Invalid']})
    code = data['code'].strip().upper()
    if not code or not data['name'].strip() or not data['source'].strip():
        raise DomainError('Code, name and rate source are required', field_errors={'source': ['Required']})
    if data['rate'] < 0:
        raise DomainError('Rate cannot be negative', field_errors={'rate': ['Negative']})
    prev = ResourceRate.objects.filter(entity=entity, code=code).order_by('-effective_from').first()
    if prev and (prev.uom_id != data['uom'].pk or prev.resource_type != t):
        raise DomainError(f'{code} is measured in {prev.uom.code} as {prev.resource_type}; use a new code for a different basis', code='RATE_BASIS_CHANGED', status=409)
    if ResourceRate.objects.filter(entity=entity, code=code, effective_from=data['effective_from']).exists():
        raise DomainError('A rate for this code and date already exists; use a later effective date', code='DUPLICATE_RATE', status=409)
    r = ResourceRate.objects.create(org_id=entity.org_id, entity=entity, resource_type=t, code=code, name=data['name'].strip(), uom=data['uom'],
                                    rate=data['rate'], effective_from=data['effective_from'], source=data['source'].strip(), item=data.get('item'), created_by=user)
    audit('resource_rate.create', None, actor=user, org_id=entity.org_id, object_type='projects.resourcerate', object_id=str(r.pk),
          data={'code': code, 'rate': str(r.rate), 'from': str(r.effective_from)})
    return r


# ---- calculation -------------------------------------------------------------------------------------------------------
def calc_resource(res, line):
    if res.productivity:
        res.norm = (Decimal('1') / res.productivity).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)
    res.qty_before_wastage = r3(line.quantity * res.norm)
    res.qty = r3(res.qty_before_wastage * (1 + res.wastage_pct / 100))
    res.cost = r2(res.qty * res.rate) if res.rate is not None else Decimal('0')


def calculate(est):
    direct_total = Decimal('0')
    for line in est.lines.all():
        direct = Decimal('0')
        for res in line.resources.all():
            calc_resource(res, line)
            res.save(update_fields=['norm', 'qty_before_wastage', 'qty', 'cost'])
            direct += res.cost
        line.direct_cost = r2(direct)
        line.amount = r2(line.direct_cost * (1 + est.overhead_pct / 100))
        line.unit_rate = r2(line.amount / line.quantity)
        line.save(update_fields=['direct_cost', 'amount', 'unit_rate'])
        direct_total += line.direct_cost
    est.direct_cost = r2(direct_total)
    est.total = r2(sum((l.amount for l in est.lines.all()), Decimal('0')))
    est.overhead = est.total - est.direct_cost
    est.save(update_fields=['direct_cost', 'total', 'overhead'])


def issues(est):
    out = []
    for line in est.lines.prefetch_related('resources'):
        if not line.resources.all():
            out.append({'level': 'error', 'key': line.key, 'text': 'No resources built up'})
        for res in line.resources.all():
            if res.rate is None:
                out.append({'level': 'error', 'key': line.key, 'text': f'Missing rate for {res.code}'})
            elif res.rate_date and (est.rate_date - res.rate_date).days > 365:
                out.append({'level': 'warning', 'key': line.key, 'text': f'{res.code} rate is older than a year ({res.rate_date})'})
    return out


# ---- revisions ---------------------------------------------------------------------------------------------------------
def approved(project):
    return ProjectEstimate.objects.filter(project=project, status='approved').first()


@transaction.atomic
def create(user, authz, project, title, rate_date=None, overhead_pct=Decimal('0'), from_boq=False):
    project = Project.objects.select_for_update().get(pk=project.pk)
    obj = ProjectEstimate(org_id=project.org_id, entity_id=project.entity_id, project=project, created_by=user, updated_by=user,
                          title=(title or '').strip(), rate_date=rate_date or business_date(), overhead_pct=overhead_pct)
    if not authz.can(obj.RESOURCE, 'create_draft', obj).allowed:
        deny('Not permitted to estimate this project')
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    if not obj.title:
        raise DomainError('Give the estimate a title', field_errors={'title': ['Required']})
    if ProjectEstimate.objects.filter(project=project, status__in=OPEN).exists():
        raise DomainError('Continue the open estimate revision', code='ESTIMATE_OPEN', status=409)
    if not (Decimal('0') <= overhead_pct <= Decimal('100')):
        raise DomainError('Overhead must be 0–100 %', field_errors={'overheadPct': ['Invalid']})
    prev = approved(project)
    last = ProjectEstimate.objects.filter(project=project).aggregate(m=Max('revision_no'))['m']
    obj.revision_no = 0 if last is None else last + 1
    obj.previous = prev
    obj.document_no = next_document_no(project.entity, obj.DOC_TYPE)
    obj.save()
    if prev:
        for line in prev.lines.prefetch_related('resources'):
            res = list(line.resources.all())
            line.id, line.estimate = uuid.uuid4(), obj
            line._state.adding = True
            line.save()
            for x in res:
                x.id, x.line = uuid.uuid4(), line
                x._state.adding = True
                x.save()
    elif from_boq:
        boq = BillOfQuantities.objects.filter(project=project, status='approved').first()
        if not boq:
            raise DomainError('No approved client BOQ to start from', code='NO_BOQ', status=409)
        for i, b in enumerate(boq.lines.order_by('code'), start=1):
            EstimateLine.objects.create(estimate=obj, key=b.code, description=b.description[:500], uom=((b.snapshot or {}).get('work') or {}).get('uom') or b.work.uom.code,
                                        quantity=b.qty, qty_source=f'Client BOQ {boq.document_no} item {b.code}', boq_line=b, sort_order=i * 10)
    calculate(obj)
    audit('estimate.create', obj, actor=user, data={'revision': obj.revision_no, 'previous': prev.document_no if prev else None})
    return obj


def editable(user, authz, est):
    obj = ProjectEstimate.objects.select_for_update().get(pk=est.pk)
    if obj.status not in EDITABLE:
        raise DomainError('Only a draft or returned estimate can be edited', code='NOT_EDITABLE', status=409)
    if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
        deny()
    return obj


def touch(obj, user):
    obj.version += 1
    obj.updated_by = user
    obj.save(update_fields=['version', 'updated_by', 'updated_at'])


@transaction.atomic
def update(user, authz, est, version, data):
    obj = editable(user, authz, est)
    check_version(obj, version)
    for k in ('title', 'rate_date', 'overhead_pct', 'variance_note'):
        if k in data:
            setattr(obj, k, data[k])
    if not (Decimal('0') <= obj.overhead_pct <= Decimal('100')):
        raise DomainError('Overhead must be 0–100 %', field_errors={'overheadPct': ['Invalid']})
    obj.save()
    calculate(obj)
    touch(obj, user)
    return obj


def _line(obj, line, data):
    for k in ('key', 'description', 'uom', 'quantity', 'qty_source', 'sort_order'):
        if k in data:
            setattr(line, k, data[k].strip() if isinstance(data[k], str) else data[k])
    if 'wbs' in data:
        if data['wbs'] and data['wbs'].project_id != obj.project_id:
            raise DomainError('WBS of another project', code='WBS_SCOPE')
        line.wbs = data['wbs']
    if 'site' in data:
        if data['site'] and data['site'].project_id != obj.project_id:
            raise DomainError('Site of another project', code='SITE_SCOPE')
        line.site = data['site']
    if 'boq_line' in data:
        b = data['boq_line']
        if b and (b.boq.project_id != obj.project_id or b.boq.status != 'approved'):
            raise DomainError('Choose a line of the approved client BOQ', code='BOQ_SCOPE')
        line.boq_line = b
    line.key = (line.key or '').upper()
    if not line.key or not line.description or not line.uom or not line.qty_source:
        raise DomainError('Item code, description, UOM and quantity source are required', field_errors={'qtySource': ['Required']})
    if line.quantity is None or line.quantity <= 0:
        raise DomainError('Quantity must be positive', field_errors={'quantity': ['Positive']})
    if EstimateLine.objects.filter(estimate=obj, key=line.key).exclude(pk=line.pk).exists():
        raise DomainError(f'Item {line.key} already exists', code='DUPLICATE_LINE', status=409)


@transaction.atomic
def add_line(user, authz, est, data):
    obj = editable(user, authz, est)
    line = EstimateLine(estimate=obj)
    _line(obj, line, data)
    line.save()
    calculate(obj)
    touch(obj, user)
    return line


@transaction.atomic
def update_line(user, authz, line, data):
    obj = editable(user, authz, line.estimate)
    line = EstimateLine.objects.select_for_update().get(pk=line.pk)
    _line(obj, line, data)
    line.save()
    calculate(obj)
    touch(obj, user)
    return line


@transaction.atomic
def delete_line(user, authz, line):
    obj = editable(user, authz, line.estimate)
    line.delete()
    calculate(obj)
    touch(obj, user)


def _resource(obj, res, data):
    for k in ('resource_type', 'code', 'name', 'uom', 'norm', 'productivity', 'wastage_pct'):
        if k in data:
            setattr(res, k, data[k].strip() if isinstance(data[k], str) else data[k])
    res.code = (res.code or '').upper()
    if res.resource_type not in RESOURCE_TYPES:
        raise DomainError('Choose material, labour, equipment or subcontract', field_errors={'resourceType': ['Invalid']})
    if res.productivity is not None and res.productivity <= 0:
        raise DomainError('Productivity must be positive', field_errors={'productivity': ['Positive']})
    if res.productivity is None and (res.norm is None or res.norm <= 0):
        raise DomainError('Enter a positive norm or productivity', field_errors={'norm': ['Positive']})
    if res.norm is None:
        res.norm = Decimal('0')
    if not (Decimal('0') <= res.wastage_pct <= Decimal('100')):
        raise DomainError('Wastage must be 0–100 %', field_errors={'wastagePct': ['Invalid']})
    if 'rate' in data and data['rate'] is not None:  # manual rate with an explicit basis
        if not (data.get('rate_source') or '').strip():
            raise DomainError('State the basis of a manual rate', field_errors={'rateSource': ['Required']})
        res.rate, res.rate_source, res.rate_date, res.rate_ref = data['rate'], data['rate_source'].strip()[:300], obj.rate_date, None
    elif res.rate is None or data.get('refresh'):
        snap(obj, res)
    if EstimateResource.objects.filter(line=res.line, code=res.code).exclude(pk=res.pk).exists():
        raise DomainError(f'{res.code} is already in this build-up', code='DUPLICATE_RESOURCE', status=409)


def snap(obj, res):
    m = rate_as_of(obj.entity_id, res.code, obj.rate_date)
    if m:
        if not res.name:
            res.name = m.name
        if not res.uom:
            res.uom = m.uom.code
        if m.uom.code != res.uom:
            raise DomainError(f'{res.code} is rated per {m.uom.code}, not {res.uom}', code='UOM_MISMATCH', status=409)
        res.rate, res.rate_date, res.rate_source, res.rate_ref = m.rate, m.effective_from, m.source, m
    else:
        res.rate, res.rate_date, res.rate_source, res.rate_ref = None, None, '', None


@transaction.atomic
def add_resource(user, authz, line, data):
    obj = editable(user, authz, line.estimate)
    res = EstimateResource(line=line, name='', uom='')
    _resource(obj, res, data)
    if not res.name or not res.uom:
        raise DomainError('Name and UOM are required for a resource without a master rate', field_errors={'name': ['Required']})
    res.save()
    calculate(obj)
    touch(obj, user)
    return res


@transaction.atomic
def update_resource(user, authz, res, data):
    obj = editable(user, authz, res.line.estimate)
    res = EstimateResource.objects.select_for_update().get(pk=res.pk)
    _resource(obj, res, data)
    res.save()
    calculate(obj)
    touch(obj, user)
    return res


@transaction.atomic
def delete_resource(user, authz, res):
    obj = editable(user, authz, res.line.estimate)
    res.delete()
    calculate(obj)
    touch(obj, user)


@transaction.atomic
def refresh_rates(user, authz, est):
    """Re-snapshot every master-linked rate as of the estimate's rate date (drafts only)."""
    obj = editable(user, authz, est)
    n = 0
    for res in EstimateResource.objects.filter(line__estimate=obj).select_related('line'):
        if res.rate_ref_id or res.rate is None:
            snap(obj, res)
            res.save()
            n += 1
    calculate(obj)
    touch(obj, user)
    return n


IMPORT_COLUMNS = ['item_code', 'description', 'uom', 'quantity', 'qty_source', 'wbs_code', 'resource_type', 'resource_code', 'resource_name', 'resource_uom', 'norm', 'productivity', 'wastage_pct']


@transaction.atomic
def import_csv(user, authz, est, text):
    """All-or-nothing spreadsheet import; every row error is reported with its row number."""
    obj = editable(user, authz, est)
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in ('item_code', 'description', 'uom', 'quantity', 'resource_type', 'resource_code') if c not in (reader.fieldnames or [])]
    if missing:
        raise DomainError(f'Missing columns: {", ".join(missing)}', code='IMPORT_COLUMNS', field_errors={'file': [f'Expected columns: {", ".join(IMPORT_COLUMNS)}']})
    errors, lines = [], {}
    wbs = {w.code.upper(): w for w in WbsNode.objects.filter(project=obj.project)}

    def dec(v, field, row, positive=False, allow_blank=True):
        if v in (None, ''):
            if allow_blank:
                return None
            errors.append(f'Row {row}: {field} is required')
            return None
        try:
            d = Decimal(str(v).replace(',', '').strip())
        except Exception:
            errors.append(f'Row {row}: {field} "{v}" is not a number')
            return None
        if d < 0 or (positive and d == 0):
            errors.append(f'Row {row}: {field} must be {"positive" if positive else "zero or more"}')
        return d
    for i, r in enumerate(reader, start=2):
        code = (r.get('item_code') or '').strip().upper()
        if not code:
            errors.append(f'Row {i}: item_code is required')
            continue
        q = dec(r.get('quantity'), 'quantity', i, positive=True, allow_blank=False)
        w = (r.get('wbs_code') or '').strip().upper()
        if w and w not in wbs:
            errors.append(f'Row {i}: WBS {w} is not in this project')
        ln = lines.setdefault(code, {'description': (r.get('description') or '').strip(), 'uom': (r.get('uom') or '').strip().upper(), 'quantity': q,
                                     'qty_source': (r.get('qty_source') or 'Spreadsheet import').strip(), 'wbs': wbs.get(w), 'resources': []})
        if ln['quantity'] != q:
            errors.append(f'Row {i}: {code} quantity differs from an earlier row')
        t = (r.get('resource_type') or '').strip().lower()
        if t not in RESOURCE_TYPES:
            errors.append(f'Row {i}: resource_type must be one of {", ".join(RESOURCE_TYPES)}')
        norm, prod = dec(r.get('norm'), 'norm', i), dec(r.get('productivity'), 'productivity', i)
        if not norm and not prod:
            errors.append(f'Row {i}: give a positive norm or productivity')
        ln['resources'].append({'resource_type': t, 'code': (r.get('resource_code') or '').strip().upper(), 'name': (r.get('resource_name') or '').strip(),
                                'uom': (r.get('resource_uom') or '').strip().upper(), 'norm': norm, 'productivity': prod,
                                'wastage_pct': dec(r.get('wastage_pct'), 'wastage_pct', i) or Decimal('0')})
    if not lines and not errors:
        errors.append('The file has no data rows')
    if errors:
        raise DomainError(f'{len(errors)} row error(s); nothing was imported', code='IMPORT_INVALID', field_errors={'file': errors[:50]})
    made = 0
    for code, ln in lines.items():
        line = EstimateLine.objects.filter(estimate=obj, key=code).first() or EstimateLine(estimate=obj, key=code)
        _line(obj, line, {k: ln[k] for k in ('description', 'uom', 'quantity', 'qty_source', 'wbs')})
        line.save()
        for x in ln['resources']:
            res = EstimateResource.objects.filter(line=line, code=x['code']).first() or EstimateResource(line=line, name='', uom='')
            _resource(obj, res, x)
            if not res.name or not res.uom:
                raise DomainError(f'{code}/{x["code"]}: name and UOM needed when no master rate exists', code='IMPORT_INVALID')
            res.save()
            made += 1
    calculate(obj)
    touch(obj, user)
    audit('estimate.import', obj, actor=user, data={'lines': len(lines), 'resources': made})
    return {'lines': len(lines), 'resources': made}


def variance(est):
    prev = est.previous
    if not prev:
        return {'previous': None, 'lines': [], 'byType': [], 'total': {'previous': None, 'current': str(est.total), 'diff': None}}
    old = {l.key: l for l in prev.lines.prefetch_related('resources')}
    new = {l.key: l for l in est.lines.prefetch_related('resources')}
    rows = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a and b and a.amount == b.amount and a.quantity == b.quantity:
            continue
        rows.append({'key': k, 'description': (b or a).description, 'previousQty': str(a.quantity) if a else None, 'currentQty': str(b.quantity) if b else None,
                     'previousAmount': str(a.amount) if a else None, 'currentAmount': str(b.amount) if b else None,
                     'diff': str((b.amount if b else 0) - (a.amount if a else 0)), 'change': 'added' if not a else 'removed' if not b else 'changed'})

    def by_type(e):
        t = defaultdict(Decimal)
        for r in EstimateResource.objects.filter(line__estimate=e):
            t[r.resource_type] += r.cost
        return t
    to, tn = by_type(prev), by_type(est)
    return {'previous': {'id': str(prev.pk), 'documentNo': prev.document_no, 'revision': prev.revision_no}, 'lines': rows,
            'byType': [{'type': t, 'previous': str(to.get(t, 0)), 'current': str(tn.get(t, 0)), 'diff': str(tn.get(t, 0) - to.get(t, 0))} for t in RESOURCE_TYPES],
            'total': {'previous': str(prev.total), 'current': str(est.total), 'diff': str(est.total - prev.total)}}


def requirements(est, group='resource'):
    """PL-04 resource requirement: quantities and cost by resource, optionally split by WBS or site."""
    agg = defaultdict(lambda: {'qtyBeforeWastage': Decimal('0'), 'qty': Decimal('0'), 'cost': Decimal('0')})
    meta = {}
    for r in EstimateResource.objects.filter(line__estimate=est).select_related('line__wbs', 'line__site'):
        part = r.line.wbs.code if group == 'wbs' and r.line.wbs_id else r.line.site.code if group == 'site' and r.line.site_id else ''
        k = (part, r.code)
        a = agg[k]
        a['qtyBeforeWastage'] += r.qty_before_wastage
        a['qty'] += r.qty
        a['cost'] += r.cost
        meta[k] = (r.resource_type, r.name, r.uom, r.rate, r.rate_date, r.rate_source)
    out = []
    for (part, code), a in sorted(agg.items()):
        t, n, u, rate, rd, src = meta[(part, code)]
        out.append({'group': part or None, 'code': code, 'type': t, 'name': n, 'uom': u, 'qtyBeforeWastage': str(a['qtyBeforeWastage']), 'qty': str(a['qty']),
                    'rate': None if rate is None else str(rate), 'rateDate': str(rd) if rd else None, 'rateSource': src, 'cost': str(a['cost']), 'missingRate': rate is None})
    return out


@transaction.atomic
def transition(user, authz, est, action, version, note=''):
    obj = ProjectEstimate.objects.select_for_update().get(pk=est.pk)
    check_version(obj, version)
    if action == 'submit' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'submit', obj).allowed:
            deny()
        calculate(obj)
        errs = [i for i in issues(obj) if i['level'] == 'error']
        if not obj.lines.exists():
            raise DomainError('Add estimate lines before submitting', code='EMPTY_ESTIMATE', status=409)
        if errs:
            raise DomainError(f'{len(errs)} blocking issue(s): ' + '; '.join(f"{e['key']} {e['text']}" for e in errs[:5]), code='MISSING_RATE', status=409)
        if obj.previous and not obj.variance_note.strip():
            raise DomainError('Explain the variance from the approved estimate before submitting', code='VARIANCE_NOTE_REQUIRED', status=409)
        engine.submit(obj, user, amount=obj.total)
        obj.status = 'in_review'
    elif action in ('approve', 'return', 'reject') and obj.status == 'in_review':
        if action != 'approve' and not note.strip():
            raise DomainError('Record the reason', field_errors={'note': ['Required']})
        outcome = engine.decide(obj, user, action, note, authz=authz)
        if outcome == 'approved':
            prev = ProjectEstimate.objects.select_for_update().filter(project=obj.project, status='approved').exclude(pk=obj.pk).first()
            if prev:
                prev.status = 'superseded'
                prev.save(update_fields=['status'])
            obj.approved_at = timezone.now()
        if outcome in ('approved', 'returned', 'rejected'):
            obj.status = outcome
    elif action == 'cancel' and obj.status in EDITABLE:
        if not authz.can(obj.RESOURCE, 'edit_draft', obj).allowed:
            deny()
        obj.status = 'cancelled'
    else:
        raise DomainError('Invalid estimate transition', code='INVALID_TRANSITION', status=409)
    obj.version += 1
    obj.updated_by = user
    obj.save()
    audit(f'estimate.{action}', obj, actor=user, reason=note)
    emit(f'estimate.{action}', f'estimate:{obj.pk}:{obj.version}', {'id': str(obj.pk)})
    return obj
