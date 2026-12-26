"""⭐ Vendor price list (Procurement & Stores → Vendor price list, `/procurement/vendor-prices`).

A vendor's agreed / offered rate for an item over a validity period — the buyer's reference before an RFQ or PO.
Not a purchase document: posted rate history (quoted / ordered / invoiced, PR-19) stays in MaterialRate.

Access (resource `vendor_price`, org-wide — a grant in any entity counts):
  list / view   — buyers, approvers, stores, project controls, finance, management, auditor
  create / edit — procurement buyer, vendor admin
  deactivate    — procurement approver (also reactivate)
  delete        — procurement approver; administer (org admin) = everything
Rules: rate > 0, valid-to not before valid-from, GST 0–28 %. A new rate for the same vendor + item + unit that starts
later closes the running one the day before (superseded) — never two running rates for one vendor and item.
Every change is audited with old → new values.
"""
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Min, Q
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
from masters.models import Item, ItemCategory, Uom
from sales.api import csv_response
from vendors.models import Vendor

from .models import MaterialRate, VendorPrice

ACTS = ('create', 'edit', 'deactivate', 'delete')
RES = 'vendor_price'


def _who(u): return (u.get_full_name() or u.username) if u else None


def parse_rate(v):
    """'1029/-', '₹ 2,950.00', '450/- PER NOS HARSH' → Decimal('…'); None when no number."""
    if v is None: return None
    if isinstance(v, (int, float, Decimal)): return Decimal(str(v)) if Decimal(str(v)) > 0 else None
    m = re.search(r'\d[\d,]*(?:\.\d+)?', str(v))
    if not m: return None
    try:
        d = Decimal(m.group(0).replace(',', ''))
        return d if d > 0 else None
    except InvalidOperation:
        return None


def state(o, today=None):
    today = today or timezone.localdate()
    if not o.is_active: return 'inactive'
    if o.valid_from > today: return 'upcoming'
    if o.valid_to and o.valid_to < today: return 'expired'
    return 'current'


def supersede(org, vendor, item, uom, valid_from, user, exclude=None):
    """Close the running rate(s) of the same vendor + item + unit that started earlier; refuse a clash otherwise."""
    qs = VendorPrice.objects.select_for_update().filter(org=org, vendor=vendor, item=item, uom=uom, is_active=True).exclude(pk=exclude)
    for p in qs:
        if p.valid_to and p.valid_to < valid_from: continue
        if p.valid_from < valid_from:
            old = p.valid_to
            p.valid_to = valid_from - timedelta(days=1); p.version += 1; p.updated_by = user
            p.save(update_fields=['valid_to', 'version', 'updated_by', 'updated_at'])
            audit('vendor_price.superseded', p, actor=user, org_id=org.pk, object_type='procurement.vendorprice', object_id=str(p.pk),
                  data={'validTo': [str(old) if old else None, str(p.valid_to)]})
        else:
            raise DomainError(f'{vendor.legal_name} already has a rate for this item from {p.valid_from:%d-%m-%Y} — edit that one or start later',
                              code='OVERLAP', status=409, field_errors={'validFrom': ['Overlaps another rate of this vendor']})


class PriceIn(serializers.Serializer):
    vendorId = serializers.UUIDField()
    itemId = serializers.UUIDField()
    uomId = serializers.UUIDField(required=False, allow_null=True)
    rate = serializers.DecimalField(max_digits=18, decimal_places=2)
    gstPct = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, allow_null=True)
    brand = serializers.CharField(required=False, allow_blank=True, default='', max_length=120)
    minQty = serializers.DecimalField(max_digits=18, decimal_places=3, required=False, allow_null=True)
    leadDays = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=365)
    validFrom = serializers.DateField(required=False)
    validTo = serializers.DateField(required=False, allow_null=True)
    remarks = serializers.CharField(required=False, allow_blank=True, default='', max_length=300)
    expectedVersion = serializers.IntegerField(required=False)


class VendorPriceViewSet(viewsets.ViewSet):
    @cached_property
    def authz(self): return Authz(self.request.user)

    def may(self, act):
        g = self.authz.grants
        if any(r == RES and a == 'administer' for (_ro, r, a) in g): return True
        if act in ('list', 'view'): return any(r == RES and a in ('list', 'view') for (_ro, r, a) in g)
        return any(r == RES and a == act for (_ro, r, a) in g)

    def need(self, act):
        if not self.may(act):
            raise Forbidden({'create': 'Your role cannot add vendor prices', 'edit': 'Your role cannot change vendor prices',
                             'deactivate': 'Only the procurement approver or admin can deactivate a price',
                             'delete': 'Only the procurement approver or admin can delete a price'}.get(act, 'Not permitted'), code='FORBIDDEN')

    def perms(self): return {a: self.may(a) for a in ACTS}

    def base(self):
        return VendorPrice.objects.filter(org=self.request.user.org).select_related('vendor', 'item', 'item__category', 'uom', 'created_by', 'updated_by')

    def _get(self, pk, lock=False):
        qs = self.base()
        if lock: qs = qs.select_for_update(of=('self',))
        o = qs.filter(pk=pk).first()
        if not o: raise Http404
        return o

    def out(self, o, full=False, today=None):
        d = {'id': str(o.pk), 'version': o.version, 'vendorId': str(o.vendor_id), 'vendor': o.vendor.legal_name, 'vendorNo': o.vendor.document_no,
             'vendorStatus': o.vendor.status, 'itemId': str(o.item_id), 'itemCode': o.item.code, 'item': o.item.name,
             'category': o.item.category.name if o.item.category_id else None, 'uomId': str(o.uom_id), 'uom': o.uom.code, 'rate': str(o.rate),
             'gstPct': str(o.gst_pct) if o.gst_pct is not None else None,
             'rateWithGst': str((o.rate * (1 + (o.gst_pct or 0) / 100)).quantize(Decimal('0.01'))) if o.gst_pct is not None else None,
             'brand': o.brand, 'minQty': str(o.min_qty) if o.min_qty is not None else None, 'leadDays': o.lead_days,
             'validFrom': o.valid_from, 'validTo': o.valid_to, 'remarks': o.remarks, 'source': o.source, 'state': state(o, today),
             'active': o.is_active, 'updatedAt': o.updated_at, 'updatedBy': _who(o.updated_by or o.created_by)}
        if full:
            d['history'] = [{'action': e.action.replace('vendor_price.', '').replace('_', ' '), 'at': e.at, 'by': _who(e.actor), 'reason': e.reason, 'data': e.data}
                            for e in AuditEvent.objects.filter(object_type='procurement.vendorprice', object_id=str(o.pk)).select_related('actor').order_by('-at')[:50]]
            d['compare'] = self._compare(o.item, o.uom)
        return d

    # ---- comparison ------------------------------------------------------------------------------------------------
    def _compare(self, item, uom=None):
        today = timezone.localdate()
        qs = self.base().filter(item=item, is_active=True, valid_from__lte=today).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
        if uom: qs = qs.filter(uom=uom)
        rows = sorted(qs, key=lambda p: p.rate)
        best = rows[0].rate if rows else None
        last = MaterialRate.objects.filter(org=self.request.user.org, item=item, kind='ordered').select_related('vendor').order_by('-effective_date', '-recorded_at').first()
        return {'prices': [{**self.out(p, today=today), 'best': p.rate == best, 'aboveBestPct': str(((p.rate - best) / best * 100).quantize(Decimal('0.1'))) if best else None}
                           for p in rows],
                'lastOrdered': {'vendor': last.vendor.legal_name, 'rate': str(last.source_rate), 'documentNo': last.document_no, 'date': last.effective_date} if last else None}

    @action(detail=False, methods=['get'])
    def compare(self, request):
        """Running rates of one item across vendors, cheapest first, with the last ordered rate (for RFQ / PO check)."""
        self.need('list')
        item = Item.objects.filter(org=request.user.org, pk=request.query_params.get('item')).first()
        if not item: raise DomainError('Choose an item', field_errors={'item': ['Required']})
        return Response({'item': {'id': str(item.pk), 'code': item.code, 'name': item.name}, **self._compare(item)})

    # ---- list / detail ---------------------------------------------------------------------------------------------
    def list(self, request):
        self.need('list')
        q, today, org = request.query_params, timezone.localdate(), request.user.org
        qs = self.base()
        live = Q(is_active=True, valid_from__lte=today) & (Q(valid_to__isnull=True) | Q(valid_to__gte=today))
        st = q.get('status', 'current')
        if st == 'current': qs = qs.filter(live)
        elif st == 'expired': qs = qs.filter(is_active=True, valid_to__lt=today)
        elif st == 'upcoming': qs = qs.filter(is_active=True, valid_from__gt=today)
        elif st == 'inactive': qs = qs.filter(is_active=False)
        if q.get('vendor'): qs = qs.filter(vendor_id=q['vendor'])
        if q.get('item'): qs = qs.filter(item_id=q['item'])
        if q.get('category'): qs = qs.filter(item__category_id=q['category'])
        if q.get('search'):
            for t in q['search'].split()[:5]:
                qs = qs.filter(Q(item__name__icontains=t) | Q(item__code__icontains=t) | Q(vendor__legal_name__icontains=t) | Q(brand__icontains=t))
        qs = qs.order_by('item__name', 'rate')
        if q.get('export') == 'csv':
            return csv_response('vendor-price-list', ['Item code', 'Item', 'Category', 'Vendor', 'Unit', 'Rate (₹, before GST)', 'GST %', 'Brand', 'Min qty',
                                                      'Lead days', 'Valid from', 'Valid to', 'State', 'Remarks'],
                                [[o.item.code, o.item.name, o.item.category.name if o.item.category_id else '', o.vendor.legal_name, o.uom.code, o.rate,
                                  o.gst_pct if o.gst_pct is not None else '', o.brand, o.min_qty or '', o.lead_days or '', o.valid_from.strftime('%d-%m-%Y'),
                                  o.valid_to.strftime('%d-%m-%Y') if o.valid_to else '', state(o, today), o.remarks] for o in qs])
        rows = list(qs[:3000])
        best = {r['item_id']: r['m'] for r in VendorPrice.objects.filter(org=org).filter(live).values('item_id').annotate(m=Min('rate'))}
        items = []
        for o in rows:
            d = self.out(o, today=today)
            d['best'] = d['state'] == 'current' and best.get(o.item_id) == o.rate
            items.append(d)
        all_ = VendorPrice.objects.filter(org=org)
        running = all_.filter(live)
        return Response({'items': items, 'permissions': self.perms(),
                         'counts': {'current': running.count(), 'expired': all_.filter(is_active=True, valid_to__lt=today).count(),
                                    'upcoming': all_.filter(is_active=True, valid_from__gt=today).count(), 'inactive': all_.filter(is_active=False).count(),
                                    'items': running.values('item').distinct().count(), 'vendors': running.values('vendor').distinct().count()},
                         'categories': [{'value': str(c.pk), 'label': c.name} for c in ItemCategory.objects.filter(org=org, is_active=True).order_by('name')]})

    def retrieve(self, request, pk=None):
        self.need('view')
        return Response(self.out(self._get(pk), full=True))

    @action(detail=False, methods=['get'])
    def options(self, request):
        """Pick lists for the form: vendors (not rejected) and active items with their base unit."""
        self.need('list')
        org = request.user.org
        return Response({'vendors': [{'value': str(v.pk), 'label': v.legal_name, 'status': v.status}
                                     for v in Vendor.objects.filter(org=org).exclude(status='rejected').order_by('legal_name')],
                         'items': [{'value': str(i.pk), 'label': f'{i.code} · {i.name}', 'uomId': str(i.base_uom_id)}
                                   for i in Item.objects.filter(org=org, is_active=True).order_by('name')],
                         'uoms': [{'value': str(u.pk), 'label': u.code} for u in Uom.objects.filter(org=org, is_active=True).order_by('code')]})

    # ---- create / edit ---------------------------------------------------------------------------------------------
    def _clean(self, v):
        org, errs = self.request.user.org, {}
        vendor = Vendor.objects.filter(org=org, pk=v['vendorId']).exclude(status='rejected').first()
        if not vendor: errs['vendorId'] = ['Choose a vendor']
        item = Item.objects.filter(org=org, pk=v['itemId'], is_active=True).first()
        if not item: errs['itemId'] = ['Choose an active item']
        uom = None
        if v.get('uomId'):
            uom = Uom.objects.filter(org=org, pk=v['uomId'], is_active=True).first()
            if not uom: errs['uomId'] = ['Choose a unit']
        elif item: uom = item.base_uom
        if v['rate'] <= 0: errs['rate'] = ['Rate must be more than zero']
        g = v.get('gstPct')
        if g is not None and not (0 <= g <= 28): errs['gstPct'] = ['GST is 0–28 %']
        vf = v.get('validFrom') or timezone.localdate()
        vt = v.get('validTo')
        if vt and vt < vf: errs['validTo'] = ['Cannot be before valid from']
        if errs: raise DomainError('Please correct the highlighted fields', field_errors=errs)
        return {'vendor': vendor, 'item': item, 'uom': uom, 'rate': v['rate'], 'gst_pct': g, 'brand': (v.get('brand') or '').strip(),
                'min_qty': v.get('minQty'), 'lead_days': v.get('leadDays'), 'valid_from': vf, 'valid_to': vt, 'remarks': (v.get('remarks') or '').strip()}

    @idempotent
    @transaction.atomic
    def create(self, request):
        self.need('create')
        s = PriceIn(data=request.data); s.is_valid(raise_exception=True)
        d = self._clean(s.validated_data)
        supersede(request.user.org, d['vendor'], d['item'], d['uom'], d['valid_from'], request.user)
        o = VendorPrice.objects.create(org=request.user.org, created_by=request.user, updated_by=request.user, **d)
        audit('vendor_price.create', o, actor=request.user, org_id=o.org_id, object_type='procurement.vendorprice', object_id=str(o.pk),
              data={'vendor': o.vendor.legal_name, 'item': o.item.code, 'rate': str(o.rate), 'uom': o.uom.code, 'validFrom': str(o.valid_from)})
        return Response(self.out(self._get(o.pk), full=True), status=201)

    @transaction.atomic
    def partial_update(self, request, pk=None):
        self.need('edit')
        o = self._get(pk, lock=True)
        cur = {'vendorId': o.vendor_id, 'itemId': o.item_id, 'uomId': o.uom_id, 'rate': o.rate, 'gstPct': o.gst_pct, 'brand': o.brand, 'minQty': o.min_qty,
               'leadDays': o.lead_days, 'validFrom': o.valid_from, 'validTo': o.valid_to, 'remarks': o.remarks}
        s = PriceIn(data={**cur, **request.data}); s.is_valid(raise_exception=True)
        check_version(o, s.validated_data.get('expectedVersion'))
        d = self._clean(s.validated_data)
        if (d['vendor'].pk, d['item'].pk, d['uom'].pk, d['valid_from']) != (o.vendor_id, o.item_id, o.uom_id, o.valid_from):
            supersede(request.user.org, d['vendor'], d['item'], d['uom'], d['valid_from'], request.user, exclude=o.pk)
        changes = {}
        for f, val in d.items():
            old = getattr(o, f)
            if old != val:
                changes[f] = [str(old) if old is not None else None, str(val) if val is not None else None]
                setattr(o, f, val)
        if not changes: return Response(self.out(o, full=True))
        o.version += 1; o.updated_by = request.user
        o.save()
        audit('vendor_price.edit', o, actor=request.user, org_id=o.org_id, object_type='procurement.vendorprice', object_id=str(o.pk), data=changes)
        return Response(self.out(self._get(o.pk), full=True))

    def _state(self, request, pk, active):
        self.need('deactivate')
        o = self._get(pk, lock=True)
        check_version(o, request.data.get('expectedVersion'))
        reason = (request.data.get('reason') or '').strip()
        if not active and not reason: raise DomainError('Write why the price is deactivated', field_errors={'reason': ['Required']})
        if o.is_active == active: return Response(self.out(o, full=True))
        o.is_active = active; o.version += 1; o.updated_by = request.user
        o.save(update_fields=['is_active', 'version', 'updated_by', 'updated_at'])
        audit('vendor_price.reactivate' if active else 'vendor_price.deactivate', o, actor=request.user, org_id=o.org_id,
              object_type='procurement.vendorprice', object_id=str(o.pk), reason=reason[:300])
        return Response(self.out(o, full=True))

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def deactivate(self, request, pk=None): return self._state(request, pk, False)

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def reactivate(self, request, pk=None): return self._state(request, pk, True)

    @transaction.atomic
    def destroy(self, request, pk=None):
        self.need('delete')
        o = self._get(pk)
        audit('vendor_price.delete', None, actor=request.user, org_id=o.org_id, object_type='procurement.vendorprice', object_id=str(o.pk),
              data={'vendor': o.vendor.legal_name, 'item': o.item.code, 'rate': str(o.rate)})
        o.delete()
        return Response(status=204)
