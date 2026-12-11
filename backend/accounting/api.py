"""Accounts API — chart & groups (AC-01/02), posting policy (E2E-07), journals (AC-13), periods, trial balance & ledger (AC-08)."""
from datetime import date

from django.db.models import Q, Sum
from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.api.scoped import ScopedViewSetMixin
from core.models import LegalEntity, Project
from core.services import DomainError, Forbidden, business_date
from workflow import engine
from . import services as svc
from .models import AccountGroup, GlAccount, FiscalPeriod, PostingPolicy, Voucher, VoucherLine, SourceEvent, ACCOUNT_KINDS, NATURES, STATEMENT_LINES, Z

M = dict(max_digits=18, decimal_places=2)


def history(o):
    out = []
    from core.models import AuditEvent
    for a in AuditEvent.objects.filter(object_type=o._meta.label_lower, object_id=str(o.pk)).select_related('actor').order_by('at'):
        out.append({'action': a.action.split('.')[-1], 'by': svc.who(a.actor), 'at': a.at, 'note': a.reason})
    return out


class Base(ScopedViewSetMixin, viewsets.ViewSet):
    model = None

    def qs(self): return self.model.objects.filter(org=self.request.user.org).select_related('entity', 'created_by')
    def _get(self, pk): return self.get_object_or_404(self.qs(), pk)

    def entity(self, pk, act='view', resource=None):
        e = LegalEntity.objects.filter(pk=pk, org=self.request.user.org).select_related('org').first() if pk else None
        if not e or not self.authz.check(resource or self.resource, act, entity_id=e.pk).allowed: raise Http404
        return e

    def entities(self, act='view', resource=None):
        return [{'id': str(e.pk), 'code': e.code, 'name': e.name, 'booksReady': svc.books_ready(e)}
                for e in LegalEntity.objects.filter(org=self.request.user.org, is_active=True).order_by('code')
                if self.authz.check(resource or self.resource, act, entity_id=e.pk).allowed]

    def default_entity(self, resource=None):
        q = self.request.query_params.get('entity')
        if q: return self.entity(q, resource=resource)
        ents = self.entities(resource=resource)
        if not ents: raise Http404
        return LegalEntity.objects.select_related('org').get(pk=ents[0]['id'])

    def common(self, o):
        return {'id': str(o.pk), 'documentNo': o.document_no, 'status': o.status, 'version': o.version, 'entityId': str(o.entity_id),
                'entity': o.entity.name, 'createdBy': svc.who(o.created_by), 'createdAt': o.created_at}

    def stage(self, o):
        inst = engine.active_instance(o)
        if not inst: return None
        t = inst.tasks.filter(status='pending').order_by('sequence').first()
        return {'name': t.stage_name, 'roles': t.roles} if t else None


class Act(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=['submit', 'approve', 'return', 'reject', 'cancel'])
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default='')


def dparam(request, key, default):
    v = request.query_params.get(key)
    if not v: return default
    try: return date.fromisoformat(v)
    except ValueError: raise DomainError('Use dates as YYYY-MM-DD', field_errors={key: ['Invalid date']})


def acct_ref(a): return {'id': str(a.pk), 'code': a.code, 'name': a.name} if a else None


# ---- AC-01 chart of accounts ----------------------------------------------------------------------------------------------
class AccountIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    groupId = serializers.UUIDField(required=False)
    code = serializers.CharField(max_length=30, required=False)
    name = serializers.CharField(max_length=160, required=False)
    kind = serializers.ChoiceField(choices=ACCOUNT_KINDS, required=False)
    postingAllowed = serializers.BooleanField(source='posting_allowed', required=False)
    requiresProject = serializers.BooleanField(source='requires_project', required=False)
    bankName = serializers.CharField(source='bank_name', max_length=120, required=False, allow_blank=True)
    bankAccountLast4 = serializers.CharField(source='bank_account_last4', max_length=4, required=False, allow_blank=True)
    ifsc = serializers.CharField(max_length=11, required=False, allow_blank=True)
    description = serializers.CharField(max_length=300, required=False, allow_blank=True)


class CloseIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    closedFrom = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default='')


class AccountViewSet(Base):
    model = GlAccount
    resource = 'gl_account'

    def qs(self): return super().qs().select_related('group')

    def resolve(self, d, entity_id):
        if 'groupId' in d:
            g = AccountGroup.objects.filter(pk=d.pop('groupId'), entity_id=entity_id).first()
            if not g: raise DomainError('Choose a group of this company', field_errors={'groupId': ['Invalid']})
            d['group'] = g
        return d

    def out(self, a, full=False, bal=None):
        u, z = self.request.user, self.authz
        d = {**self.common(a), 'code': a.code, 'name': a.name, 'groupId': str(a.group_id), 'group': a.group.name, 'groupPath': svc.group_path(a.group),
             'nature': a.group.nature, 'kind': a.kind, 'postingAllowed': a.posting_allowed, 'requiresProject': a.requires_project,
             'bankName': a.bank_name, 'bankAccountLast4': a.bank_account_last4, 'ifsc': a.ifsc, 'description': a.description, 'isSystem': a.is_system,
             'closedFrom': a.closed_from, 'closeReason': a.close_reason, 'state': 'closed' if a.closed_from and a.closed_from <= business_date() else
             ('closing' if a.closed_from else ('open' if a.status == 'approved' else a.status))}
        if bal is not None: d['balance'] = bal
        if full:
            agg = VoucherLine.objects.filter(account=a, posted=True).aggregate(dr=Sum('debit'), cr=Sum('credit'))
            net = (agg['dr'] or Z) - (agg['cr'] or Z)
            last = VoucherLine.objects.filter(account=a, posted=True).order_by('-on').values_list('on', flat=True).first()
            d.update({'balance': {'amount': svc.s2(abs(net)), 'side': 'Dr' if net >= 0 else 'Cr'}, 'lastPostingOn': last, 'hasPostings': svc.has_postings(a),
                      'permittedTransitions': svc.base_transitions(a, z, u, False), 'stage': self.stage(a), 'history': history(a),
                      'canEdit': a.status in svc.EDITABLE and z.can('gl_account', 'edit_draft', a).allowed,
                      'canClose': a.status == 'approved' and z.can('gl_account', 'close', a).allowed,
                      'canDelete': not a.is_system and a.status in svc.EDITABLE + ('cancelled',) and not svc.has_postings(a) and z.can('gl_account', 'edit_draft', a).allowed,
                      'mappedKeys': [r['key'] for p in PostingPolicy.objects.filter(entity_id=a.entity_id, status='approved') for r in p.rules if r['accountId'] == str(a.pk)]})
        return d

    def list(self, request):
        qs = self.scope_filter(self.qs())
        q = request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('group'): qs = qs.filter(Q(group_id=q['group']) | Q(group__parent_id=q['group']))
        if q.get('kind'): qs = qs.filter(kind=q['kind'])
        if q.get('nature'): qs = qs.filter(group__nature=q['nature'])
        if q.get('postable'): qs = qs.filter(status='approved', posting_allowed=True).filter(Q(closed_from__isnull=True) | Q(closed_from__gt=business_date()))
        t = q.get('search', '').strip()
        if t: qs = qs.filter(Q(code__icontains=t) | Q(name__icontains=t))
        qs = qs.exclude(status='cancelled').order_by('code')[:2000]
        sums = {r['account_id']: (r['dr'] or Z) - (r['cr'] or Z) for r in VoucherLine.objects.filter(account__in=qs, posted=True)
                .values('account_id').annotate(dr=Sum('debit'), cr=Sum('credit'))}
        return Response({'items': [self.out(a, bal={'amount': svc.s2(abs(sums.get(a.pk, Z))), 'side': 'Dr' if sums.get(a.pk, Z) >= 0 else 'Cr'}) for a in qs],
                         'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        ser = AccountIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        d.pop('expectedVersion', None)
        a = svc.account_create(request.user, self.authz, e, self.resolve(d, e.pk))
        return Response(self.out(self._get(a.pk), True), status=201)

    def partial_update(self, request, pk=None):
        ser = AccountIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        a = self._get(pk); d.pop('entityId', None)
        a = svc.account_update(request.user, self.authz, a, d.pop('expectedVersion', None), self.resolve(d, a.entity_id))
        return Response(self.out(self._get(a.pk), True))

    def destroy(self, request, pk=None):
        svc.account_delete(request.user, self.authz, self._get(pk))
        return Response(status=204)

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        a = svc.account_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(a.pk), True))

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        ser = CloseIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        if not d.get('closedFrom'): raise DomainError('Enter the date from which the account is closed', field_errors={'closedFrom': ['Required']})
        a = svc.account_close(request.user, self.authz, self._get(pk), d['expectedVersion'], d['closedFrom'], d['reason'])
        return Response(self.out(self._get(a.pk), True))

    @action(detail=True, methods=['post'])
    def reopen(self, request, pk=None):
        ser = CloseIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        a = svc.account_reopen(request.user, self.authz, self._get(pk), d['expectedVersion'], d['reason'])
        return Response(self.out(self._get(a.pk), True))

    @action(detail=False, methods=['get'])
    def choices(self, request):
        ents = self.entities()
        e = self.default_entity() if ents else None
        groups = []
        if e:
            for g in AccountGroup.objects.filter(entity=e, is_active=True).select_related('parent').order_by('sort', 'code'):
                groups.append({'id': str(g.pk), 'code': g.code, 'name': g.name, 'nature': g.nature, 'path': ' › '.join(svc.group_path(g)),
                               'leaf': svc.leaf(g), 'parentId': str(g.parent_id) if g.parent_id else None})
        return Response({'entities': ents, 'entityId': str(e.pk) if e else None, 'booksReady': bool(e and svc.books_ready(e)), 'groups': groups,
                         'kinds': ACCOUNT_KINDS, 'natures': NATURES, 'statementLines': STATEMENT_LINES,
                         'canCreate': bool(e) and self.authz.check('gl_account', 'create_draft', entity_id=e.pk).allowed,
                         'canConfigure': bool(e) and self.authz.check('gl_account', 'configure', entity_id=e.pk).allowed,
                         'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name} for p in Project.objects.filter(entity=e).order_by('code')] if e else []})

    @action(detail=False, methods=['post'])
    def install(self, request):
        e = self.entity(request.data.get('entityId'), 'configure')
        pol = svc.install_chart(request.user, self.authz, e)
        return Response({'policyId': str(pol.pk), 'policyNo': pol.document_no}, status=201)


# ---- AC-02 groups -------------------------------------------------------------------------------------------------------
class GroupIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    parentId = serializers.UUIDField(required=False, allow_null=True)
    code = serializers.CharField(max_length=30, required=False)
    name = serializers.CharField(max_length=160, required=False)
    nature = serializers.ChoiceField(choices=NATURES, required=False)
    line = serializers.CharField(max_length=40, required=False, allow_blank=True)
    sort = serializers.IntegerField(min_value=0, required=False)
    isActive = serializers.BooleanField(source='is_active', required=False)


class GroupViewSet(Base):
    model = AccountGroup
    resource = 'gl_account'

    def qs(self): return AccountGroup.objects.filter(org=self.request.user.org)

    def list(self, request):
        e = self.default_entity()
        today = business_date()
        tb = svc.trial_balance(e, svc.fy_start(e, today), today, include_zero=True)
        groups = AccountGroup.objects.filter(entity=e).select_related('parent').order_by('sort', 'code')
        from django.db.models import Count
        counts = {r['group_id']: r['n'] for r in GlAccount.objects.filter(entity=e).exclude(status='cancelled').values('group_id').annotate(n=Count('id'))}
        return Response({'entityId': str(e.pk), 'items': [{'id': str(g.pk), 'code': g.code, 'name': g.name, 'nature': g.nature, 'statement': g.statement,
                                                           'line': g.line, 'parentId': str(g.parent_id) if g.parent_id else None, 'sort': g.sort,
                                                           'isActive': g.is_active, 'version': g.version, 'accounts': counts.get(g.pk, 0), 'leaf': svc.leaf(g)}
                                                          for g in groups],
                         'tree': tb['groups'], 'totals': tb['totals'], 'accountTotals': tb['totals'], 'asOf': today,
                         'canConfigure': self.authz.check('gl_account', 'configure', entity_id=e.pk).allowed})

    def _parent(self, d, e):
        if 'parentId' in d:
            pk = d.pop('parentId')
            d['parent'] = AccountGroup.objects.filter(pk=pk, entity=e).first() if pk else None
            if pk and not d['parent']: raise DomainError('Unknown parent group', field_errors={'parentId': ['Invalid']})
        return d

    def create(self, request):
        ser = GroupIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'configure')
        d.pop('expectedVersion', None)
        g = svc.group_save(request.user, self.authz, e, self._parent(d, e))
        return Response({'id': str(g.pk)}, status=201)

    def partial_update(self, request, pk=None):
        g = AccountGroup.objects.filter(pk=pk, org=request.user.org).select_related('entity').first()
        if not g or not self.authz.check('gl_account', 'view', entity_id=g.entity_id).allowed: raise Http404
        ser = GroupIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        d.pop('entityId', None)
        d['expected_version'] = d.pop('expectedVersion', None)
        g = svc.group_save(request.user, self.authz, g.entity, self._parent(d, g.entity), g)
        return Response({'id': str(g.pk), 'version': g.version})


# ---- E2E-07 posting policy ----------------------------------------------------------------------------------------------
class RuleIn(serializers.Serializer):
    key = serializers.CharField(max_length=120)
    accountId = serializers.UUIDField()
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class PolicyIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    effectiveFrom = serializers.DateField(source='effective_from', required=False)
    rules = RuleIn(many=True, required=False)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class PolicyViewSet(Base):
    model = PostingPolicy
    resource = 'posting_policy'

    def out(self, p, full=False):
        d = {**self.common(p), 'effectiveFrom': p.effective_from, 'rules': len(p.rules), 'approvedAt': p.approved_at, 'notes': p.notes}
        if full:
            accts = {str(a.pk): a for a in GlAccount.objects.filter(entity_id=p.entity_id)}
            d.update({'rules': [{**r, 'accountName': accts[r['accountId']].name if r['accountId'] in accts else '?'} for r in p.rules],
                      'permittedTransitions': svc.base_transitions(p, self.authz, self.request.user, False), 'stage': self.stage(p), 'history': history(p),
                      'canEdit': p.status in svc.EDITABLE and self.authz.can('posting_policy', 'edit_draft', p).allowed,
                      'unmapped': svc.unmapped_keys(p.entity_id), 'sources': svc.SOURCE_LABELS})
        return d

    def list(self, request):
        qs = self.scope_filter(self.qs()).exclude(status='cancelled').order_by('-effective_from', '-created_at')
        return Response({'items': [self.out(p) for p in qs[:200]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    @idempotent
    def create(self, request):
        ser = PolicyIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        d['rules'] = [dict(r, accountId=str(r['accountId'])) for r in d.get('rules', [])]
        p = svc.policy_create(request.user, self.authz, e, d)
        return Response(self.out(self._get(p.pk), True), status=201)

    def partial_update(self, request, pk=None):
        ser = PolicyIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        d.pop('entityId', None)
        if 'rules' in d: d['rules'] = [dict(r, accountId=str(r['accountId'])) for r in d['rules']]
        p = svc.policy_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d)
        return Response(self.out(self._get(p.pk), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        p = svc.policy_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(p.pk), True))

    @action(detail=False, methods=['post'])
    def revise(self, request):
        """Start a new draft version from the current signed policy (or the given one)."""
        src = self._get(request.data.get('fromId')) if request.data.get('fromId') else None
        e = src.entity if src else self.entity(request.data.get('entityId'), 'create_draft')
        src = src or svc.active_policy(e.pk, business_date())
        if not src: raise DomainError('No policy to revise', code='NOT_FOUND', status=404)
        p = svc.policy_create(request.user, self.authz, e, {'effective_from': business_date().replace(day=1), 'rules': svc.with_default_rules(e, src.rules),
                                                             'notes': f'Revision of {src.document_no}'})
        return Response(self.out(self._get(p.pk), True), status=201)


# ---- AC-13 journals -----------------------------------------------------------------------------------------------------
class LineIn(serializers.Serializer):
    accountId = serializers.UUIDField()
    debit = serializers.DecimalField(**M, required=False, default=Z)
    credit = serializers.DecimalField(**M, required=False, default=Z)
    projectId = serializers.UUIDField(required=False, allow_null=True)
    narration = serializers.CharField(max_length=300, required=False, allow_blank=True)


class JournalIn(serializers.Serializer):
    entityId = serializers.UUIDField(required=False)
    expectedVersion = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=['manual', 'opening'], required=False)
    voucherDate = serializers.DateField(source='voucher_date', required=False)
    narrative = serializers.CharField(max_length=500, required=False, allow_blank=True)
    lines = LineIn(many=True, required=False)


class ReverseIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    on = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=400, required=False, allow_blank=True, default='')


class JournalViewSet(Base):
    model = Voucher
    resource = 'journal'

    def qs(self): return super().qs().select_related('period', 'reversal_of', 'posted_by')

    def out(self, v, full=False):
        d = {**self.common(v), 'kind': v.kind, 'voucherDate': v.voucher_date, 'narrative': v.narrative, 'debitTotal': svc.s2(v.debit_total),
             'creditTotal': svc.s2(v.credit_total), 'sourceType': v.source_type, 'sourceRef': v.source_ref, 'sourceLink': v.source_link,
             'postedAt': v.posted_at, 'postedBy': svc.who(v.posted_by), 'period': f'{v.period.start:%b %Y}' if v.period_id else None,
             'periodLocked': bool(v.period_id and v.period.status == 'locked')}
        if full:
            rev = getattr(v, 'reversed_by', None) if hasattr(v, 'reversed_by') else None
            d.update({'lines': [{'id': str(L.id), 'account': acct_ref(L.account), 'accountId': str(L.account_id), 'debit': svc.s2(L.debit), 'credit': svc.s2(L.credit),
                                 'projectId': str(L.project_id) if L.project_id else None, 'project': L.project.code if L.project_id else None,
                                 'narration': L.narration, 'sourceKey': L.source_account_key}
                                for L in v.lines.select_related('account', 'project')],
                      'reversalOf': {'id': str(v.reversal_of_id), 'documentNo': v.reversal_of.document_no} if v.reversal_of_id else None,
                      'reversedBy': {'id': str(rev.pk), 'documentNo': rev.document_no, 'on': rev.voucher_date} if rev else None,
                      'sourceKey': v.source_key, 'permittedTransitions': svc.jv_transitions(v, self.authz, self.request.user), 'stage': self.stage(v),
                      'history': history(v), 'canEdit': v.kind in ('manual', 'opening') and v.status in svc.EDITABLE and v.created_by_id == self.request.user.pk
                      and self.authz.can('journal', 'edit_draft', v).allowed})
        return d

    def list(self, request):
        qs = self.scope_filter(self.qs())
        q = request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('kind'): qs = qs.filter(kind=q['kind'])
        if q.get('source'): qs = qs.filter(source_type=q['source'])
        if q.get('from'): qs = qs.filter(voucher_date__gte=dparam(request, 'from', None))
        if q.get('to'): qs = qs.filter(voucher_date__lte=dparam(request, 'to', None))
        if q.get('account'): qs = qs.filter(lines__account_id=q['account']).distinct()
        t = q.get('search', '').strip()
        if t: qs = qs.filter(Q(document_no__icontains=t) | Q(narrative__icontains=t) | Q(source_ref__icontains=t))
        if q.get('mine'): qs = qs.filter(created_by=request.user)
        return Response({'items': [self.out(v) for v in qs.order_by('-voucher_date', '-created_at')[:1000]], 'nextCursor': None})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), True))

    def _rows(self, d):
        rows = d.pop('lines', None)
        return [dict(r, accountId=str(r['accountId']), projectId=str(r['projectId']) if r.get('projectId') else None) for r in rows] if rows is not None else None

    @idempotent
    def create(self, request):
        ser = JournalIn(data=request.data); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        e = self.entity(d.pop('entityId', None), 'create_draft')
        d.pop('expectedVersion', None)
        v = svc.jv_create(request.user, self.authz, e, d, self._rows(d) or [])
        return Response(self.out(self._get(v.pk), True), status=201)

    def partial_update(self, request, pk=None):
        ser = JournalIn(data=request.data, partial=True); ser.is_valid(raise_exception=True); d = dict(ser.validated_data)
        d.pop('entityId', None)
        rows = self._rows(d)
        v = svc.jv_update(request.user, self.authz, self._get(pk), d.pop('expectedVersion', None), d, rows)
        return Response(self.out(self._get(v.pk), True))

    @action(detail=True, methods=['post'])
    def transitions(self, request, pk=None):
        ser = Act(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        v = svc.jv_transition(request.user, self.authz, self._get(pk), d['expectedVersion'], d['action'], d['note'])
        return Response(self.out(self._get(v.pk), True))

    @action(detail=True, methods=['post'])
    def reverse(self, request, pk=None):
        ser = ReverseIn(data=request.data); ser.is_valid(raise_exception=True); d = ser.validated_data
        r = svc.jv_reverse(request.user, self.authz, self._get(pk), d['expectedVersion'], d.get('on'), d['reason'])
        return Response(self.out(self._get(r.pk), True), status=201)


# ---- periods ------------------------------------------------------------------------------------------------------------
class PeriodViewSet(Base):
    model = FiscalPeriod
    resource = 'fiscal_period'

    def list(self, request):
        e = self.default_entity()
        today = business_date()
        fy0 = svc.fy_start(e, dparam(request, 'on', today))
        for i in range(12):
            m = (fy0.month - 1 + i) % 12 + 1
            y = fy0.year + (fy0.month - 1 + i) // 12
            if date(y, m, 1) <= today: svc.ensure_period(e.pk, date(y, m, 1))
        rows = []
        for p in FiscalPeriod.objects.filter(entity=e, start__gte=fy0, start__lt=date(fy0.year + 1, fy0.month, 1)).select_related('locked_by'):
            vq = Voucher.objects.filter(entity=e, voucher_date__range=(p.start, p.end))
            rows.append({'id': str(p.pk), 'start': p.start, 'end': p.end, 'label': f'{p.start:%b %Y}', 'fiscalYear': p.fiscal_year, 'status': p.status,
                         'version': p.version, 'lockedAt': p.locked_at, 'lockedBy': svc.who(p.locked_by), 'history': p.history,
                         'posted': vq.filter(status__in=['posted', 'reversed']).count(), 'inReview': vq.filter(status='in_review').count(),
                         'exceptions': SourceEvent.objects.filter(entity=e, status__in=['pending', 'exception']).filter(
                             Q(post_on__isnull=True, on__range=(p.start, p.end)) | Q(post_on__range=(p.start, p.end))).count(),
                         'ended': p.end < today})
        return Response({'entityId': str(e.pk), 'fyStart': fy0, 'items': rows, 'entities': self.entities(),
                         'canLock': self.authz.check('fiscal_period', 'lock', entity_id=e.pk).allowed,
                         'canUnlock': self.authz.check('fiscal_period', 'unlock', entity_id=e.pk).allowed})

    def _period(self, pk):
        p = FiscalPeriod.objects.filter(pk=pk, org=self.request.user.org).first()
        if not p or not self.authz.check('fiscal_period', 'view', entity_id=p.entity_id).allowed: raise Http404
        return p

    @action(detail=True, methods=['post'])
    def lock(self, request, pk=None):
        p = svc.period_lock(request.user, self.authz, self._period(pk), request.data.get('reason', ''))
        return Response({'id': str(p.pk), 'status': p.status})

    @action(detail=True, methods=['post'])
    def unlock(self, request, pk=None):
        p = svc.period_unlock(request.user, self.authz, self._period(pk), request.data.get('reason', ''))
        return Response({'id': str(p.pk), 'status': p.status})


# ---- AC-08 trial balance, ledger, module postings -----------------------------------------------------------------------
class LedgerViewSet(Base):
    model = SourceEvent
    resource = 'ledger'

    def range(self, e):
        today = business_date()
        start = dparam(self.request, 'from', svc.fy_start(e, today))
        end = dparam(self.request, 'to', today)
        if end < start: raise DomainError('"To" must be on or after "From"', field_errors={'to': ['Invalid']})
        return start, end

    def list(self, request):
        """Books summary: setup state, module posting counts, exceptions."""
        ents = self.entities()
        if not ents: raise Http404
        e = self.default_entity()
        by = {}
        for r in SourceEvent.objects.filter(entity=e).values('source_type', 'status'):
            by.setdefault(r['source_type'], {'posted': 0, 'pending': 0, 'exception': 0, 'ignored': 0})[r['status']] += 1
        return Response({'entities': ents, 'entityId': str(e.pk), 'booksReady': svc.books_ready(e),
                         'policy': (lambda p: {'id': str(p.pk), 'documentNo': p.document_no, 'effectiveFrom': p.effective_from} if p else None)(svc.active_policy(e.pk, business_date())),
                         'draftPolicy': (lambda p: {'id': str(p.pk), 'documentNo': p.document_no, 'status': p.status} if p else None)(
                             PostingPolicy.objects.filter(entity=e, status__in=['draft', 'returned', 'in_review']).first()),
                         'sources': [{'type': k, 'label': v, **by.get(k, {'posted': 0, 'pending': 0, 'exception': 0, 'ignored': 0})} for k, v in svc.SOURCE_LABELS.items()],
                         'unmapped': svc.unmapped_keys(e.pk), 'canSync': self.authz.check('ledger', 'sync', entity_id=e.pk).allowed,
                         'canRedate': self.authz.check('journal', 'approve', entity_id=e.pk).allowed,
                         'canSetUp': self.authz.check('gl_account', 'configure', entity_id=e.pk).allowed})

    @action(detail=False, methods=['get'], url_path='trial-balance')
    def trial_balance(self, request):
        e = self.default_entity()
        start, end = self.range(e)
        pid = request.query_params.get('project') or None
        if pid and not Project.objects.filter(pk=pid, entity=e).exists(): raise DomainError('Unknown project', field_errors={'project': ['Invalid']})
        tb = svc.trial_balance(e, start, end, pid, include_zero=request.query_params.get('zero') == '1')
        if request.query_params.get('export') == 'csv':
            from sales.api import csv_response
            rows = [[r['code'], r['name'], r['group'], r['openingDr'], r['openingCr'], r['debit'], r['credit'], r['closingDr'], r['closingCr']] for r in tb['rows']]
            t = tb['totals']
            rows.append(['', 'TOTAL', '', t.get('openingDr'), t.get('openingCr'), t.get('debit'), t.get('credit'), t.get('closingDr'), t.get('closingCr')])
            return csv_response(f'trial-balance-{e.code}-{start}-{end}', ['Code', 'Account', 'Group', 'Opening Dr', 'Opening Cr', 'Debit', 'Credit',
                                                                         'Closing Dr', 'Closing Cr'], rows)
        return Response({**tb, 'entityId': str(e.pk), 'entity': e.name, 'from': start, 'to': end, 'projectId': pid, 'generatedAt': business_date(),
                         'entities': self.entities(), 'projects': [{'id': str(p.pk), 'code': p.code, 'name': p.name} for p in Project.objects.filter(entity=e).order_by('code')]})

    @action(detail=False, methods=['get'], url_path=r'account/(?P<account_id>[^/.]+)')
    def account(self, request, account_id=None):
        a = GlAccount.objects.filter(pk=account_id, org=request.user.org).select_related('group', 'entity__org').first()
        if not a or not self.authz.check('ledger', 'view', entity_id=a.entity_id).allowed: raise Http404
        start, end = self.range(a.entity)
        led = svc.ledger(a, start, end, request.query_params.get('project') or None)
        if request.query_params.get('export') == 'csv':
            from sales.api import csv_response
            rows = [[r['on'], r['documentNo'], r['narrative'], r['sourceRef'], r['project'] or '', r['debit'], r['credit'], f"{r['balance']} {r['side']}"] for r in led['rows']]
            return csv_response(f'ledger-{a.code}-{start}-{end}', ['Date', 'Voucher', 'Narration', 'Source', 'Project', 'Debit', 'Credit', 'Balance'], rows)
        return Response({**led, 'account': {**acct_ref(a), 'group': a.group.name, 'nature': a.group.nature, 'kind': a.kind}, 'from': start, 'to': end})

    @action(detail=False, methods=['get'])
    def events(self, request):
        e = self.default_entity()
        qs = SourceEvent.objects.filter(entity=e).select_related('voucher')
        q = request.query_params
        if q.get('status'): qs = qs.filter(status=q['status'])
        if q.get('source'): qs = qs.filter(source_type=q['source'])
        if q.get('key'): qs = qs.filter(missing_keys__contains=[q['key']])
        t = q.get('search', '').strip()
        if t: qs = qs.filter(Q(doc_ref__icontains=t) | Q(source_key__icontains=t))
        return Response({'items': [{'id': str(x.pk), 'sourceType': x.source_type, 'source': svc.SOURCE_LABELS.get(x.source_type, x.source_type), 'kind': x.kind,
                                    'on': x.on, 'postOn': x.post_on, 'docRef': x.doc_ref, 'link': x.link, 'narrative': x.narrative, 'total': svc.s2(x.total),
                                    'status': x.status, 'errorCode': x.error_code, 'error': x.error, 'missingKeys': x.missing_keys, 'entries': x.entries,
                                    'voucher': {'id': str(x.voucher_id), 'documentNo': x.voucher.document_no} if x.voucher_id else None}
                                   for x in qs.order_by('-on', '-discovered_at')[:1000]], 'nextCursor': None})

    @action(detail=False, methods=['post'])
    def sync(self, request):
        e = self.entity(request.data.get('entityId'), 'sync')
        return Response(svc.sync(e.pk, request.user))

    @action(detail=False, methods=['post'], url_path=r'events/(?P<event_id>[^/.]+)/redate')
    def redate(self, request, event_id=None):
        ev = SourceEvent.objects.filter(pk=event_id, org=request.user.org).first()
        if not ev or not self.authz.check('ledger', 'view', entity_id=ev.entity_id).allowed: raise Http404
        try: on = date.fromisoformat(request.data.get('postOn') or '')
        except ValueError: raise DomainError('Enter the posting date', field_errors={'postOn': ['Required']})
        svc.event_repost_on(request.user, self.authz, ev, on, request.data.get('reason', ''))
        ev.refresh_from_db()
        return Response({'id': str(ev.pk), 'status': ev.status, 'postOn': ev.post_on})
