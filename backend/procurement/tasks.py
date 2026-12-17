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
