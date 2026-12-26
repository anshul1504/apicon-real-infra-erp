"""⭐ POL-01 Insurance & policies register (Assets → Insurance & policies, `/assets/policies`).

Every company policy in one place — employees' compensation, group mediclaim / accident, gratuity, fire & burglary,
marine cargo, CAR, public liability and vehicle / machine motor insurance — with the policy copy attached, days left
to expiry and the renewal chain. A renewal creates the next policy and marks the old one "renewed".

Access (resource `company_policy`, entity scope):
  list / view / export — admin, asset custodian, accounts, finance, HR, project managers, management, auditor
  create / edit / renew — admin, asset custodian, accountant, finance checker (they pay premiums)
  cancel — admin, finance checker;  delete (wrong entry) — admin only
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404
from django.utils import timezone
from django.utils.functional import cached_property
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import AuditEvent, LegalEntity, Project
from core.services import DomainError, Forbidden, audit, check_version
from iam.authz import Authz
from sales.api import csv_response

from .models import CompanyPolicy

RES = 'company_policy'
ACTS = ('create', 'edit', 'renew', 'cancel', 'delete')
DUE_DAYS = 30
from .policy_alerts import EMPLOYEE_KINDS  # noqa: E402
KIND_LABEL = dict(CompanyPolicy.KINDS)
FIELDS = {'kind': 'kind', 'title': 'title', 'policyNo': 'policy_no', 'insurer': 'insurer', 'agentName': 'agent_name', 'agentPhone': 'agent_phone',
          'covered': 'covered', 'startDate': 'start_date', 'endDate': 'end_date', 'premium': 'premium', 'sumInsured': 'sum_insured', 'remarks': 'remarks'}


def _who(u): return (u.get_full_name() or u.username) if u else None


def state(o, today=None):
    """valid | due (≤ 30 days) | expired | renewed | cancelled"""
    if o.status in ('renewed', 'cancelled'): return o.status
    today = today or timezone.localdate()
    if o.end_date and o.end_date < today: return 'expired'
    if o.end_date and o.end_date <= today + timedelta(days=DUE_DAYS): return 'due'
    return 'valid'


class PolicyIn(serializers.Serializer):
    kind = serializers.ChoiceField(choices=[k for k, _ in CompanyPolicy.KINDS], required=False)
    title = serializers.CharField(max_length=200, required=False)
    policyNo = serializers.CharField(max_length=80, required=False, allow_blank=True)
    insurer = serializers.CharField(max_length=160, required=False, allow_blank=True)
    agentName = serializers.CharField(max_length=120, required=False, allow_blank=True)
    agentPhone = serializers.CharField(max_length=60, required=False, allow_blank=True)
    covered = serializers.CharField(max_length=160, required=False, allow_blank=True)
    startDate = serializers.DateField(required=False, allow_null=True)
    endDate = serializers.DateField(required=False, allow_null=True)
    premium = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True, min_value=0)
    sumInsured = serializers.DecimalField(max_digits=16, decimal_places=2, required=False, allow_null=True, min_value=0)
    remarks = serializers.CharField(max_length=500, required=False, allow_blank=True)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(required=False)


class CompanyPolicyViewSet(viewsets.ViewSet):
    @cached_property
    def authz(self): return Authz(self.request.user)

    def may(self, act):
        g = self.authz.grants
        if act in ('list', 'view'): return any(r == RES and a in ('list', 'view') for (_ro, r, a) in g)
        return any(r == RES and a == act for (_ro, r, a) in g)

    def hr_only(self):
        """Rights to change policies come only from HR roles → limited to employee covers (HR renews EC / mediclaim / accident / gratuity)."""
        if self.request.user.is_superuser: return False
        writers = {ro for (ro, r, a) in self.authz.grants if r == RES and a in ('create', 'edit', 'renew')}
        return bool(writers) and writers <= {'HR_ADMIN', 'BENEFITS_ADMIN'}

    def need_kind(self, kind):
        if self.hr_only() and kind not in EMPLOYEE_KINDS:
            raise Forbidden('HR can add or renew employee covers only (EC, mediclaim, accident, gratuity) — accounts / admin handle the rest', code='FORBIDDEN')

    def need(self, act):
        if not self.may(act):
            raise Forbidden({'create': 'Your role cannot add policies', 'edit': 'Your role cannot change policies', 'renew': 'Your role cannot renew policies',
                             'cancel': 'Only finance or the admin can cancel a policy', 'delete': 'Only the admin can delete a policy'}.get(act, 'Not permitted'),
                            code='FORBIDDEN')

    def entities(self):
        ids = {g.entity_id for g in self.authz.grantables if any(r == RES and ro == g.role for (ro, r, _a) in self.authz.grants)}
        return LegalEntity.objects.filter(org=self.request.user.org, pk__in=ids, is_active=True).order_by('code')

    def base(self):
        return CompanyPolicy.objects.filter(org=self.request.user.org, entity__in=self.entities()).select_related('entity', 'project', 'created_by', 'updated_by')

    def _get(self, pk, lock=False):
        qs = self.base()
        if lock: qs = qs.select_for_update(of=('self',))
        o = qs.filter(pk=pk).first()
        if not o: raise Http404
        return o

    def out(self, o, full=False, today=None):
        today = today or timezone.localdate()
        d = {'id': str(o.pk), 'version': o.version, 'kind': o.kind, 'kindLabel': KIND_LABEL.get(o.kind, o.kind), 'title': o.title, 'policyNo': o.policy_no,
             'insurer': o.insurer, 'agentName': o.agent_name, 'agentPhone': o.agent_phone, 'covered': o.covered, 'startDate': o.start_date, 'endDate': o.end_date,
             'daysLeft': (o.end_date - today).days if o.end_date else None, 'premium': str(o.premium) if o.premium is not None else None,
             'sumInsured': str(o.sum_insured) if o.sum_insured is not None else None, 'remarks': o.remarks, 'status': o.status, 'state': state(o, today),
             'entityId': str(o.entity_id), 'entity': o.entity.code, 'projectId': str(o.project_id) if o.project_id else None,
             'project': o.project.code if o.project_id else None, 'renewalOf': str(o.renewal_of_id) if o.renewal_of_id else None,
             'updatedAt': o.updated_at, 'updatedBy': _who(o.updated_by)}
        if full:
            d['history'] = [{'action': e.action.replace('company_policy.', '').replace('_', ' '), 'at': e.at, 'by': _who(e.actor), 'reason': e.reason, 'data': e.data}
                            for e in AuditEvent.objects.filter(object_type='assets.companypolicy', object_id=str(o.pk)).select_related('actor').order_by('-at')[:50]]
            chain, p = [], o.renewal_of
            while p and len(chain) < 20:
                chain.append({'id': str(p.pk), 'policyNo': p.policy_no, 'startDate': p.start_date, 'endDate': p.end_date, 'premium': str(p.premium) if p.premium is not None else None})
                p = p.renewal_of
            d['previous'] = chain
            nxt = o.renewals.exclude(status='cancelled').first()
            d['renewedBy'] = {'id': str(nxt.pk), 'policyNo': nxt.policy_no} if nxt else None
        return d

    # ---- list / detail ---------------------------------------------------------------------------------------------
    def list(self, request):
        self.need('list')
        p, today = request.query_params, timezone.localdate()
        qs = self.base()
        if p.get('kind'): qs = qs.filter(kind=p['kind'])
        if p.get('entity'): qs = qs.filter(entity_id=p['entity'])
        if p.get('project'): qs = qs.filter(project_id=p['project'])
        t = (p.get('search') or '').strip()
        if t: qs = qs.filter(Q(title__icontains=t) | Q(policy_no__icontains=t) | Q(insurer__icontains=t) | Q(covered__icontains=t) | Q(agent_name__icontains=t))
        live = qs.filter(status='active')
        st = p.get('state', 'live')
        if st == 'live': qs = live
        elif st == 'valid': qs = live.filter(Q(end_date__isnull=True) | Q(end_date__gt=today + timedelta(days=DUE_DAYS)))
        elif st == 'due': qs = live.filter(end_date__gte=today, end_date__lte=today + timedelta(days=DUE_DAYS))
        elif st == 'expired': qs = live.filter(end_date__lt=today)
        elif st in ('renewed', 'cancelled'): qs = qs.filter(status=st)
        rows = [self.out(o, today=today) for o in qs.order_by('end_date', 'title')]
        if p.get('export') == 'csv':
            return csv_response('insurance-policies.csv', ['Policy', 'Type', 'Policy no.', 'Insurer', 'Agent', 'Agent phone', 'Covers', 'From', 'To', 'Days left', 'Premium', 'Sum insured', 'State', 'Remarks'],
                                [[r['title'], r['kindLabel'], r['policyNo'], r['insurer'], r['agentName'], r['agentPhone'], r['covered'], r['startDate'] or '', r['endDate'] or '',
                                  '' if r['daysLeft'] is None else r['daysLeft'], r['premium'] or '', r['sumInsured'] or '', r['state'], r['remarks']] for r in rows])
        fy0 = today.replace(month=4, day=1) if today.month >= 4 else today.replace(year=today.year - 1, month=4, day=1)
        counts = {'live': live.count(), 'due': live.filter(end_date__gte=today, end_date__lte=today + timedelta(days=DUE_DAYS)).count(),
                  'expired': live.filter(end_date__lt=today).count(),
                  'premiumFy': str(self.base().exclude(status='cancelled').filter(start_date__gte=fy0).aggregate(s=Sum('premium'))['s'] or 0)}
        kinds = [{'value': k, 'label': l, 'count': live.filter(kind=k).count()} for k, l in CompanyPolicy.KINDS]
        ents = self.entities()
        return Response({'items': rows, 'counts': counts, 'kinds': kinds, 'permissions': {a: self.may(a) for a in ACTS}, 'onlyKinds': sorted(EMPLOYEE_KINDS) if self.hr_only() else None,
                         'entities': [{'value': str(e.pk), 'label': f'{e.code} · {e.name}'} for e in ents],
                         'projects': [{'value': str(x.pk), 'label': f'{x.code} · {x.name}'} for x in Project.objects.filter(org=request.user.org, entity__in=ents).order_by('code')]})

    def retrieve(self, request, pk=None):
        self.need('view')
        return Response({**self.out(self._get(pk), full=True), 'permissions': {a: self.may(a) for a in ACTS}})

    # ---- write -----------------------------------------------------------------------------------------------------
    def _clean(self, v, o=None):
        d = {m: v[f] for f, m in FIELDS.items() if f in v}
        for k in ('policy_no', 'insurer', 'agent_name', 'agent_phone', 'covered', 'remarks', 'title'):
            if k in d and d[k] is not None: d[k] = d[k].strip()
        if 'projectId' in v:
            d['project'] = Project.objects.filter(org=self.request.user.org, pk=v['projectId']).first() if v['projectId'] else None
            if v['projectId'] and not d['project']: raise DomainError('Choose a valid project', field_errors={'projectId': ['Unknown project']})
        start = d.get('start_date', o.start_date if o else None); end = d.get('end_date', o.end_date if o else None)
        if start and end and end < start: raise DomainError('The policy cannot end before it starts', field_errors={'endDate': ['Before the start date']})
        return d

    def _entity(self, v):
        ents = self.entities()
        e = ents.filter(pk=v.get('entityId')).first() if v.get('entityId') else ents.first()
        if not e: raise DomainError('Choose the company', field_errors={'entityId': ['Required']})
        return e

    @idempotent
    @transaction.atomic
    def create(self, request):
        self.need('create')
        s = PolicyIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        if not (v.get('title') or '').strip(): raise DomainError('Name the policy', field_errors={'title': ['Required']})
        d = self._clean(v)
        self.need_kind(d.get('kind') or v.get('kind'))
        e = self._entity(v)
        if d.get('policy_no') and CompanyPolicy.objects.filter(org=request.user.org, policy_no__iexact=d['policy_no'], status='active').exists():
            raise DomainError('A running policy with this number is already in the register', code='DUPLICATE', status=409, field_errors={'policyNo': ['Already in the register']})
        o = CompanyPolicy.objects.create(org=request.user.org, entity=e, status='active', created_by=request.user, updated_by=request.user, **d)
        audit('company_policy.create', o, actor=request.user, org_id=o.org_id, object_type='assets.companypolicy', object_id=str(o.pk),
              data={'title': o.title, 'policyNo': o.policy_no, 'endDate': str(o.end_date) if o.end_date else None})
        return Response(self.out(self._get(o.pk), full=True), status=201)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        self.need('edit')
        o = self._get(pk, lock=True)
        if o.status == 'cancelled': raise DomainError('A cancelled policy cannot be edited', code='INVALID_TRANSITION', status=409)
        self.need_kind(o.kind)
        s = PolicyIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        if v.get('kind'): self.need_kind(v['kind'])
        check_version(o, v.get('expectedVersion'))
        d = self._clean(v, o)
        if 'title' in d and not d['title']: raise DomainError('Name the policy', field_errors={'title': ['Required']})
        changes = {}
        for f, val in d.items():
            old = getattr(o, f)
            if old != val:
                changes[f] = [str(old) if old is not None else None, str(val) if val is not None else None]
                setattr(o, f, val)
        if not changes: return Response(self.out(o, full=True))
        o.version += 1; o.updated_by = request.user; o.save()
        audit('company_policy.edit', o, actor=request.user, org_id=o.org_id, object_type='assets.companypolicy', object_id=str(o.pk), data=changes)
        return Response(self.out(self._get(o.pk), full=True))

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def renew(self, request, pk=None):
        """Next policy period: new number / dates / premium; the old one becomes 'renewed' and stays for history."""
        self.need('renew')
        o = self._get(pk, lock=True)
        if o.status != 'active': raise DomainError('Only a running policy can be renewed', code='INVALID_TRANSITION', status=409)
        self.need_kind(o.kind)
        s = PolicyIn(data=request.data); s.is_valid(raise_exception=True); v = s.validated_data
        check_version(o, v.get('expectedVersion'))
        if not v.get('endDate'): raise DomainError('Give the new expiry date', field_errors={'endDate': ['Required']})
        d = self._clean(v)
        keep = {f: getattr(o, f) for f in ('kind', 'title', 'policy_no', 'insurer', 'agent_name', 'agent_phone', 'covered', 'sum_insured', 'project')}
        keep['start_date'] = (o.end_date + timedelta(days=1)) if o.end_date else timezone.localdate()
        n = CompanyPolicy.objects.create(org=o.org, entity=o.entity, status='active', renewal_of=o, created_by=request.user, updated_by=request.user,
                                         **{**keep, 'premium': None, 'remarks': '', **d})
        o.status = 'renewed'; o.version += 1; o.updated_by = request.user; o.save(update_fields=['status', 'version', 'updated_by', 'updated_at'])
        audit('company_policy.renewed', o, actor=request.user, org_id=o.org_id, object_type='assets.companypolicy', object_id=str(o.pk),
              data={'next': str(n.pk), 'policyNo': n.policy_no, 'endDate': str(n.end_date)})
        audit('company_policy.create', n, actor=request.user, org_id=n.org_id, object_type='assets.companypolicy', object_id=str(n.pk),
              data={'renewalOf': str(o.pk), 'policyNo': n.policy_no, 'endDate': str(n.end_date)})
        return Response(self.out(self._get(n.pk), full=True), status=201)

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def cancel(self, request, pk=None):
        self.need('cancel')
        o = self._get(pk, lock=True)
        check_version(o, request.data.get('expectedVersion'))
        reason = (request.data.get('reason') or '').strip()
        if not reason: raise DomainError('Write why the policy is cancelled', field_errors={'reason': ['Required']})
        if o.status == 'cancelled': return Response(self.out(o, full=True))
        o.status = 'cancelled'; o.version += 1; o.updated_by = request.user; o.save(update_fields=['status', 'version', 'updated_by', 'updated_at'])
        audit('company_policy.cancel', o, actor=request.user, org_id=o.org_id, object_type='assets.companypolicy', object_id=str(o.pk), reason=reason[:300])
        return Response(self.out(self._get(o.pk), full=True))

    @transaction.atomic
    def destroy(self, request, pk=None):
        self.need('delete')
        o = self._get(pk, lock=True)
        if o.renewals.exists(): raise DomainError('This policy has a renewal — cancel it instead', code='IN_USE', status=409)
        from files.models import FileObject
        FileObject.objects.filter(owner_type='assets.companypolicy', owner_id=o.pk).update(is_removed=True)
        audit('company_policy.delete', o, actor=request.user, org_id=o.org_id, object_type='assets.companypolicy', object_id=str(o.pk),
              data={'title': o.title, 'policyNo': o.policy_no})
        o.delete()
        return Response(status=204)
