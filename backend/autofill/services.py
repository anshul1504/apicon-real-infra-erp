"""AUTO-01 provenance, AUTO-02 recent selections + templates, AUTO-05 form metrics."""
import re
import statistics
from datetime import timedelta

from django.apps import apps
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from core.services import DomainError, audit
from iam.authz import Authz

from .models import (BASELINE, METRIC_FORMS, OUTCOMES, RECENT_KINDS, SOURCES, TEMPLATE_FORMS, FieldProvenance, FormSession, FormTemplate,
                     RecentSelection)

# ---- AUTO-01 field provenance ---------------------------------------------------------------------------------------
# resource: (model label, statuses where fields may still be overridden, measured/financial field pattern)
PROVENANCE = {
    'material_request': ('procurement.MaterialRequest', {'draft', 'returned'}, r'^lines\[\d+\]\.qty$'),
    'dpr': ('projects.Dpr', {'draft', 'returned'}, r'^(lines\[\d+\]\.qty|resources\[\d+\]\.(count|hours|idleHours))$'),
    'quality_snag': ('snags.Snag', {'draft', 'open'}, r'^$'),
    'labour_worker': ('labour.LabourWorker', {'draft', 'returned'}, r'^$'),
    'goods_receipt': ('procurement.GoodsReceipt', {'draft', 'returned'}, r'^lines\[\d+\]\.(qty|acceptedQty|rejectedQty|rate)$'),
}


def _record(user, resource, record_id):
    if resource not in PROVENANCE: raise DomainError('This record type does not keep field provenance', field_errors={'resource': ['Unsupported']})
    model = apps.get_model(PROVENANCE[resource][0])
    try: obj = model.objects.filter(pk=record_id, org_id=user.org_id).first()
    except Exception: obj = None
    if not obj or not Authz(user).can(resource, 'view', obj).allowed: raise Http404
    return obj


def provenance_list(user, resource, record_id):
    _record(user, resource, record_id)
    return list(FieldProvenance.objects.filter(resource=resource, record_id=record_id).order_by('field'))


@transaction.atomic
def provenance_record(user, resource, record_id, fields):
    """Record where each field came from. Originals are preserved; measured overrides of approved baseline data need a reason."""
    obj = _record(user, resource, record_id)
    _, editable, measured = PROVENANCE[resource]
    if obj.status not in editable:
        raise DomainError('Field sources can only be recorded while the record is a draft', code='NOT_DRAFT', status=409)
    if not Authz(user).can(resource, 'edit_draft', obj).allowed and obj.created_by_id != user.pk: raise Http404
    errors = {}
    for f in fields:
        name, origin = f['field'], f['origin']
        if origin not in SOURCES: errors[name] = ['Unknown source']; continue
        overridden = origin != 'user' and f.get('original') is not None and f.get('value') != f.get('original')
        if overridden and origin in BASELINE and re.match(measured, name) and not (f.get('reason') or '').strip():
            errors[name] = ['Give a reason: this measured value differs from the approved source']
    if errors: raise DomainError('A reason is needed for changed measured values', code='REASON_REQUIRED', field_errors=errors)
    out = []
    for f in fields:
        name, origin = f['field'], f['origin']
        overridden = origin != 'user' and f.get('original') is not None and f.get('value') != f.get('original')
        row = FieldProvenance.objects.select_for_update().filter(resource=resource, record_id=record_id, field=name).first()
        if not row:
            row = FieldProvenance(org_id=user.org_id, resource=resource, record_id=record_id, field=name, origin=origin, origin_ref=(f.get('originRef') or '')[:120],
                                  original_value=f.get('original') if origin != 'user' else f.get('value'), by=user)
        elif row.origin != 'user' and row.original_value is not None and f.get('value') != row.original_value:
            overridden = True  # preserved original from an earlier save stays the comparison point
            if row.origin in BASELINE and re.match(measured, name) and not (f.get('reason') or row.reason).strip():
                raise DomainError('A reason is needed for changed measured values', code='REASON_REQUIRED', field_errors={name: ['Reason required']})
        row.value, row.by = f.get('value'), user
        row.source = 'user' if overridden else row.origin
        if f.get('reason'): row.reason = f['reason'][:500]
        row.save()
        out.append(row)
    changed = [r.field for r in out if r.source == 'user' and r.origin != 'user']
    if changed:  # only a user overriding an auto-filled value is an audit fact; plain autofill stays in FieldProvenance
        audit('autofill.override', obj, actor=user, reason='; '.join(r.reason for r in out if r.reason)[:500], data={'fields': changed[:50]})
    return out


def provenance_out(r):
    return {'field': r.field, 'origin': r.origin, 'originRef': r.origin_ref, 'original': r.original_value, 'source': r.source, 'value': r.value,
            'overridden': r.source == 'user' and r.origin != 'user', 'reason': r.reason, 'by': r.by.get_full_name() or r.by.email, 'at': r.updated_at}


# ---- AUTO-02 recent selections --------------------------------------------------------------------------------------
def _recent_lookup(user, kind, ids):
    """Only objects the user can see in their own organisation are remembered (label resolved server-side)."""
    authz = Authz(user)
    ids = [i for i in ids if re.fullmatch(r'[0-9a-fA-F-]{36}', str(i))]
    if kind == 'item':
        from masters.models import Item
        return {str(o.pk): f'{o.code} — {o.name}' for o in Item.objects.filter(org_id=user.org_id, pk__in=ids, is_active=True)}
    if kind == 'trade':
        from labour.models import LabourTrade
        return {str(o.pk): f'{o.code} — {o.name}' for o in LabourTrade.objects.filter(org_id=user.org_id, pk__in=ids)}
    if kind == 'vendor':
        from vendors.models import Vendor
        qs = Vendor.objects.filter(org_id=user.org_id, pk__in=ids).filter(authz.scope_q('vendor', 'view', project_field=None, site_field=None))
        return {str(o.pk): f'{o.document_no} — {o.legal_name}' for o in qs}
    if kind == 'wbs':
        from projects.models import WbsNode
        out = {}
        for n in WbsNode.objects.filter(project__org_id=user.org_id, pk__in=ids, is_active=True).select_related('project'):
            if authz.check('wbs', 'view', entity_id=n.project.entity_id, project_id=n.project_id).allowed: out[str(n.pk)] = f'{n.code} {n.name}'
        return out
    if kind == 'worker':
        from labour.models import LabourWorker
        qs = LabourWorker.objects.filter(org_id=user.org_id, pk__in=ids).filter(authz.scope_q('labour_worker', 'view'))
        return {str(o.pk): f'{o.document_no} — {o.name}' for o in qs}
    if kind == 'work_order':
        from contracts.models import WorkOrder
        qs = WorkOrder.objects.filter(org_id=user.org_id, pk__in=ids).filter(authz.scope_q('work_order', 'view'))
        return {str(o.pk): f'{o.document_no} — {o.title}' for o in qs}
    raise DomainError('Unknown selection kind', field_errors={'kind': [f'One of {", ".join(RECENT_KINDS)}']})


def recent_push(user, kind, ids):
    labels = _recent_lookup(user, kind, ids[:20])
    now = timezone.now()
    for oid, label in labels.items():
        row, made = RecentSelection.objects.get_or_create(user=user, kind=kind, object_id=oid, defaults={'label': label[:300], 'used_at': now})
        if not made:
            row.uses, row.used_at, row.label = row.uses + 1, now, label[:300]
            row.save(update_fields=['uses', 'used_at', 'label'])
    stale = RecentSelection.objects.filter(user=user, kind=kind).order_by('-used_at').values_list('pk', flat=True)[30:]
    RecentSelection.objects.filter(pk__in=list(stale)).delete()  # keep the list short
    return len(labels)


def recent_list(user, kind, limit=8):
    rows = list(RecentSelection.objects.filter(user=user, kind=kind).order_by('-used_at')[:limit * 2])
    still = _recent_lookup(user, kind, [str(r.object_id) for r in rows]) if rows else {}  # drop archived / no-longer-visible objects
    return [{'id': str(r.object_id), 'label': still[str(r.object_id)], 'uses': r.uses, 'usedAt': r.used_at} for r in rows if str(r.object_id) in still][:limit]


# ---- AUTO-02 reusable templates -------------------------------------------------------------------------------------
# Only these keys are stored; record identity, dates, status and approvals never travel in a template.
TEMPLATE_KEYS = {
    'material_request': {'purpose': str, 'notes': str, 'lines': ['itemId', 'wbsId', 'qty', 'remarks']},
    'dpr': {'weather': str, 'remarks': str, 'resources': ['kind', 'category', 'contractor', 'count', 'hours']},
    'quality_snag': {'summary': str, 'description': str, 'location': str, 'category': str, 'severity': str, 'blocking': bool, 'requiredSteps': str},
}


def _clean_payload(form, payload):
    spec, out = TEMPLATE_KEYS[form], {}
    for k, t in spec.items():
        if k not in payload: continue
        v = payload[k]
        if isinstance(t, list):
            if not isinstance(v, list): raise DomainError('Invalid template', field_errors={k: ['List expected']})
            out[k] = [{kk: (row or {}).get(kk) for kk in t if (row or {}).get(kk) not in (None, '')} for row in v[:50] if isinstance(row, dict)]
        elif t is bool: out[k] = bool(v)
        else: out[k] = str(v or '')[:2000]
    if not out: raise DomainError('Nothing to save in this template', field_errors={'payload': ['Empty']})
    return out


def _template_project(user, project_id, form):
    if not project_id: return None
    from core.models import Project
    p = Project.objects.filter(pk=project_id, org_id=user.org_id).first()
    res = {'material_request': 'material_request', 'dpr': 'dpr', 'quality_snag': 'quality_snag'}[form]
    if not p or not Authz(user).check(res, 'view', entity_id=p.entity_id, project_id=p.pk).allowed: raise Http404
    return p


def templates_visible(user, form, project_id=None):
    qs = FormTemplate.objects.filter(org_id=user.org_id, form=form, is_archived=False)
    mine = Q(owner=user)
    shared = Q(shared=True) & (Q(project__isnull=True) | Q(project_id=project_id) if project_id else Q(project__isnull=True))
    return qs.filter(mine | shared).select_related('owner', 'project').order_by('-last_used_at', 'name')


def template_save(user, form, name, payload, project_id=None, shared=False):
    if form not in TEMPLATE_FORMS: raise DomainError('Templates are not available for this form', field_errors={'form': ['Unsupported']})
    p = _template_project(user, project_id, form)
    if shared and not p: raise DomainError('Pick a project to share a template with its team', field_errors={'projectId': ['Required to share']})
    name = (name or '').strip()[:120]
    if not name: raise DomainError('Name the template', field_errors={'name': ['Required']})
    if FormTemplate.objects.filter(owner=user, form=form, name__iexact=name, is_archived=False).exists():
        raise DomainError('You already have a template with this name', code='DUPLICATE_TEMPLATE', status=409, field_errors={'name': ['Duplicate']})
    t = FormTemplate.objects.create(org_id=user.org_id, owner=user, form=form, name=name, payload=_clean_payload(form, payload), project=p, shared=bool(shared))
    audit('template.saved', None, actor=user, org_id=user.org_id, object_type='autofill.formtemplate', object_id=str(t.pk), data={'form': form, 'shared': t.shared})
    return t


def template_get(user, pk):
    t = FormTemplate.objects.filter(pk=pk, org_id=user.org_id, is_archived=False).select_related('owner', 'project').first()
    if not t or not (t.owner_id == user.pk or (t.shared and (not t.project_id or _can_project(user, t)))): raise Http404
    return t


def _can_project(user, t):
    try: _template_project(user, t.project_id, t.form); return True
    except Http404: return False


def template_use(user, pk):
    """Apply: stale catalogue references are dropped with a warning instead of silently failing at save."""
    t = template_get(user, pk)
    payload, warnings = dict(t.payload), []
    if t.form == 'material_request' and payload.get('lines'):
        from masters.models import Item
        from projects.models import WbsNode
        ok_items = set(str(i) for i in Item.objects.filter(org_id=user.org_id, is_active=True, pk__in=[l.get('itemId') for l in payload['lines'] if l.get('itemId')]).values_list('pk', flat=True))
        ok_wbs = set(str(i) for i in WbsNode.objects.filter(project__org_id=user.org_id, is_active=True, pk__in=[l.get('wbsId') for l in payload['lines'] if l.get('wbsId')]).values_list('pk', flat=True))
        lines = []
        for l in payload['lines']:
            if l.get('itemId') not in ok_items: warnings.append('An item in this template is no longer active and was left out'); continue
            if l.get('wbsId') and l['wbsId'] not in ok_wbs: l = {**l, 'wbsId': None}; warnings.append('A WBS in this template is closed; pick the WBS again')
            lines.append(l)
        payload['lines'] = lines
    t.uses, t.last_used_at = t.uses + 1, timezone.now()
    t.save(update_fields=['uses', 'last_used_at'])
    return t, payload, sorted(set(warnings))


def template_archive(user, pk):
    t = template_get(user, pk)
    if t.owner_id != user.pk: raise DomainError('Only the owner can remove a template', code='FORBIDDEN', status=403)
    t.is_archived, t.version = True, t.version + 1
    t.save(update_fields=['is_archived', 'version', 'updated_at'])


def template_out(t, user):
    return {'id': str(t.pk), 'form': t.form, 'name': t.name, 'shared': t.shared, 'project': {'id': str(t.project_id), 'code': t.project.code} if t.project_id else None,
            'owner': t.owner.get_full_name() or t.owner.email, 'mine': t.owner_id == user.pk, 'uses': t.uses, 'lastUsedAt': t.last_used_at,
            'lines': len(t.payload.get('lines') or t.payload.get('resources') or []), 'version': t.version}


# ---- AUTO-05 form metrics -------------------------------------------------------------------------------------------
def metric_record(user, d):
    if d['form'] not in METRIC_FORMS: raise DomainError('Unknown form', field_errors={'form': ['Unsupported']})
    if d['outcome'] not in OUTCOMES: raise DomainError('Unknown outcome', field_errors={'outcome': ['Unsupported']})
    if d['finishedAt'] < d['startedAt']: raise DomainError('Finish is before start', field_errors={'finishedAt': ['Invalid']})
    dur = int((d['finishedAt'] - d['startedAt']).total_seconds() * 1000)
    if dur > 6 * 3600 * 1000: d['outcome'] = 'abandoned'  # a form left open all day is not a completion time
    total = max(0, d.get('fieldsTotal') or 0)
    project = None
    if d.get('projectId'):
        from core.models import Project
        project = Project.objects.filter(pk=d['projectId'], org_id=user.org_id).first()
    row, made = FormSession.objects.get_or_create(pk=d['sessionId'], defaults=dict(
        org_id=user.org_id, user=user, project=project, form=d['form'], started_at=d['startedAt'], finished_at=d['finishedAt'], duration_ms=min(dur, 2**31 - 1),
        fields_total=total, fields_prefilled=min(total, max(0, d.get('fieldsPrefilled') or 0)), fields_corrected=min(total, max(0, d.get('fieldsCorrected') or 0)),
        outcome=d['outcome'], error_code=(d.get('errorCode') or '')[:60], record_id=d.get('recordId'), device=(d.get('device') or '')[:10],
        sources=[s for s in (d.get('sources') or []) if s in SOURCES][:10]))
    if not made and row.user_id != user.pk: raise Http404
    return row, made


def _pct(a, b): return round(100 * a / b, 1) if b else None


def metric_summary(user, days=30, project_id=None):
    authz = Authz(user)
    ents = [e for e in {g.entity_id for g in authz.grantables} if authz.check('data_entry_metrics', 'view', entity_id=e).allowed]
    if not ents: raise DomainError('You cannot view data-entry metrics', code='FORBIDDEN', status=403)
    since = timezone.now() - timedelta(days=days)
    qs = FormSession.objects.filter(org_id=user.org_id, created_at__gte=since).filter(Q(project__isnull=True) | Q(project__entity_id__in=ents))
    if project_id: qs = qs.filter(project_id=project_id)
    out = []
    for form, (label, target) in METRIC_FORMS.items():
        rows = list(qs.filter(form=form).values('duration_ms', 'fields_total', 'fields_prefilled', 'fields_corrected', 'outcome', 'device'))
        done = [r for r in rows if r['outcome'] == 'saved']
        secs = sorted(r['duration_ms'] / 1000 for r in done)
        med = round(statistics.median(secs), 1) if secs else None
        p90 = round(secs[min(len(secs) - 1, int(len(secs) * 0.9))], 1) if secs else None
        tot = sum(r['fields_total'] for r in done)
        out.append({'form': form, 'label': label, 'targetSeconds': target, 'sessions': len(rows), 'saved': len(done), 'medianSeconds': med, 'p90Seconds': p90,
                    'meetsTarget': None if target is None or med is None else med <= target,
                    'prefilledPct': _pct(sum(r['fields_prefilled'] for r in done), tot), 'correctionPct': _pct(sum(r['fields_corrected'] for r in done), sum(r['fields_prefilled'] for r in done)),
                    'failurePct': _pct(sum(1 for r in rows if r['outcome'] == 'failed'), len(rows)),
                    'duplicatesPrevented': sum(1 for r in rows if r['outcome'] == 'duplicate_blocked'),
                    'abandoned': sum(1 for r in rows if r['outcome'] == 'abandoned'),
                    'mobileShare': _pct(sum(1 for r in rows if r['device'] in ('mobile', 'tablet')), len(rows))})
    return {'days': days, 'since': since, 'forms': out,
            'note': 'Targets are proposed UAT values (SRS AUTO-05): agree device, network and sample size with the client before sign-off.'}
