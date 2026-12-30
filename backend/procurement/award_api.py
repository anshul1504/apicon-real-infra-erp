"""PR-04 Quotation Comparison & award API."""
from decimal import Decimal
from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.api.scoped import ScopedViewSetMixin
from core.models import AuditEvent
from core.services import Forbidden
from workflow import engine

from . import awards as svc
from . import rfqs as rfq_svc
from .models import Award, QuotationLine, Rfq
from .rfq_api import _q


class AwardLineIn(serializers.Serializer):
    """quoteLineId is the quotation line id, or "<id>:alt<n>" for the vendor's n-th alternative offer."""
    quoteLineId = serializers.CharField(max_length=60)

    def validate(self, d):
        raw = d.pop("quoteLineId")
        pk, _, alt = raw.partition(":alt")
        ql = QuotationLine.objects.select_related("quotation", "rfq_line").filter(pk=pk).first() if len(pk) == 36 else None
        if not ql or (alt and not alt.isdigit()):
            raise serializers.ValidationError({"quoteLineId": ["Unknown offer"]})
        d["quote_line"], d["alt_index"] = ql, (int(alt) if alt else None)
        return d
    qty = serializers.DecimalField(max_digits=18, decimal_places=3)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class AwardIn(serializers.Serializer):
    justification = serializers.CharField(required=False, allow_blank=True, max_length=2000)
    expectedVersion = serializers.IntegerField(required=False)
    lines = AwardLineIn(many=True)


class TransitionIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["submit", "approve", "return", "reject", "cancel"])
    expectedVersion = serializers.IntegerField()
    note = serializers.CharField(required=False, allow_blank=True, max_length=1000)


def award_row(a, view):
    lines = [{"id": str(l.pk), "rfqLineId": str(l.rfq_line_id), "lineNo": l.rfq_line.line_no, "item": l.rfq_line.item.name,
              "uom": l.rfq_line.uom.code, "quoteLineId": str(l.quote_line_id) + (f":alt{l.alt_index}" if l.alt_index is not None else ""),
              "altIndex": l.alt_index, "offered": l.offered, "quoteRevision": l.quote_line.quotation.revision,
              "vendor": {"id": str(l.vendor_id), "name": l.vendor.legal_name}, "qty": _q(l.qty), "rate": _q(l.rate),
              "taxPct": _q(l.tax_pct), "freight": _q(l.freight), "landed": _q(l.landed), "rank": l.rank, "reason": l.reason,
              "offeredItem": l.quote_line.offered_item, "orderedQty": _q(l.ordered_qty)} for l in a.lines.all()]
    vendors = {}
    for l in a.lines.all():
        v = vendors.setdefault(l.vendor_id, {"id": str(l.vendor_id), "name": l.vendor.legal_name, "total": 0, "lines": 0})
        v["total"] += float(l.landed)
        v["lines"] += 1
    return {"id": str(a.pk), "documentNo": a.document_no, "status": a.status, "version": a.version, "total": _q(a.total),
            "justification": a.justification, "vendorPick": a.vendor_pick, "rfq": {"id": str(a.rfq_id), "documentNo": a.rfq.document_no, "title": a.rfq.title},
            "project": {"id": str(a.project_id), "code": a.project.code, "name": a.project.name},
            "createdBy": a.created_by.get_full_name() or a.created_by.username, "createdAt": a.created_at.isoformat(),
            "lines": lines, "vendors": list(vendors.values()),
            "permittedActions": svc.permitted_transitions(view.request.user, a, view.authz)}


AWARD_PREFETCH = ("lines__rfq_line__item", "lines__rfq_line__uom", "lines__vendor", "lines__quote_line__quotation")


def offer_row(o):
    row = _offer_row(o)
    if o.get("alt") is not None:  # vendor alternative: its own rate / GST, no freight, not ranked
        a = o["altData"]
        row.update({"quoteLineId": f"{o['line'].pk}:alt{o['alt']}", "altIndex": o["alt"], "rate": _q(o["altRate"]),
                    "unitRateInr": _q(o["altRate"].quantize(svc.CENT)), "taxPct": _q(o["altTax"]), "quoteUom": None, "uomFactor": "1",
                    "leadTimeDays": a.get("leadTimeDays", o["line"].lead_time_days), "offeredItem": a.get("description", ""),
                    "offeredSpec": " · ".join(str(x) for x in (a.get("make"), a.get("model"), a.get("spec")) if x),
                    "offeredGrade": "", "offeredDetails": {}, "alternatives": [], "remarks": a.get("remarks", ""), "rank": None})
    else:
        row["altIndex"] = None
    return row


def _offer_row(o):
    ql, q = o["line"], o["quote"]
    return {"quoteId": str(q.pk), "quoteLineId": str(ql.pk), "vendor": {"id": str(q.vendor_id), "name": q.vendor.legal_name},
            "revision": q.revision, "via": q.via, "isLate": q.is_late, "currency": q.currency, "fxRate": _q(q.fx_rate),
            "rate": _q(ql.rate), "quoteUom": ql.quote_uom.code if ql.quote_uom_id else None, "uomFactor": _q(ql.uom_factor),
            "unitRateInr": _q(ql.unit_rate_inr.quantize(svc.CENT)), "taxPct": _q(ql.tax_pct), "base": _q(o["base"]),
            "tax": _q(o["tax"]), "freight": _q(o["freight"]), "landed": _q(o["landed"]), "unitLanded": _q(o["unit"].quantize(svc.CENT)),
            "leadTimeDays": ql.lead_time_days, "offeredItem": ql.offered_item, "offeredSpec": ql.offered_spec, "offeredGrade": ql.offered_grade,
            "offeredDetails": ql.offered_details or {}, "alternatives": (ql.alternatives or [])[1:] if ql.instead else (ql.alternatives or []),
            "instead": ql.instead, "remarks": ql.remarks, "rank": o["rank"],
            "eligible": o["eligible"], "expired": o["expired"], "substitute": o["substitute"],
            "validityDays": q.validity_days, "paymentTerms": q.payment_terms, "deliveryTerms": q.delivery_terms}


class AwardViewSet(ScopedViewSetMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    resource = "award"

    def base(self):
        return Award.objects.select_related("rfq", "project", "created_by").prefetch_related(*AWARD_PREFETCH)

    def get_queryset(self):
        qs = self.scope_filter(self.base())
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    def list(self, request):
        return Response({"items": [award_row(a, self) for a in self.get_queryset()[:200]]})

    def _get(self, pk):
        return self.get_object_or_404(self.base(), pk)

    def retrieve(self, request, pk=None):
        return Response(award_row(self._get(pk), self))

    @extend_schema(request=TransitionIn)
    @action(detail=True, methods=["post"])
    def transitions(self, request, pk=None):
        a = self._get(pk)
        s = TransitionIn(data=request.data)
        s.is_valid(raise_exception=True)
        act = s.validated_data["action"]
        if act in ("submit", "cancel") and not self.authz.can(a.RESOURCE, "submit", a).allowed:
            raise Forbidden("Not allowed")
        svc.transition(request.user, a, act, s.validated_data["expectedVersion"], s.validated_data.get("note", ""), authz=self.authz)
        return Response(award_row(self._get(pk), self))

    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        a = self._get(pk)
        events = AuditEvent.objects.filter(object_type=a._meta.label_lower, object_id=str(a.pk)).order_by("at")
        return Response({"approvals": engine.history(a), "audit": [
            {"at": e.at, "action": e.action, "actor": (e.actor.get_full_name() or e.actor.username) if e.actor else None,
             "role": e.effective_role, "reason": e.reason} for e in events]})


class RfqComparison(ScopedViewSetMixin, viewsets.GenericViewSet):
    """GET /rfqs/{id}/comparison and POST /rfqs/{id}/award."""
    resource = "rfq"

    def _rfq(self, pk):
        r = self.get_object_or_404(Rfq.objects.select_related("project").prefetch_related(
            "lines__item", "lines__uom", "quotations__vendor", "quotations__lines__rfq_line", "quotations__lines__quote_uom",
            "quotations__lines__quotation", "invites__lines"), pk)
        return r

    @extend_schema(responses=serializers.DictField())
    def comparison(self, request, pk=None):
        r = self._rfq(pk)
        if rfq_svc.sealed(r):
            raise Forbidden("Bids are sealed until authorised opening", code="SEALED_UNTIL_DEADLINE")
        cmp = svc.comparison(r)
        pick = request.query_params.get("award")
        a0 = (r.awards.filter(pk=pick, vendor_pick=True).first() if pick and len(pick) == 36 else None) or svc.live_award(r)
        held = svc.taken(r, exclude=a0)  # already ordered through 'Create PO' from a vendor's bid
        lines = [{"id": str(ln.pk), "ordered": _q(held.get(ln.pk, Decimal("0"))), "lineNo": ln.line_no, "item": {"code": ln.item.code, "name": ln.item.name}, "uom": ln.uom.code,
                  "qty": _q(ln.qty), "spec": ln.spec, "offers": [offer_row(o) for o in e["offers"]],
                  "missing": [v.legal_name for v in e["missing"]], "asked": e["asked"]} for ln, e in ((x["line"], x) for x in cmp.values())]
        summary = {}
        for e in cmp.values():
            for o in e["offers"]:
                if o.get("alt") is not None:
                    continue
                q = o["quote"]
                v = summary.setdefault(q.vendor_id, {"vendor": {"id": str(q.vendor_id), "name": q.vendor.legal_name}, "quoted": 0, "l1": 0,
                                                     "landed": Decimal("0"), "leadMax": 0, "paymentTerms": q.payment_terms,
                                                     "deliveryTerms": q.delivery_terms, "validityDays": q.validity_days,
                                                     "eligible": o["eligible"], "expired": o["expired"], "revision": q.revision})
                v["quoted"] += 1
                v["l1"] += 1 if o["rank"] == 1 else 0
                v["landed"] += o["landed"]
                v["leadMax"] = max(v["leadMax"], o["line"].lead_time_days or 0)
        asked = {inv.vendor_id: (len(inv.lines.all()) or len(lines)) for inv in r.invites.all()}
        vendors = sorted(({**v, "asked": asked.get(k, len(lines)), "landed": _q(svc.money(v["landed"]))} for k, v in summary.items()),
                         key=lambda v: (-v["l1"], -v["quoted"], Decimal(v["landed"])))
        a = a0
        if a and a.vendor_pick:  # viewing one vendor's 'Create PO' award: only its items
            mine = set(a.lines.values_list("rfq_line_id", flat=True))
            lines = [l for l in lines if l["id"] in {str(x) for x in mine}]
        a = Award.objects.select_related("rfq", "project", "created_by").prefetch_related(*AWARD_PREFETCH).get(pk=a.pk) if a else None
        aview = _AwardCtx(self)
        can_award = (r.status == Rfq.Status.OPENED and aview.authz.check("award", "create_draft", entity_id=r.entity_id,
                                                                          project_id=r.project_id).allowed)
        return Response({"lines": lines, "vendors": vendors, "award": award_row(a, aview) if a else None, "canAward": can_award and not
                         (a and a.status not in svc.EDITABLE)})

    @extend_schema(request=AwardIn)
    def award(self, request, pk=None):
        r = self._rfq(pk)
        if not self.authz.check("award", "create_draft", entity_id=r.entity_id, project_id=r.project_id).allowed:
            raise Forbidden("You are not allowed to prepare awards")
        s = AwardIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if any(l["quote_line"].quotation.rfq_id != r.pk for l in d["lines"]):
            raise Http404
        a = svc.save(request.user, r, lines=d["lines"], justification=d.get("justification", ""),
                     expected_version=d.get("expectedVersion"))
        a = Award.objects.select_related("rfq", "project", "created_by").prefetch_related(*AWARD_PREFETCH).get(pk=a.pk)
        return Response(award_row(a, _AwardCtx(self)))


class VendorPoIn(serializers.Serializer):
    vendorId = serializers.UUIDField()
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)
    lines = AwardLineIn(many=True)


class RfqVendorPo(RfqComparison):
    """POST /rfqs/{id}/vendor-po — 'Create PO' from one vendor's bid: award only the chosen items to that vendor,
    submit it, approve it when the user holds award approval; the buyer then raises that vendor's PO."""

    @extend_schema(request=VendorPoIn)
    def create(self, request, pk=None):
        r = self._rfq(pk)
        if not self.authz.check("award", "create_draft", entity_id=r.entity_id, project_id=r.project_id).allowed:
            raise Forbidden("You are not allowed to prepare awards")
        s = VendorPoIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if any(l["quote_line"].quotation.rfq_id != r.pk for l in d["lines"]):
            raise Http404
        a = svc.vendor_pick(request.user, r, d["vendorId"], d["lines"], d.get("reason", ""))
        a = svc.transition(request.user, a, "submit", a.version, authz=self.authz)
        a.refresh_from_db()
        if "approve" in svc.permitted_transitions(request.user, a, self.authz):
            from django.db import transaction as tx
            try:
                with tx.atomic():
                    a = svc.transition(request.user, a, "approve", a.version, note="Approved with Create PO from vendor bid", authz=self.authz)
            except Exception:
                pass
        a.refresh_from_db()
        return Response({"awardId": str(a.pk), "status": a.status, "documentNo": a.document_no, "vendorId": str(d["vendorId"])}, status=201)


class _AwardCtx:
    """Lets award_row compute permitted actions from an RFQ view (same request/authz)."""

    def __init__(self, view):
        self.request, self.authz = view.request, view.authz
