from celery import shared_task


@shared_task(name="procurement.send_quote_links")
def send_quote_links(rfq_id, invite_ids=None, reason="invite"):
    from .models import Rfq
    from . import quote_links
    rfq = Rfq.objects.filter(pk=rfq_id).first()
    if not rfq:
        return []
    invites = rfq.invites.select_related("vendor")
    if invite_ids:
        invites = invites.filter(pk__in=invite_ids)
    return quote_links.send(rfq, list(invites), reason=reason)


@shared_task(name="procurement.send_po_link")
def send_po_link(po_id, actor_id=None):
    from iam.models import User
    from .models import PurchaseOrder
    from . import po_links
    po = PurchaseOrder.objects.filter(pk=po_id).first()
    if not po or po.status not in ("released", "amending"):
        return {}
    return po_links.send(po, User.objects.filter(pk=actor_id).first() if actor_id else None)
