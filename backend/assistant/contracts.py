"""AI-03 tool contracts: list_contexts, search_records, get_record, get_kpi, find_sop, prepare_draft, create_review_link.

Every call runs as the signed-in ERP user (same RBAC resolver as the screens). Record types are an enum with an explicit
field allowlist per type — anything not listed (bank, PAN, salary, IDs, raw payloads) is never returned (field-level
redaction), and role-level masked fields are dropped on top. Drafts are assistant objects, not ERP records: the person
opens the review link, checks the prefilled ERP form and saves it there (AI-02 "open the ERP review screen").
"""
import hashlib
import re
from datetime import date, timedelta
from decimal import Decimal

from django.apps import apps
from django.core import signing
from django.db.models import Q, Sum
from django.utils import timezone

from iam.authz import Authz

REVIEW_TTL = 30 * 60  # seconds a review link stays valid
PAGE = 20

# type → (model label, list of (field, label)); FK fields render as their str(); only these fields ever leave the server.
RECORDS = {
    'material_request': ('procurement.MaterialRequest', [('purpose', 'Purpose'), ('need_by', 'Need by')]),
    'indent': ('procurement.Indent', [('required_by', 'Required by'), ('budget_code', 'Budget code')]),
    'rfq': ('procurement.Rfq', [('title', 'Title'), ('bid_deadline', 'Bid deadline'), ('revision', 'Revision')]),
    'purchase_order': ('procurement.PurchaseOrder', [('vendor', 'Vendor'), ('revision', 'Revision'), ('total', 'Total INR'),
                                                     ('delivery_terms', 'Delivery terms'), ('payment_terms', 'Payment terms'), ('released_at', 'Released at')]),
    'goods_receipt': ('procurement.GoodsReceipt', [('partial_reason', 'Partial reason'), ('exception_reason', 'Exception')]),
    'vendor': ('vendors.Vendor', [('legal_name', 'Legal name'), ('trade_name', 'Trade name'), ('vendor_type', 'Type'), ('city', 'City'),
                                 ('state', 'State'), ('block_reason', 'Block reason')]),  # PAN / GSTIN / bank never returned
    'work_order': ('contracts.WorkOrder', [('vendor', 'Contractor'), ('title', 'Title'), ('start_date', 'Start'), ('end_date', 'End'),
                                          ('total', 'Current value INR'), ('revision', 'Revision')]),
    'measurement': ('contracts.Measurement', [('wo', 'Work order'), ('measured_on', 'Measured on'), ('location', 'Location'),
                                             ('chainage', 'Chainage'), ('qty', 'Quantity'), ('amount', 'Amount INR')]),
    'contractor_bill': ('contracts.ContractorBill', [('wo', 'Work order'), ('vendor', 'Contractor'), ('ra_no', 'RA no.'), ('bill_date', 'Bill date'),
                                                    ('claimed_amount', 'Claimed INR'), ('gross', 'Gross INR')]),
    'dpr': ('projects.Dpr', [('report_date', 'Report date'), ('shift', 'Shift'), ('weather', 'Weather')]),
    'drawing': ('projects.DrawingRevision', [('drawing', 'Drawing'), ('revision_code', 'Revision'), ('purpose', 'Purpose'),
                                            ('issued_at', 'Issued at'), ('superseded_at', 'Superseded at')]),
    'eot': ('projects.EotClaim', [('cause', 'Cause'), ('claimed_days', 'Claimed days'), ('granted_days', 'Granted days')]),
    'qc_inspection': ('quality.Inspection', [('location', 'Location'), ('inspected_on', 'Inspected on'), ('passed', 'Passed'), ('blocking', 'Blocking')]),
    'snag': ('snags.Snag', [('summary', 'Summary'), ('location', 'Location'), ('severity', 'Severity'), ('blocking', 'Blocking'),
                           ('assignee', 'Assignee'), ('due_at', 'Due')]),
    'ra_bill': ('sales.RaBill', [('ra_no', 'RA no.'), ('kind', 'Kind'), ('bill_date', 'Bill date'), ('gross', 'Value of work INR'),
                                ('invoice_total', 'Invoice total INR')]),
    'client_certificate': ('sales.ClientCertificate', [('cert_no', 'Certificate no.'), ('cert_date', 'Date'), ('net_certified', 'Net certified INR'),
                                                       ('withheld_gross', 'Withheld INR'), ('due_date', 'Payment due')]),
    'machine': ('plant.Machine', [('code', 'Code'), ('name', 'Name'), ('category', 'Category'), ('ownership', 'Ownership'),
                                 ('registration_no', 'Registration')]),
    'machine_repair': ('plant.RepairJob', [('machine', 'Machine'), ('fault', 'Fault'), ('readiness', 'Readiness'), ('completed_at', 'Completed')]),
    'asset': ('assets.Asset', [('tag', 'Tag'), ('name', 'Name'), ('category', 'Category'), ('location', 'Location'), ('custodian', 'Custodian')]),
    'it_ticket': ('helpdesk.Ticket', [('summary', 'Summary'), ('category', 'Category'), ('priority', 'Priority'), ('assignee', 'Assignee'),
                                     ('resolve_due_at', 'Fix due')]),
}
TYPES = sorted(RECORDS)
TEXT_FIELDS = ('document_no', 'purpose', 'title', 'legal_name', 'trade_name', 'summary', 'name', 'tag', 'code', 'location', 'ra_no', 'cert_no')
KPIS = {
    'pending_approvals': ('count', 'Items waiting for your decision'),
    'open_purchase_orders': ('INR', 'Released / amending purchase orders and their value'),
    'open_material_requests': ('count', 'Material requests waiting in review'),
    'open_snags': ('count', 'Snags not yet closed or waived'),
    'overdue_snags': ('count', 'Open snags past their deadline'),
    'open_it_tickets': ('count', 'Your open / in-progress IT tickets (IT support: the desk)'),
}
DRAFT_TYPES = ['material_request']


def _model(t):
    return apps.get_model(RECORDS[t][0])


def _visible(user, authz, t):
    M = _model(t)
    if t == 'it_ticket':
        from helpdesk.services import visible_q
        q = visible_q(user, authz)
    elif t == 'vendor':  # vendor master is entity-wide (same as the vendor screens)
        q = authz.scope_q('vendor', 'view', project_field=None, site_field=None)
    else:
        q = authz.scope_q(M.RESOURCE, 'view')
    return M.objects.filter(q, org_id=user.org_id).distinct()


def _scope(qs, user, authz, scope):
    scope = scope or {}
    if scope.get('projectCode'):
        qs = qs.filter(project__code__iexact=str(scope['projectCode']).strip())
    if scope.get('siteCode'):
        qs = qs.filter(site__code__iexact=str(scope['siteCode']).strip())
    return qs


def _val(v):
    if v is None or isinstance(v, (bool, int, str)): return v
    if isinstance(v, Decimal): return f'{v.normalize():f}'
    if hasattr(v, 'isoformat'): return v.isoformat()
    return str(v)


def _link(obj):
    from workflow.engine import record_link
    return record_link(obj.RESOURCE, obj.pk)


def _summary(obj, t, masked):
    row = {'type': t, 'id': str(obj.pk), 'documentNo': obj.document_no or '(draft, not numbered yet)', 'status': obj.status,
           'project': obj.project.code if obj.project_id else None, 'site': obj.site.code if obj.site_id else None,
           'lastUpdated': obj.updated_at.isoformat(), 'link': _link(obj)}
    for f, label in RECORDS[t][1][:3]:
        if f not in masked: row[f] = _val(getattr(obj, f, None))
    return row


def list_contexts(user):
    return {'contexts': Authz(user).contexts(), 'recordTypes': TYPES, 'kpis': sorted(KPIS), 'draftTypes': DRAFT_TYPES}


def search_records(user, type, scope=None, filters=None, cursor=None):
    if type not in RECORDS: return {'error': 'INVALID_TYPE', 'allowed': TYPES}
    authz, f = Authz(user), filters or {}
    qs = _scope(_visible(user, authz, type), user, authz, scope).select_related('project', 'site')
    if f.get('status'): qs = qs.filter(status=str(f['status']))
    if f.get('text'):
        M, t = _model(type), str(f['text']).strip()
        names = {x.name for x in M._meta.concrete_fields}
        q = Q()
        for n in TEXT_FIELDS:
            if n in names: q |= Q(**{f'{n}__icontains': t})
        qs = qs.filter(q)
    for key, op in (('from', 'gte'), ('to', 'lte')):
        if f.get(key):
            try: qs = qs.filter(**{f'created_at__date__{op}': date.fromisoformat(str(f[key]))})
            except ValueError: return {'error': 'INVALID_DATE', 'field': key}
    start = int(cursor) if str(cursor or '').isdigit() else 0
    total = qs.count()
    masked = authz.masked_fields(_model(type).RESOURCE)
    rows = [_summary(o, type, masked) for o in qs.order_by('-created_at')[start:start + PAGE]]
    nxt = str(start + PAGE) if start + PAGE < total else None
    return {'type': type, 'count': total, 'items': rows, 'nextCursor': nxt, 'asOf': timezone.now().isoformat()}


def get_record(user, type, id):
    if type not in RECORDS: return {'error': 'INVALID_TYPE', 'allowed': TYPES}
    authz = Authz(user)
    qs = _visible(user, authz, type).select_related('project', 'site')
    obj = qs.filter(pk=id).first() if re.fullmatch(r'[0-9a-fA-F-]{36}', str(id)) else qs.filter(document_no__iexact=str(id).strip()).first()
    if not obj:  # not found and not visible are the same answer (no existence leak)
        return {'error': 'NOT_VISIBLE', 'message': f'No {type.replace("_", " ")} with that reference is visible to you.'}
    masked = authz.masked_fields(obj.RESOURCE)
    out = _summary(obj, type, masked)
    out['fields'] = [{'field': f, 'label': label, 'value': _val(getattr(obj, f, None))} for f, label in RECORDS[type][1] if f not in masked]
    out['redacted'] = sorted(masked)
    try:
        from workflow.engine import history
        out['history'] = [{k: _val(v) for k, v in h.items() if k in ('action', 'stage', 'by', 'at', 'note')} for h in history(obj)][-8:]
    except Exception:
        out['history'] = []
    return out


def get_kpi(user, key, scope=None, asOf=None):
    if key not in KPIS: return {'error': 'INVALID_KPI', 'allowed': sorted(KPIS)}
    now = timezone.now()
    if asOf and str(asOf)[:10] != timezone.localdate().isoformat():
        return {'error': 'AS_OF_UNSUPPORTED', 'message': 'Only current values are available from the assistant; use the module report for a past date.'}
    authz, unit, label = Authz(user), *KPIS[key]
    refs, value, extra = [], None, {}
    if key == 'pending_approvals':
        from workflow import engine
        items = list(engine.inbox(user))
        value, refs = len(items), [{'documentNo': d.document_no, 'link': engine.record_link(t.instance.resource, d.pk)} for t, d in items[:10]]
    else:
        t, flt = {'open_purchase_orders': ('purchase_order', Q(status__in=['released', 'amending'])),
                  'open_material_requests': ('material_request', Q(status='in_review')),
                  'open_snags': ('snag', ~Q(status__in=['draft', 'closed', 'waived', 'cancelled'])),
                  'overdue_snags': ('snag', ~Q(status__in=['draft', 'closed', 'waived', 'cancelled']) & Q(due_at__lt=now)),
                  'open_it_tickets': ('it_ticket', Q(status__in=['open', 'in_progress']))}[key]
        qs = _scope(_visible(user, authz, t), user, authz, scope).filter(flt)
        value = qs.count()
        if key == 'open_purchase_orders':
            extra = {'count': value}
            value = _val(qs.aggregate(s=Sum('total'))['s'] or Decimal('0'))
        refs = [{'documentNo': o.document_no, 'link': _link(o)} for o in qs.order_by('-created_at')[:10]]
    return {'key': key, 'label': label, 'value': value, 'unit': unit, **extra, 'scope': scope or {}, 'asOf': now.isoformat(), 'sourceRefs': refs}


def _knowledge_sections():
    from .gateway import knowledge
    text = knowledge()
    ver = hashlib.sha256(text.encode()).hexdigest()[:8]
    for part in re.split(r'^## ', text, flags=re.M)[1:]:
        title, _, body = part.partition('\n')
        m = re.search(r'Live (\d{1,2} \w{3} \d{4})', title)
        yield title.strip(), body.strip(), (m.group(1) if m else 'current') + f' · kb {ver}'


def find_sop(user, query, scope=None):
    from .gateway import _terms
    words = _terms(str(query or ''))
    if not words: return {'error': 'EMPTY_QUERY'}
    hits = []
    for title, body, version in _knowledge_sections():
        if scope and str(scope).lower() not in title.lower() and str(scope).lower() not in body.lower(): continue
        score = 2 * len(words & _terms(title)) + len(words & _terms(body))
        if score: hits.append((score, title, body, version))
    hits.sort(key=lambda h: -h[0])
    return {'query': query, 'excerpts': [{'section': t, 'version': v, 'excerpt': b[:900] + ('…' if len(b) > 900 else '')} for _, t, b, v in hits[:3]],
            'note': 'From the approved BridgeLink guide; cite the section and version.'}


# ---- drafts ----------------------------------------------------------------------------------------------------------------
def _err(errors, field, code, message, **kw):
    errors.append({'field': field, 'code': code, 'message': message, **kw})


def _parse_date(v):
    s = str(v or '').strip().lower()
    today = timezone.localdate()
    if s in ('today', 'aaj'): return today
    if s in ('tomorrow', 'kal'): return today + timedelta(days=1)
    if s in ('day after tomorrow', 'parso', 'parson'): return today + timedelta(days=2)
    try: return date.fromisoformat(s)
    except ValueError: return None


def prepare_draft(user, type, context=None, fields=None, evidenceIds=None):
    """Validate + normalise field suggestions; never creates an ERP record. Returns draft ref, suggestions and errors."""
    from core.models import Project, Site
    from masters.models import Item
    from projects.models import WbsNode
    from files.models import FileObject
    from .models import AssistantDraft
    if type not in DRAFT_TYPES: return {'error': 'INVALID_TYPE', 'allowed': DRAFT_TYPES}
    authz, ctx, f = Authz(user), context or {}, fields or {}
    errors, prov, out = [], {}, {}
    project = Project.objects.filter(org_id=user.org_id, code__iexact=str(ctx.get('projectCode') or '').strip()).first() if ctx.get('projectCode') else None
    if not project:
        mine = [p for e in authz.contexts() for p in e['projects']]
        if len(mine) == 1: project = Project.objects.get(pk=mine[0]['id']); prov['project'] = 'only project you are assigned to'
        else: _err(errors, 'project', 'PROJECT_REQUIRED', 'Which project is this for?', choices=[p['code'] for p in mine][:20])
    else: prov['project'] = 'you named it'
    if project and not authz.check('material_request', 'create_draft', entity_id=project.entity_id, project_id=project.pk).allowed:
        _err(errors, 'project', 'NOT_ALLOWED', 'You cannot raise material requests on this project.'); project = None
    site = None
    if project:
        out['projectId'], out['projectCode'] = str(project.pk), project.code
        if ctx.get('siteCode'):
            site = Site.objects.filter(project=project, code__iexact=str(ctx['siteCode']).strip()).first()
            if not site: _err(errors, 'site', 'WRONG_SITE', 'That site is not in this project.', choices=list(Site.objects.filter(project=project, is_active=True).values_list('code', flat=True)))
        if site: out['siteId'], out['siteCode'], prov['site'] = str(site.pk), site.code, 'you named it'
    need = _parse_date(f.get('needBy'))
    if not f.get('needBy'): need, prov['needBy'] = timezone.localdate() + timedelta(days=3), 'default: 3 days from today'
    elif not need: _err(errors, 'needBy', 'INVALID_DATE', 'Give the date as YYYY-MM-DD, "today" or "tomorrow".')
    else: prov['needBy'] = 'you said it'
    if need and need < timezone.localdate(): _err(errors, 'needBy', 'PAST_DATE', 'Required-by date cannot be in the past.'); need = None
    if need: out['needBy'] = need.isoformat()
    out['purpose'] = str(f.get('purpose') or '')[:200]
    lines = f.get('lines') or []
    if not lines: _err(errors, 'lines', 'LINES_REQUIRED', 'Which material and how much?')
    out['lines'] = []
    for i, ln in enumerate(lines[:30]):
        row, key = {}, f'lines[{i}]'
        txt = str(ln.get('item') or '').strip()
        items = Item.objects.filter(org_id=user.org_id, is_active=True)
        it = items.filter(code__iexact=txt).first() or None
        if not it and txt:
            cands = list(items.filter(name__icontains=txt).select_related('base_uom')[:6])
            if len(cands) == 1: it = cands[0]
            elif cands: _err(errors, f'{key}.item', 'AMBIGUOUS_ITEM', f'"{txt}" matches several items — which one?', choices=[f'{c.code} {c.name}' for c in cands])
            else: _err(errors, f'{key}.item', 'ITEM_NOT_FOUND', f'No catalogue item matches "{txt}".')
        elif not txt: _err(errors, f'{key}.item', 'ITEM_REQUIRED', 'Material is missing.')
        if it:
            row.update(itemId=str(it.pk), item=f'{it.code} {it.name}', uom=it.base_uom.code, uomId=str(it.base_uom_id))
            prov[f'{key}.item'] = 'catalogue match for "%s"' % txt
            if ln.get('uom') and str(ln['uom']).strip().lower() != it.base_uom.code.lower():
                _err(errors, f'{key}.qty', 'UOM_MISMATCH', f'This item is requested in {it.base_uom.code}; convert {ln["uom"]} before submitting.')
        try:
            q = Decimal(str(ln.get('qty')))
            if q <= 0: raise ValueError
            row['qty'] = f'{q.normalize():f}'
        except Exception:
            _err(errors, f'{key}.qty', 'INVALID_QTY', 'Quantity must be a positive number.')
        if project:
            w = str(ln.get('wbs') or '').strip()
            node = WbsNode.objects.filter(project=project, is_active=True, code__iexact=w).first() if w else None
            if node: row.update(wbsId=str(node.pk), wbs=f'{node.code} {node.name}'); prov[f'{key}.wbs'] = 'you named it'
            else: _err(errors, f'{key}.wbs', 'WBS_REQUIRED', 'Which WBS activity is this for?',
                       choices=[f'{n.code} {n.name}' for n in WbsNode.objects.filter(project=project, is_active=True, children__isnull=True).order_by('code')[:12]])
        row['remarks'] = str(ln.get('remarks') or '')[:200]
        out['lines'].append(row)
    ev = [str(x) for x in (evidenceIds or [])][:10]
    if ev:
        ok = set(str(x) for x in FileObject.objects.filter(pk__in=[x for x in ev if re.fullmatch(r'[0-9a-fA-F-]{36}', x)], org_id=user.org_id,
                                                           uploaded_by=user, is_removed=False).values_list('pk', flat=True))
        for x in ev:
            if x not in ok: _err(errors, 'evidenceIds', 'EVIDENCE_NOT_FOUND', 'Attachment not found among your uploads.', id=x)
        ev = [x for x in ev if x in ok]
    d = AssistantDraft.objects.create(org_id=user.org_id, user=user, type=type, project_id=project.pk if project else None,
                                      site_id=site.pk if site else None, fields=out, provenance=prov, errors=errors, evidence_ids=ev)
    return {'draftId': str(d.pk), 'version': d.version, 'type': type, 'fields': out, 'provenance': prov, 'errors': errors,
            'ready': not errors, 'next': 'Fix the errors by asking the user, then call prepare_draft again.' if errors else 'Call create_review_link and give the user the link.'}


def _signer():
    return signing.TimestampSigner(salt='assistant-draft-review')


def create_review_link(user, draftId, version):
    from .models import AssistantDraft
    d = AssistantDraft.objects.filter(pk=draftId if re.fullmatch(r'[0-9a-fA-F-]{36}', str(draftId)) else None, user=user).first()
    if not d: return {'error': 'NOT_FOUND'}
    if d.status != 'open': return {'error': 'DRAFT_CLOSED', 'status': d.status}
    if int(version or 0) != d.version: return {'error': 'VERSION_MISMATCH', 'current': d.version}
    if d.errors: return {'error': 'DRAFT_HAS_ERRORS', 'errors': d.errors}
    token = _signer().sign(f'{d.pk}:{d.version}:{user.pk}')
    return {'link': f'/procurement/material-requests/new?draft={d.pk}&t={token}', 'expiresInMinutes': REVIEW_TTL // 60,
            'note': 'The link opens the ERP form prefilled; the user checks it and saves the draft there. Nothing is saved yet.'}


def open_review(user, draft_id, token):
    """Validate a review link: signature, expiry, owner and version."""
    from .models import AssistantDraft
    try:
        raw = _signer().unsign(token, max_age=REVIEW_TTL)
    except signing.SignatureExpired:
        return None, 'LINK_EXPIRED'
    except signing.BadSignature:
        return None, 'BAD_LINK'
    did, ver, uid = raw.split(':')
    d = AssistantDraft.objects.filter(pk=did).first()
    if not d or did != str(draft_id) or uid != str(user.pk) or d.user_id != user.pk: return None, 'BAD_LINK'
    if d.status != 'open': return None, 'DRAFT_CLOSED'
    if int(ver) != d.version: return None, 'VERSION_MISMATCH'
    return d, None


DISPATCH = {'list_contexts': list_contexts, 'search_records': search_records, 'get_record': get_record, 'get_kpi': get_kpi,
            'find_sop': find_sop, 'prepare_draft': prepare_draft, 'create_review_link': create_review_link}
