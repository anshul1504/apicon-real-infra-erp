"""What the approver sees beside each request line: stock on hand by store / site, the same kind of machines in the
plant register and where they are, and the last purchases of the item (date, vendor, rate)."""
import re
from decimal import Decimal

from django.db.models import Sum

from .models import PurchaseOrderLine, StockEvent

GENERIC = {"machine", "machines", "set", "with", "for", "and", "the", "type", "unit", "new", "heavy", "duty", "mm", "kg"}


def _q(v):
    return f"{Decimal(v).normalize():f}"


def stock(item, entity_id):
    rows = (StockEvent.objects.filter(lot__item=item, lot__entity_id=entity_id, condition="accepted").exclude(lot__ownership="client")
            .values("lot__bin__warehouse__name", "lot__bin__warehouse__project__code", "lot__bin__warehouse__site__name", "lot__uom__code")
            .annotate(q=Sum("qty")))
    out = [{"store": r["lot__bin__warehouse__name"], "project": r["lot__bin__warehouse__project__code"] or "",
            "site": r["lot__bin__warehouse__site__name"] or "", "qty": _q(r["q"]), "uom": r["lot__uom__code"]} for r in rows if r["q"] and r["q"] > 0]
    return sorted(out, key=lambda x: -Decimal(x["qty"]))


def machines(item, entity_id):
    """Plant register machines named like the requested machine: those sharing the most words of the item name (2+)."""
    from django.db.models import Q
    from plant.models import Machine
    words = [w for w in re.findall(r"[a-z]{3,}", item.name.lower()) if w not in GENERIC][:5]
    if not words:
        return []
    any_q = Q()
    for w in words:
        any_q |= Q(name__icontains=w)
    qs = (Machine.objects.filter(any_q, entity_id=entity_id, retired_at__isnull=True).exclude(status__in=["cancelled", "rejected", "retired"])
          .select_related("project", "site").order_by("name")[:200])
    scored = [(sum(w in m.name.lower() for w in words), m) for m in qs]
    best = max((n for n, _ in scored), default=0)
    if best < min(2, len(words)):
        return []
    return [{"code": m.code, "name": m.name, "make": " ".join(x for x in (m.make, m.model_no) if x), "ownership": m.ownership,
             "availability": m.availability, "project": m.project.code if m.project_id else "", "site": m.site.name if m.site_id else ""}
            for n, m in scored if n == best][:15]


def last_purchases(item, entity_id, n=3):
    rows = (PurchaseOrderLine.objects.filter(item=item, po__entity_id=entity_id, po__revisions__isnull=False)
            .exclude(po__status="cancelled").select_related("po__vendor", "po__project", "uom").distinct().order_by("-po__created_at")[:n])
    return [{"date": l.po.created_at.date().isoformat(), "vendor": l.po.vendor.legal_name, "rate": _q(l.rate.quantize(Decimal("0.01"))),
             "taxPct": _q(l.tax_pct), "qty": _q(l.qty), "uom": l.uom.code, "poNo": l.po.document_no, "poId": str(l.po_id),
             "project": l.po.project.code if l.po.project_id else ""} for l in rows]


MACHINE_RE = re.compile(r"machin|bar bend|bar cut|bender|cutter|dg set|genset|generator|crane|hydra|excavator|jcb|compressor|pump|"
                        r"mixer|vibrator|roller|winch|\brig\b|welding|grinder|drill|hoist|loader|dumper|tipper|batching|paver", re.I)


def is_machine_line(ln):
    return bool(MACHINE_RE.search(ln.item.name or "")) or "capacity" in (ln.spec or "").lower()


def insights(mr):
    out = {}
    for ln in mr.lines.select_related("item", "uom"):
        if ln.item_id in out:
            continue
        machine = is_machine_line(ln)
        out[ln.item_id] = {"stock": stock(ln.item, mr.entity_id), "machines": machines(ln.item, mr.entity_id) if machine else [],
                           "lastPurchases": last_purchases(ln.item, mr.entity_id), "isMachine": machine}
    return {str(ln.pk): out[ln.item_id] for ln in mr.lines.all()}
