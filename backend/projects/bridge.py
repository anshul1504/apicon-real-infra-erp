"""⭐ Bridge registers for a govt bridge contractor.

Structure register: foundations / piles / wells / pile caps / piers / pier caps / abutments / bearings / spans / girders /
deck slabs / expansion joints with planned construction stages. Stages are recorded in order; each recorded stage is
append-only, carries pour-card / DPR / IE references, and is verified by QA.

Engineering checks applied when a stage is recorded:
  * Piling – boring: actual founding level shallower than design needs an IE approval reference;
             concreting: over-consumption > 10 % is flagged, under-consumption (< theoretical) needs IE approval;
             integrity test with a defect needs IE approval.
  * Girder – stressing: measured vs theoretical elongation outside ±5 % per cable is flagged and needs IE approval;
             jack calibration reference required. Grouting needs flow-cone and cube results.
             Launching only after stressing and grouting, and when the 28-day cube strength meets the design strength.
  * BBS    – weight = Σ members × bars × cut length × d²/162 kg/m; PM-approved revisions; steel by diameter.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.models import Project
from core.services import DomainError, audit, business_date, check_version, next_document_no

from .contract_admin import flow
from .models import ELEMENT_TYPES, Bbs, BbsLine, Drawing, DrawingRevision, StageRecord, StructureElement, WbsNode

DEFAULT_STAGES = {
    'pile': ['boring', 'reinforcement_cage', 'concreting', 'integrity_test'],
    'well': ['sinking', 'bottom_plug', 'sand_filling', 'top_plug', 'well_cap'],
    'girder': ['casting', 'stressing', 'grouting', 'launching'],
    'bearing': ['installation'], 'expansion_joint': ['installation'], 'crash_barrier': ['concreting'],
}
CAST_STAGES = ['reinforcement', 'shuttering', 'concreting', 'deshuttering_curing']
OPTIONAL = {'load_test'}
D = Decimal


def deny(msg='Not permitted'):
    from rest_framework.exceptions import PermissionDenied
    raise PermissionDenied(msg)


def need(authz, project, action, resource='bridge_register'):
    if not authz.check(resource, action, entity_id=project.entity_id, project_id=project.pk).allowed:
        deny()


# ---- structure -----------------------------------------------------------------------------------------------------
@transaction.atomic
def element_create(user, authz, project, data):
    project = Project.objects.select_for_update().get(pk=project.pk)
    need(authz, project, 'edit_draft')
    if project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    t, code = data['element_type'], (data['code'] or '').strip().upper()
    if t not in ELEMENT_TYPES or not code:
        raise DomainError('Choose an element type and code', field_errors={'code': ['Required']})
    if StructureElement.objects.filter(project=project, code=code).exists():
        raise DomainError(f'Element {code} already exists', code='DUPLICATE_ELEMENT', status=409)
    parent = data.get('parent')
    if parent and parent.project_id != project.pk:
        raise DomainError('Parent of another project', code='SCOPE')
    for k, m in (('wbs', WbsNode), ('drawing', Drawing)):
        if data.get(k) and data[k].project_id != project.pk:
            raise DomainError(f'{k} of another project', code='SCOPE')
    stages = data.get('stages') or DEFAULT_STAGES.get(t, CAST_STAGES)
    if len(set(stages)) != len(stages):
        raise DomainError('Stages must be unique', field_errors={'stages': ['Duplicate']})
    e = StructureElement.objects.create(project=project, parent=parent, element_type=t, code=code, name=(data.get('name') or '').strip(),
                                        chainage=(data.get('chainage') or '').strip(), span_length_m=data.get('span_length_m'), wbs=data.get('wbs'),
                                        drawing=data.get('drawing'), stages=stages, design=data.get('design') or {}, created_by=user)
    audit('bridge.element', None, actor=user, org_id=project.org_id, object_type='projects.structureelement', object_id=str(e.pk), data={'code': code, 'type': t})
    return e


def progress(e):
    done = {r.stage for r in e.stage_records.all()}
    req = [s for s in e.stages if s not in OPTIONAL]
    return {'done': [s for s in e.stages if s in done], 'next': next((s for s in e.stages if s not in done), None),
            'percent': round(100 * sum(1 for s in req if s in done) / len(req)) if req else 0}


def _num(data, k, label, positive=True):
    v = data.get(k)
    if v in (None, ''):
        raise DomainError(f'{label} is required', field_errors={k: ['Required']})
    try:
        v = D(str(v))
    except Exception:
        raise DomainError(f'{label} must be a number', field_errors={k: ['Invalid']})
    if positive and v <= 0:
        raise DomainError(f'{label} must be positive', field_errors={k: ['Invalid']})
    return v


def check_stage(e, stage, data, ie_ref, recorded):
    """Return flags; raise when an engineering limit is breached without IE approval."""
    flags = []
    design = e.design or {}

    def needs_ie(msg):
        flags.append(msg)
        if not ie_ref:
            raise DomainError(f'{msg} — record the IE / AE approval reference', code='IE_APPROVAL_REQUIRED', status=409)
    if e.element_type == 'pile' and stage == 'boring':
        actual = _num(data, 'actual_founding_level', 'Actual founding level', positive=False)
        layers = data.get('strata') or []
        if not layers:
            raise DomainError('Record the bore log strata', field_errors={'strata': ['Required']})
        last = D('0')
        for s in layers:
            f, t = _num(s, 'from_m', 'Layer from', False), _num(s, 'to_m', 'Layer to')
            if f != last or t <= f or not (s.get('soil') or '').strip():
                raise DomainError('Bore log layers must be continuous from 0 m with a soil description', code='BORE_LOG_INVALID')
            last = t
        if design.get('founding_level') is not None and actual > D(str(design['founding_level'])):
            needs_ie(f"Founded at {actual} m, shallower than design {design['founding_level']} m")
    if stage == 'concreting' and e.element_type in ('pile', 'well', 'pile_cap', 'pier', 'pier_cap', 'abutment', 'deck_slab', 'crash_barrier'):
        th, ac = _num(data, 'theoretical_m3', 'Theoretical volume'), _num(data, 'actual_m3', 'Actual volume')
        if not (data.get('grade') or '').strip():
            raise DomainError('Record the concrete grade', field_errors={'grade': ['Required']})
        over = ((ac - th) / th * 100).quantize(D('0.1'), rounding=ROUND_HALF_UP)
        data['overconsumption_pct'] = str(over)
        if ac < th:
            needs_ie(f'Actual {ac} m³ below theoretical {th} m³ (possible necking)')
        elif over > 10:
            flags.append(f'Over-consumption {over}% (> 10%)')
    if e.element_type == 'pile' and stage == 'integrity_test':
        if data.get('result') not in ('ok', 'defect') or not data.get('method'):
            raise DomainError('Record the test method and result', field_errors={'result': ['Required']})
        if data['result'] == 'defect':
            needs_ie('Integrity test reports a defect')
    if e.element_type == 'girder' and stage == 'casting':
        if not (data.get('grade') or '').strip() or not data.get('bed'):
            raise DomainError('Record the casting bed and concrete grade', field_errors={'grade': ['Required']})
    if e.element_type == 'girder' and stage == 'stressing':
        if not (data.get('jack_calibration_ref') or '').strip():
            raise DomainError('Record the jack calibration certificate', field_errors={'jack_calibration_ref': ['Required']})
        cables = data.get('cables') or []
        if not cables:
            raise DomainError('Record each cable', field_errors={'cables': ['Required']})
        for c in cables:
            th, me = _num(c, 'theoretical_mm', 'Theoretical elongation'), _num(c, 'measured_mm', 'Measured elongation')
            dv = ((me - th) / th * 100).quantize(D('0.1'), rounding=ROUND_HALF_UP)
            c['difference_pct'] = str(dv)
            if abs(dv) > 5:
                needs_ie(f"Cable {c.get('cable')}: elongation differs by {dv}% (limit ±5%)")
    if e.element_type == 'girder' and stage == 'grouting':
        _num(data, 'flow_cone_s', 'Flow-cone time')
        _num(data, 'cube_strength_mpa', 'Grout cube strength')
    if e.element_type == 'girder' and stage == 'launching':
        cast = recorded.get('casting')
        need_mpa = design.get('required_strength_mpa')
        got = (cast.data or {}).get('cube_28d_mpa') if cast else None
        if need_mpa is not None and (got is None or D(str(got)) < D(str(need_mpa))):
            raise DomainError(f'28-day cube strength {got or "not recorded"} MPa is below the required {need_mpa} MPa', code='STRENGTH_NOT_MET', status=409)
        if not (data.get('span') and data.get('method')):
            raise DomainError('Record the span position and launching method', field_errors={'span': ['Required']})
    return flags


@transaction.atomic
def record_stage(user, authz, element, stage, completed_on, data, reference='', ie_ref='', remarks=''):
    e = StructureElement.objects.select_for_update().select_related('project').get(pk=element.pk)
    need(authz, e.project, 'create_draft')
    if e.project.status == 'closed':
        raise DomainError('This project is closed', code='PROJECT_CLOSED', status=409)
    if stage not in e.stages:
        raise DomainError(f'{stage} is not a planned stage of {e.code}', code='UNKNOWN_STAGE')
    recorded = {r.stage: r for r in e.stage_records.all()}
    if stage in recorded:
        raise DomainError(f'{stage} is already recorded for {e.code}', code='STAGE_RECORDED', status=409)
    for s in e.stages[:e.stages.index(stage)]:
        if s not in recorded and s not in OPTIONAL:
            raise DomainError(f'Record {s.replace("_", " ")} before {stage.replace("_", " ")}', code='STAGE_ORDER', status=409)
    if completed_on > business_date():
        raise DomainError('Completion date cannot be in the future', code='INVALID_DATES')
    prev = [r.completed_on for r in recorded.values()]
    if prev and completed_on < max(prev):
        raise DomainError('A later stage cannot be completed before an earlier one', code='INVALID_DATES')
    if stage == e.stages[-1]:
        from core.quality_gates import require_completion
        require_completion(e.project,wbs=e.wbs)
    data = dict(data or {})
    flags = check_stage(e, stage, data, (ie_ref or '').strip(), recorded)
    r = StageRecord.objects.create(element=e, stage=stage, completed_on=completed_on, reference=(reference or '').strip()[:200], ie_approval_ref=(ie_ref or '').strip()[:200],
                                   data=data, remarks=(remarks or '')[:1000], flags=flags, actor=user)
    audit('bridge.stage', None, actor=user, org_id=e.project.org_id, object_type='projects.structureelement', object_id=str(e.pk), data={'stage': stage, 'flags': flags})
    return r


@transaction.atomic
def update_stage_data(user, authz, record, data):
    """Add later results (e.g. 28-day cubes) to an unverified stage record; earlier values are kept in the audit trail."""
    r = StageRecord.objects.select_for_update().select_related('element__project').get(pk=record.pk)
    need(authz, r.element.project, 'create_draft')
    if r.verified_at:
        raise DomainError('Verified stage records are frozen', code='NOT_EDITABLE', status=409)
    before = dict(r.data)
    r.data = {**r.data, **{k: v for k, v in data.items() if k not in r.data or r.data[k] in (None, '')}}
    r.save(update_fields=['data'])
    audit('bridge.stage_update', None, actor=user, org_id=r.element.project.org_id, object_type='projects.stagerecord', object_id=str(r.pk), data={'before': before, 'after': r.data})
    return r


@transaction.atomic
def verify_stage(user, authz, record):
    r = StageRecord.objects.select_for_update().select_related('element__project').get(pk=record.pk)
    need(authz, r.element.project, 'verify')
    if r.verified_at:
        raise DomainError('Already verified', code='NOT_EDITABLE', status=409)
    if r.actor_id == user.pk:
        raise DomainError('Another person must verify this record', code='SELF_APPROVAL', status=403)
    r.verified_by, r.verified_at = user, timezone.now()
    r.save(update_fields=['verified_by', 'verified_at'])
    audit('bridge.verify', None, actor=user, org_id=r.element.project.org_id, object_type='projects.stagerecord', object_id=str(r.pk))
    return r


# ---- BBS ---------------------------------------------------------------------------------------------------------------
def unit_weight(dia):
    return (D(dia) * D(dia) / D('162')).quantize(D('0.0001'), rounding=ROUND_HALF_UP)


def _lines(b, lines):
    b.lines.all().delete()
    total, marks = D('0'), set()
    for ln in lines:
        mark = (ln.get('bar_mark') or '').strip().upper()
        dia = int(ln.get('dia_mm') or 0)
        if not mark or mark in marks:
            raise DomainError('Each bar mark must be present and unique', field_errors={'lines': [mark or 'blank']})
        if dia not in (8, 10, 12, 16, 20, 25, 28, 32, 36, 40):
            raise DomainError(f'{mark}: use a standard bar diameter', field_errors={'lines': [mark]})
        n, per, cut = int(ln.get('members') or 0), int(ln.get('bars_per_member') or 0), int(ln.get('cut_length_mm') or 0)
        if n < 1 or per < 1 or cut < 100:
            raise DomainError(f'{mark}: members, bars per member and cut length are required', field_errors={'lines': [mark]})
        marks.add(mark)
        tl = (D(n * per * cut) / 1000).quantize(D('0.001'))
        uw = unit_weight(dia)
        w = (tl * uw).quantize(D('0.001'), rounding=ROUND_HALF_UP)
        BbsLine.objects.create(bbs=b, bar_mark=mark, dia_mm=dia, shape_code=(ln.get('shape_code') or '00').strip()[:10], members=n, bars_per_member=per,
                               cut_length_mm=cut, total_length_m=tl, unit_weight=uw, weight_kg=w, remarks=(ln.get('remarks') or '')[:300])
        total += w
    b.total_kg = total
    b.save(update_fields=['total_kg'])


@transaction.atomic
def bbs_create(user, authz, element, lines, drawing_revision=None):
    e = StructureElement.objects.select_for_update().select_related('project').get(pk=element.pk)
    p = e.project
    b = Bbs(org_id=p.org_id, entity_id=p.entity_id, project=p, element=e, created_by=user, updated_by=user)
    if not authz.can(b.RESOURCE, 'create_draft', b).allowed:
        deny()
    if Bbs.objects.filter(element=e, status__in=['draft', 'returned', 'in_review']).exists():
        raise DomainError('Continue the open BBS revision of this element', code='BBS_OPEN', status=409)
    last = Bbs.objects.filter(element=e).order_by('-revision').first()
    b.revision = (last.revision + 1) if last else 0
    if drawing_revision and (drawing_revision.project_id != p.pk or drawing_revision.status != 'issued'):
        raise DomainError('Link the current issued drawing revision', code='DRAWING_NOT_CURRENT', status=409)
    b.drawing_revision = drawing_revision
    b.document_no = next_document_no(p.entity, b.DOC_TYPE)
    b.save()
    _lines(b, lines)
    audit('bbs.create', b, actor=user, data={'element': e.code, 'kg': str(b.total_kg)})
    return b


@transaction.atomic
def bbs_update(user, authz, b, version, lines):
    b = Bbs.objects.select_for_update().get(pk=b.pk)
    check_version(b, version)
    if b.status not in ('draft', 'returned', 'rejected') or not authz.can(b.RESOURCE, 'edit_draft', b).allowed:
        raise DomainError('Only a draft BBS can be edited', code='NOT_EDITABLE', status=409)
    _lines(b, lines)
    b.version += 1
    b.save()
    return b


@transaction.atomic
def bbs_transition(user, authz, b, action, version, note=''):
    b = Bbs.objects.select_for_update().get(pk=b.pk)
    check_version(b, version)

    def submit(o):
        if not o.lines.exists():
            raise DomainError('Add bar marks first', code='EMPTY_BBS', status=409)

    def approve(o):
        Bbs.objects.filter(element=o.element, status='approved').exclude(pk=o.pk).update(status='superseded')
        o.approved_at = timezone.now()
    if not flow(user, authz, b, action, note, on_submit=submit, on_approve=approve):
        raise DomainError('Invalid BBS transition', code='INVALID_TRANSITION', status=409)
    return b


def steel_summary(project):
    rows = BbsLine.objects.filter(bbs__project=project, bbs__status='approved').values('dia_mm').annotate(kg=Sum('weight_kg'), m=Sum('total_length_m')).order_by('dia_mm')
    return [{'diaMm': r['dia_mm'], 'lengthM': str(r['m']), 'kg': str(r['kg']), 'mt': str((r['kg'] / 1000).quantize(D('0.001')))} for r in rows]
