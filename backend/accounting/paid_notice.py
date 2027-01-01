"""Vendor payment paid → mail to the vendor (amount, date, mode, UTR + the payment screenshot attached) and the purchaser told in-app.
Client 2026-12-31. Sent once per payment (audit vendor_payment.vendor_mailed); the purchaser notification is de-duplicated by key."""
import logging

from django.core.files.storage import default_storage
from django.db import transaction

log = logging.getLogger(__name__)


def proofs(p):
    from files.models import FileObject
    return list(FileObject.objects.filter(owner_type=p._meta.label_lower, owner_id=p.pk, status='complete', is_removed=False).order_by('-created_at')[:3])


def _purchaser(p):
    po = p.source_po
    if not po:
        return
    from notify.services import _add
    users = {u for u in (po.created_by, po.payment_requested_by) if u} | {a.requested_by for a in po.advances.filter(payment=p).select_related("requested_by") if a.requested_by_id}
    ref = p.clearing_ref if p.clearing_ref != p.document_no else 'screenshot attached'
    for u in users:
        _add(u, f'vpaid:{p.pk}:{u.pk}', 'alert', f'Payment done · {po.document_no}',
             f'{p.vendor.legal_name} paid ₹{p.amount:,.2f} on {p.cleared_on or p.pay_date:%d %b %Y} · {p.mode} · {ref}', f'/procurement/purchase-orders/{po.pk}')


def send(payment_id):
    from core.models import AuditEvent
    from core.services import audit
    from notify.services import mailable_address, send_branded
    from procurement.quote_links import recipients
    from .models import VendorPayment
    with transaction.atomic():
        p = VendorPayment.objects.select_for_update().filter(pk=payment_id).first()
        if not p or p.status != 'paid':
            return {'sent': False, 'reason': 'not paid'}
        p = VendorPayment.objects.select_related('vendor', 'source_po', 'source_po__created_by', 'source_po__payment_requested_by').get(pk=p.pk)
        try:
            _purchaser(p)
        except Exception as exc:  # never block the vendor mail
            log.warning('purchaser notice failed for %s: %s', p.pk, exc)
        if AuditEvent.objects.filter(object_type=p._meta.label_lower, object_id=str(p.pk), action='vendor_payment.vendor_mailed').exists():
            return {'sent': False, 'reason': 'already mailed'}
        to = [(e, n) for e, n in recipients(p.vendor) if mailable_address(e)]
        if not to:
            audit('vendor_payment.vendor_mailed', p, actor=None, reason='no vendor email', data={'to': []})
            return {'sent': False, 'reason': 'No vendor email'}
        files = []
        for f in proofs(p):
            try:
                with default_storage.open(f.storage_key, 'rb') as fh:
                    files.append((f.filename, fh.read(), f.content_type))
            except Exception as exc:
                log.warning('proof read failed %s: %s', f.pk, exc)
        po = p.source_po
        ref = p.clearing_ref if p.clearing_ref and p.clearing_ref != p.document_no else ''
        on = p.cleared_on or p.pay_date
        rows = [('Amount paid', f'₹{p.amount:,.2f}', '', 'system'), ('Payment date', f'{on:%d %b %Y}', '', 'system'), ('Mode', p.mode, '', 'system')]
        if ref: rows.append(('UTR / reference', ref, '', 'system'))
        if po: rows.append(('Purchase order', po.document_no, '', 'system'))
        if files: rows.append(('Payment proof', 'Screenshot attached to this mail', '', 'system'))
        try:
            for e, n in to:
                send_branded(e, n or p.vendor.legal_name, f'[BridgeLink] Payment done · ₹{p.amount:,.2f}' + (f' · {po.document_no}' if po else ''),
                             f'We have paid ₹{p.amount:,.2f} to {p.vendor.legal_name}' + (f' against purchase order {po.document_no}' if po else '') + '. Details below.',
                             rows, 'Please check your bank account and reply to this mail if the amount is not credited.', eyebrow='Payment confirmation',
                             heading=f'₹{p.amount:,.2f} paid', stats=[{'label': 'Amount', 'value': f'₹{p.amount:,.2f}'}, {'label': 'Date', 'value': f'{on:%d %b %Y}'}] + ([{'label': 'UTR', 'value': ref}] if ref else []),
                             cta=None, attachments=files)
        except Exception as exc:
            log.warning('payment mail failed for %s: %s', p.pk, exc)
            return {'sent': False, 'reason': 'Mail server error'}
        audit('vendor_payment.vendor_mailed', p, actor=None, data={'to': [e for e, _ in to], 'attachments': len(files)})
        return {'sent': True, 'sentTo': [e for e, _ in to]}


def queue(payment_id, delay=90):
    """After commit; the delay lets the screenshot finish uploading. The form also calls it right after the upload (sent once)."""
    from .tasks import payment_paid_notice

    def go():
        try:
            payment_paid_notice.apply_async(args=[str(payment_id)], countdown=delay)
        except Exception as exc:
            log.warning('paid notice queue failed, sending inline: %s', exc)
            send(str(payment_id))
    transaction.on_commit(go)
