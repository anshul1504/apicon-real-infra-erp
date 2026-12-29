"""Vendor quote links (PR-03 extension): an invited vendor receives a signed link by email and submits its sealed
quotation without a portal login. The link carries only the invite id and a per-invite nonce; it is accepted only
while the RFQ takes bids (same rules as the portal via rfqs.submit_quote), and rotating the nonce revokes it.
Links never expose other vendors, rates before opening, or any other ERP data."""
import logging
import secrets

from django.conf import settings
from django.core import signing
from django.utils import timezone

from core.services import audit

from .models import Rfq, RfqInvite

log = logging.getLogger(__name__)
SALT = "bridgelink.rfq-quote-link"


def _nonce(invite, rotate=False):
    if rotate or not invite.link_nonce:
        invite.link_nonce = secrets.token_hex(16)
        invite.save(update_fields=["link_nonce"])
    return invite.link_nonce


def token_for(invite, rotate=False):
    return signing.dumps({"i": str(invite.pk), "n": _nonce(invite, rotate)}, salt=SALT, compress=True)


def short_code(invite, rotate=False):
    """Short link code (10 chars, ~60 bits random) — replaces the long signed token in new links; rotate resets it."""
    if rotate or not invite.link_code:
        _nonce(invite, rotate)
        while True:
            code = secrets.token_urlsafe(8)[:10]
            if not RfqInvite.objects.filter(link_code=code).exists():
                break
        invite.link_code = code
        invite.save(update_fields=["link_code"])
    return invite.link_code


def url_for(invite, rotate=False):
    return f"{settings.WEB_APP_URL.rstrip('/')}/quote/{short_code(invite, rotate)}"


def resolve(token):
    """Token → invite (with rfq, vendor) or None. Signature, nonce and org are all checked; no expiry beyond the RFQ's own state."""
    if token and ":" not in token and len(token) <= 16:  # short code
        return RfqInvite.objects.select_related("rfq", "rfq__project", "rfq__entity", "vendor").filter(link_code=token).first()
    try:
        data = signing.loads(token, salt=SALT)
    except signing.BadSignature:
        return None
    inv = RfqInvite.objects.select_related("rfq", "rfq__project", "rfq__entity", "vendor").filter(pk=data.get("i")).first()
    if not inv or not inv.link_nonce or not secrets.compare_digest(inv.link_nonce, str(data.get("n", ""))):
        return None
    return inv


def recipients(vendor):
    """Primary contact first, then other contacts with an email (max 3)."""
    seen, out = set(), []
    for c in vendor.contacts.all():
        e = (c.email or "").strip().lower()
        if e and e not in seen:
            seen.add(e)
            out.append((e, c.name))
    return out[:3]


def send(rfq, invites=None, *, actor=None, rotate=False, reason="invite"):
    """Email the quote link to each invite's vendor contacts. Returns [{vendorId, vendor, sentTo, sent, reason}].
    Demo / reserved domains are never mailed (same guard as staff notifications)."""
    from notify.services import mailable_address, send_branded
    if rfq.status not in (Rfq.Status.PUBLISHED,):
        return []
    rows = []
    for inv in (invites if invites is not None else rfq.invites.select_related("vendor")):
        if inv.status == RfqInvite.Status.DECLINED and reason != "manual":
            continue
        to = [(e, n) for e, n in recipients(inv.vendor) if mailable_address(e)]
        res = {"vendorId": str(inv.vendor_id), "vendor": inv.vendor.legal_name, "sentTo": [e for e, _ in to], "sent": False, "reason": ""}
        if not recipients(inv.vendor):
            res["reason"] = "No contact email on the vendor"
        elif not to:
            res["reason"] = "Contact email is a test/demo address — not mailed"
        else:
            url = url_for(inv, rotate)
            subject = (f"[BridgeLink] Amended RFQ {rfq.document_no} — please review your quotation" if reason == "amend"
                       else f"[BridgeLink] Request for quotation {rfq.document_no} · {rfq.title}")
            intro = ("The RFQ below was amended. Please review and, if needed, submit a revised quotation." if reason == "amend" else
                     f"Apicon Real Infra invites {inv.vendor.legal_name} to quote for the items below. Submit your sealed quotation "
                     f"online before the deadline — no login is needed. You can revise it until the deadline.")
            from notify.services import ist
            deadline = ist(rfq.bid_deadline).strftime("%d %b %Y, %I:%M %p IST")
            lines = [(f"{l.item.name}", f"{l.qty.normalize():f} {l.uom.code}" + (f" · {l.spec}" if l.spec else ""), "", "system")
                     for l in rfq.lines.select_related("item", "uom")]
            stats = [{"label": "RFQ", "value": rfq.document_no}, {"label": "Items", "value": str(len(lines))}, {"label": "Deadline", "value": deadline}]
            try:
                for e, n in to:
                    send_branded(e, n or inv.vendor.legal_name, subject, intro, lines,
                                 "This link is personal to your company. Do not forward it. Quotations stay sealed until the bid opening.",
                                 eyebrow="Request for quotation", heading=rfq.title, stats=stats, cta=("Submit quotation", url))
                inv.link_sent_at, inv.link_sent_to = timezone.now(), ", ".join(e for e, _ in to)[:500]
                inv.save(update_fields=["link_sent_at", "link_sent_to"])
                res["sent"] = True
            except Exception as exc:  # SMTP down: report, never break the RFQ action
                log.warning("quote link mail failed for %s: %s", inv.pk, exc)
                res["reason"] = "Mail server error — try Resend later"
        rows.append(res)
    audit("rfq.quote_links_sent", rfq, actor=actor, data={"reason": reason, "rotate": rotate,
                                                         "sent": [r["vendorId"] for r in rows if r["sent"]],
                                                         "skipped": [r["vendorId"] for r in rows if not r["sent"]]})
    return rows


def queue(rfq_id, invite_ids=None, reason="invite"):
    """After commit: send in the worker (SMTP must never slow or roll back the buyer's action)."""
    from django.db import transaction
    from .tasks import send_quote_links

    def go():
        try:
            send_quote_links.delay(str(rfq_id), [str(i) for i in invite_ids] if invite_ids else None, reason)
        except Exception as exc:  # broker down → send inline
            log.warning("quote link queue failed, sending inline: %s", exc)
            send_quote_links(str(rfq_id), [str(i) for i in invite_ids] if invite_ids else None, reason)
    transaction.on_commit(go)
