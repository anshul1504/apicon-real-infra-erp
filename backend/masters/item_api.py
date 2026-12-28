"""⭐ ITM-01 Item master: dedicated CRUD for the corporate item catalogue (Procurement & Stores → Item master).

Access (resource `item`, any entity of the org — items are org-wide):
  list / view   — every procurement, stores, site and accounts role (MASTER_VIEW)
  create / edit — store keeper, procurement buyer (makers who meet new material first)
  deactivate    — store checker, procurement approver (also reactivate)
  administer    — organisation admin / super admin: everything incl. delete of an unused item
Guards: unique code and name, HSN 4–8 digits, unit cannot change once the item is used, an item with stock
on hand cannot be deactivated, delete only when nothing refers to it; every change is audited with old → new values.
"""
import re
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from django.utils.functional import cached_property
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.idempotency import idempotent
from core.models import AuditEvent
from core.services import DomainError, Forbidden, audit, check_version
from iam.authz import Authz
from sales.api import csv_response

from .models import Item, ItemCategory, Uom

PREFIX = {'CIVIL': 'CIV', 'MECH': 'MEC'}  # auto code per category, e.g. MEC-0872
ACTS = ('create', 'edit', 'deactivate', 'delete')


def _who(u): return (u.get_full_name() or u.username) if u else None


class ItemIn(serializers.Serializer):
    code = serializers.CharField(required=False, allow_blank=True, max_length=30)
    name = serializers.CharField(max_length=200)
    categoryId = serializers.UUIDField(required=False, allow_null=True)
    baseUomId = serializers.UUIDField()
    hsn = serializers.CharField(required=False, allow_blank=True, default='', max_length=10)
    lotTracked = serializers.BooleanField(required=False, default=False)
    expectedVersion = serializers.IntegerField(required=False)


class ItemMasterViewSet(viewsets.ViewSet):
    @cached_property
    def authz(self): return Authz(self.request.user)

    def may(self, act):
        """Item is org-wide: a grant in any entity counts. `administer` (org admin) implies every action."""
        g = self.authz.grants
        if any(r == 'item' and a == 'administer' for (_ro, r, a) in g): return True
        if act in ('list', 'view'): return any(r == 'item' and a in ('list', 'view') for (_ro, r, a) in g)
        return any(r == 'item' and a == act for (_ro, r, a) in g)

    def need(self, act):
        if not self.may(act):
            raise Forbidden({'create': 'Your role cannot add items', 'edit': 'Your role cannot change items',
                             'deactivate': 'Only the store checker, procurement approver or admin can deactivate items',
                             'delete': 'Only the organisation admin can delete items'}.get(act, 'Not permitted'), code='FORBIDDEN')

    def perms(self): return {a: self.may(a) for a in ACTS}

    def _get(self, pk):
        self.need('view')
        o = Item.objects.select_related('category', 'base_uom').filter(org=self.request.user.org, pk=pk).first()
        if not o: raise Http404
        return o

    # ---- usage ---------------------------------------------------------------------------------------------------
    @staticmethod
    def usage(o):
        """Every record that refers to the item (PROTECT foreign keys across modules)."""
        out = []
        for rel in Item._meta.related_objects:
            if not (rel.one_to_many or rel.one_to_one) or rel.related_model is Item: continue
            n = rel.related_model._default_manager.filter(**{rel.field.name: o}).count()
            if n: out.append({'what': rel.related_model._meta.verbose_name_plural.capitalize(), 'count': n})
        return out

    @staticmethod
    def on_hand(o):
        from procurement.models import StockLot
        from procurement.receipts import balance
        total = Decimal('0')
        for lot in StockLot.objects.filter(item=o):
            try: total += balance(lot, 'accepted')
            except Exception: pass  # noqa: BLE001 — a lot the ledger cannot price yet does not block the master
        return total

    def out(self, o, full=False):
        d = {'id': str(o.pk), 'version': o.version, 'code': o.code, 'name': o.name, 'categoryId': str(o.category_id) if o.category_id else None,
             'category': o.category.name if o.category_id else None, 'baseUomId': str(o.base_uom_id), 'uom': o.base_uom.code, 'uomName': o.base_uom.name,
             'hsn': o.hsn_code, 'lotTracked': o.lot_tracked, 'active': o.is_active, 'updatedAt': o.updated_at}
        if full:
            use = self.usage(o)
            d.update(usage=use, used=bool(use), onHand=str(self.on_hand(o)),
                     history=[{'action': e.action.replace('item.', '').replace('_', ' '), 'at': e.at, 'by': _who(e.actor), 'reason': e.reason, 'data': e.data}
                              for e in AuditEvent.objects.filter(object_type='masters.item', object_id=str(o.pk)).select_related('actor').order_by('-at')[:50]])
        return d

    # ---- list / detail -------------------------------------------------------------------------------------------
    def list(self, request):
        self.need('list')
        q = request.query_params
        qs = Item.objects.filter(org=request.user.org, approval='approved').select_related('category', 'base_uom')
        st = q.get('status', 'active')
        if st == 'active': qs = qs.filter(is_active=True)
        elif st == 'inactive': qs = qs.filter(is_active=False)
        if q.get('category'): qs = qs.filter(category_id=q['category']) if q['category'] != 'none' else qs.filter(category__isnull=True)
        if q.get('uom'): qs = qs.filter(base_uom_id=q['uom'])
        if q.get('hsn') == 'missing': qs = qs.filter(hsn_code='')
        elif q.get('hsn') == 'present': qs = qs.exclude(hsn_code='')
        if q.get('search'):
            for t in q['search'].split()[:5]: qs = qs.filter(Q(code__icontains=t) | Q(name__icontains=t) | Q(hsn_code__icontains=t))
        qs = qs.order_by('code')
        if q.get('export') == 'csv':
            return csv_response('item-master', ['Code', 'Name', 'Category', 'Unit', 'HSN', 'Lot tracked', 'Active'],
                                [[o.code, o.name, o.category.name if o.category_id else '', o.base_uom.code, o.hsn_code, 'Yes' if o.lot_tracked else 'No',
                                  'Yes' if o.is_active else 'No'] for o in qs])
        base = Item.objects.filter(org=request.user.org, approval='approved')
        cats = ItemCategory.objects.filter(org=request.user.org, is_active=True).annotate(n=Count('item', filter=Q(item__is_active=True))).order_by('name')
        return Response({'items': [self.out(o) for o in qs[:3000]], 'permissions': self.perms(),
                         'counts': {'active': base.filter(is_active=True).count(), 'inactive': base.filter(is_active=False).count(),
                                    'noHsn': base.filter(is_active=True, hsn_code='').count(),
                                    'requests': Item.objects.filter(org=request.user.org, approval='pending').count()},
                         'categories': [{'value': str(c.pk), 'label': c.name, 'code': c.code, 'count': c.n} for c in cats],
                         'uoms': [{'value': str(u.pk), 'label': f'{u.code} — {u.name}', 'code': u.code} for u in Uom.objects.filter(org=request.user.org, is_active=True).order_by('code')]})

    def retrieve(self, request, pk=None): return Response(self.out(self._get(pk), full=True))

    # ---- new item requests (asked from a material request; not in the catalogue until approved) -------------------
    def may_decide(self): return may_decide_items(self.request.user)

    @action(detail=False, methods=['get'], url_path='requests')
    def requests(self, request):
        self.need('list')
        from procurement.models import MaterialRequestLine
        st = request.query_params.get('status', 'pending')
        qs = (Item.objects.filter(org=request.user.org, approval=st if st in ('pending', 'approved', 'rejected') else 'pending')
              .exclude(requested_by__isnull=True).select_related('base_uom', 'category', 'requested_by', 'decided_by').order_by('-created_at')[:500])
        if request.query_params.get('id'):
            try: qs = [o for o in qs if str(o.pk) == request.query_params['id']] or list(Item.objects.filter(org=request.user.org, pk=request.query_params['id'])
                                                                                        .exclude(requested_by__isnull=True).select_related('base_uom', 'category', 'requested_by', 'decided_by'))
            except (ValueError, DjangoValidationError): qs = []
        used, lines = {}, {}
        for ln in MaterialRequestLine.objects.filter(item__in=list(qs)).select_related('request__project', 'request__site', 'request__created_by', 'uom'):
            used.setdefault(ln.item_id, set()).add(ln.request.document_no or 'Draft')
            dims = ' × '.join(f'{k} {v.normalize()}' for k, v in (('L', ln.length), ('W', ln.width), ('T', ln.thickness)) if v is not None)
            lines.setdefault(ln.item_id, []).append({'mrId': str(ln.request_id), 'documentNo': ln.request.document_no or 'Draft', 'status': ln.request.status,
                                                     'project': ln.request.project.code, 'site': ln.request.site.code if ln.request.site_id else '',
                                                     'qty': str(ln.qty.normalize()), 'uom': ln.uom.code if ln.uom_id else '', 'grade': ln.grade, 'spec': ln.spec, 'dims': dims,
                                                     'usage': ln.usage, 'remarks': ln.remarks, 'needBy': ln.request.need_by, 'by': _who(ln.request.created_by)})
        return Response({'canDecide': self.may_decide(), 'items': [{
            **self.out(o), 'approval': o.approval, 'note': o.request_note, 'requestedBy': _who(o.requested_by), 'requestedById': str(o.requested_by_id),
            'requestedAt': o.created_at, 'decidedBy': _who(o.decided_by), 'decidedAt': o.decided_at, 'usedIn': sorted(used.get(o.pk, [])), 'lines': lines.get(o.pk, [])} for o in qs]})

    def _pending(self, pk):
        if not self.may_decide(): raise Forbidden('Your role cannot approve item requests')
        o = Item.objects.select_for_update(of=('self',)).select_related('base_uom').filter(org=self.request.user.org, pk=pk, approval='pending').first()
        if not o: raise DomainError('This item request is already decided', code='INVALID_TRANSITION', status=409)
        if o.requested_by_id == self.request.user.pk and not self.may('administer'):
            raise Forbidden('You cannot approve your own item request')
        return o

    def _tell(self, o, title, body):
        from notify.services import _add
        if o.requested_by_id:
            _add(o.requested_by, f'item-req-done:{o.pk}', 'approval', title, body, '/procurement/material-requests', 'info')

    @action(detail=True, methods=['post'], url_path='approve')
    @transaction.atomic
    def approve(self, request, pk=None):
        """Stores check / correct name, unit, category, HSN and code, then the item joins the catalogue."""
        o = self._pending(pk)
        v = request.data
        s = ItemIn(data={'name': v.get('name', o.name), 'categoryId': v.get('categoryId', str(o.category_id) if o.category_id else None),
                         'baseUomId': v.get('baseUomId', str(o.base_uom_id)), 'hsn': v.get('hsn', o.hsn_code), 'code': v.get('code', '')})
        s.is_valid(raise_exception=True)
        d = self._clean(s.validated_data, o)
        if d['base_uom'].pk != o.base_uom_id and self.usage(o):
            raise DomainError('The unit cannot change: a request already uses this item in its unit', field_errors={'baseUomId': ['Keep the requested unit']})
        d['code'] = d['code'] or (o.code if not o.code.startswith('NEW-') else self._next_code(d['category']))
        before = {'code': o.code, 'name': o.name}
        for k, x in d.items(): setattr(o, k, x)
        o.approval, o.is_active, o.decided_by, o.decided_at = 'approved', True, request.user, timezone.now()
        o.save()
        audit('item.request_approved', o, actor=request.user, org_id=o.org_id, object_type='masters.item', object_id=str(o.pk),
              data={'before': before, 'code': o.code, 'name': o.name})
        self._tell(o, f'Item approved — {o.code}', f'{o.name} is now in the item master as {o.code}.')
        return Response(self.out(o))

    @action(detail=True, methods=['post'], url_path='reject')
    @transaction.atomic
    def reject(self, request, pk=None):
        o = self._pending(pk)
        note = str(request.data.get('note', '')).strip()
        if not note: raise DomainError('Say why it is rejected (e.g. use existing item ISA 50X50X6)', field_errors={'note': ['Required']})
        o.approval, o.is_active, o.decided_by, o.decided_at, o.request_note = 'rejected', False, request.user, timezone.now(), note[:300]
        o.save()
        audit('item.request_rejected', o, actor=request.user, org_id=o.org_id, object_type='masters.item', object_id=str(o.pk), reason=note)
        self._tell(o, f'Item request rejected — {o.name}', f'{note}. Change the item on your material request.')
        return Response({'ok': True})

    # ---- create / edit -------------------------------------------------------------------------------------------
    def _clean(self, v, o=None):
        org, errs = self.request.user.org, {}
        name = re.sub(r'\s+', ' ', v['name']).strip()
        if not name: errs['name'] = ['Required']
        elif Item.objects.filter(org=org, name__iexact=name, is_active=True).exclude(pk=o.pk if o else None).exists():
            errs['name'] = ['An active item with this name already exists']
        uom = Uom.objects.filter(org=org, pk=v['baseUomId'], is_active=True).first()
        if not uom: errs['baseUomId'] = ['Choose a unit']
        cat = None
        if v.get('categoryId'):
            cat = ItemCategory.objects.filter(org=org, pk=v['categoryId'], is_active=True).first()
            if not cat: errs['categoryId'] = ['Choose a category']
        hsn = re.sub(r'\s', '', v.get('hsn') or '')
        if hsn and not re.fullmatch(r'\d{4,8}', hsn): errs['hsn'] = ['HSN is 4–8 digits']
        code = re.sub(r'\s+', '', (v.get('code') or '')).upper()
        if code and not re.fullmatch(r'[A-Z0-9./_-]{2,30}', code): errs['code'] = ['Letters, digits, - . / _ only']
        if code and Item.objects.filter(org=org, code__iexact=code).exclude(pk=o.pk if o else None).exists(): errs['code'] = ['This code is already used']
        if errs: raise DomainError('Please correct the highlighted fields', field_errors=errs)
        return {'name': name[:200], 'base_uom': uom, 'category': cat, 'hsn_code': hsn, 'lot_tracked': v.get('lotTracked', False), 'code': code}

    def _next_code(self, cat):
        pre = PREFIX.get(cat.code if cat else '', 'ITM')
        nums = [int(m.group(1)) for c in Item.objects.filter(org=self.request.user.org, code__startswith=f'{pre}-').values_list('code', flat=True)
                if (m := re.fullmatch(rf'{pre}-(\d+)', c))]
        return f'{pre}-{(max(nums) + 1 if nums else 1):04d}'

    @idempotent
    @transaction.atomic
    def create(self, request):
        self.need('create')
        s = ItemIn(data=request.data); s.is_valid(raise_exception=True)
        d = self._clean(s.validated_data)
        d['code'] = d['code'] or self._next_code(d['category'])
        o = Item.objects.create(org=request.user.org, **d)
        audit('item.create', o, actor=request.user, org_id=o.org_id, object_type='masters.item', object_id=str(o.pk),
              data={'code': o.code, 'name': o.name, 'uom': o.base_uom.code, 'category': o.category.name if o.category_id else None})
        return Response(self.out(o, full=True), status=201)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        self.need('edit')
        o = Item.objects.select_for_update(of=('self',)).select_related('category', 'base_uom').filter(org=request.user.org, pk=pk).first()
        if not o: raise Http404
        s = ItemIn(data={'name': o.name, 'baseUomId': o.base_uom_id, 'categoryId': o.category_id, 'hsn': o.hsn_code, 'lotTracked': o.lot_tracked,
                         'code': o.code, **request.data})
        s.is_valid(raise_exception=True)
        check_version(o, s.validated_data.get('expectedVersion'))
        d = self._clean(s.validated_data, o)
        d['code'] = d['code'] or o.code
        if d['base_uom'].pk != o.base_uom_id and self.usage(o):
            raise DomainError('The unit cannot change after the item is used — create a new item instead', field_errors={'baseUomId': ['Item already used']})
        if d['code'] != o.code and self.usage(o) and not self.may('delete'):
            raise DomainError('Only the admin can change the code of an item already used', field_errors={'code': ['Item already used']})
        changes = {}
        for f, val in d.items():
            old = getattr(o, f)
            if old != val:
                changes[f] = [str(old) if old is not None else None, str(val) if val is not None else None]
                setattr(o, f, val)
        if not changes: return Response(self.out(o, full=True))
        o.version += 1
        o.save()
        audit('item.edit', o, actor=request.user, org_id=o.org_id, object_type='masters.item', object_id=str(o.pk), data=changes)
        return Response(self.out(o, full=True))

    # ---- deactivate / reactivate / delete ------------------------------------------------------------------------
    def _state(self, request, pk, active):
        self.need('deactivate')
        o = self._get(pk)
        check_version(o, request.data.get('expectedVersion'))
        reason = (request.data.get('reason') or '').strip()
        if not active:
            if not reason: raise DomainError('Write why the item is deactivated', field_errors={'reason': ['Required']})
            if self.on_hand(o) > 0: raise DomainError('This item still has stock — issue, transfer or adjust it first', code='STOCK_ON_HAND', status=409)
        elif Item.objects.filter(org=o.org, name__iexact=o.name, is_active=True).exclude(pk=o.pk).exists():
            raise DomainError('Another active item has the same name', code='DUPLICATE', status=409)
        if o.is_active == active: return Response(self.out(o, full=True))
        o.is_active = active; o.version += 1; o.save(update_fields=['is_active', 'version', 'updated_at'])
        audit('item.reactivate' if active else 'item.deactivate', o, actor=request.user, org_id=o.org_id, object_type='masters.item', object_id=str(o.pk), reason=reason[:300])
        return Response(self.out(o, full=True))

    @action(detail=True, methods=['post'], url_path='deactivate')
    @transaction.atomic
    def deactivate(self, request, pk=None): return self._state(request, pk, False)

    @action(detail=True, methods=['post'], url_path='reactivate')
    @transaction.atomic
    def reactivate(self, request, pk=None): return self._state(request, pk, True)

    @transaction.atomic
    def destroy(self, request, pk=None):
        self.need('delete')
        o = self._get(pk)
        use = self.usage(o)
        if use: raise DomainError('Used in ' + ', '.join(f"{u['what']} ({u['count']})" for u in use) + ' — deactivate it instead', code='IN_USE', status=409)
        audit('item.delete', None, actor=request.user, org_id=o.org_id, object_type='masters.item', object_id=str(o.pk), data={'code': o.code, 'name': o.name})
        o.delete()
        return Response(status=204)


def may_decide_items(user):
    """Stores / purchase / admin who keep the item master decide new item requests (same rule as the item master view)."""
    from iam.authz import Authz
    g = Authz(user).grants
    return user.is_superuser or any(r == 'item' and a in ('create', 'deactivate', 'administer') for (_ro, r, a) in g)
