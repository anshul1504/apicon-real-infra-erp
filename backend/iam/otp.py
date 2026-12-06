"""Email OTP service: generation, hashing, delivery, verification, rate limits."""
import hashlib
import hmac
import secrets
from datetime import timedelta
from email.mime.image import MIMEImage
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from core.services import DomainError

from .models import OtpChallenge

OTP_TTL_MIN = 10
RESEND_COOLDOWN_S = 30
MAX_RESENDS = 5
MAX_PER_EMAIL_PER_HOUR = 10


def _hash(challenge_id, code):
    return hmac.new(settings.SECRET_KEY.encode(), f"{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


def mask_email(email):
    name, _, domain = email.partition("@")
    shown = name[:2] if len(name) > 2 else name[:1]
    return f"{shown}{'•' * max(len(name) - len(shown), 3)}@{domain}"


def rate_limit(key, limit, window_s):
    """Fixed-window counter in cache. Raises 429 when exceeded."""
    k = f"rl:{key}"
    cache.add(k, 0, window_s)
    n = cache.incr(k)
    if n > limit:
        raise DomainError("Too many attempts. Please wait and try again.", code="THROTTLED", status=429)


LOGO_PATH = Path(__file__).resolve().parent / "assets" / "logo.png"

COPY = {
    "suspicious": {"subject": "Confirm your BridgeLink sign-in", "eyebrow": "Security check",
                   "heading": "Was this you?",
                   "intro": "We noticed a sign-in to your BridgeLink account that needs confirmation. "
                            "If this was you, enter the code below to continue."},
    "login": {"subject": "Your BridgeLink verification code", "eyebrow": "Sign-in verification",
              "heading": "Confirm it's you",
              "intro": "Use the code below to finish signing in to BridgeLink."},
    "reset": {"subject": "Reset your BridgeLink password", "eyebrow": "Password reset",
              "heading": "Reset your password",
              "intro": "Use the code below to reset your BridgeLink password."},
}


def _send(ch: OtpChallenge, code, request):
    c = COPY["suspicious" if ch.reason else ch.purpose]
    name = (ch.user.first_name or ch.user.get_full_name() or ch.user.username) if ch.user else "there"
    ctx = {**c, "name": name, "code": code, "minutes": OTP_TTL_MIN, "ip": ch.ip or "unknown",
           "preheader": f"{code} is your BridgeLink code. It expires in {OTP_TTL_MIN} minutes.",
           "when": timezone.now().astimezone(ZoneInfo(settings.DISPLAY_TIME_ZONE)).strftime("%d %b %Y, %I:%M %p")}
    text = (f"Hello {name},\n\n{c['intro']}\n\nCode: {code}\n\nValid for {OTP_TTL_MIN} minutes, single use. "
            "If you didn't request this, ignore this email. Never share this code.\n\n— BridgeLink · Apicon Real Infra")
    msg = EmailMultiAlternatives(f"{code} is your BridgeLink code" if ch.purpose == "login" else c["subject"],
                                 text, settings.DEFAULT_FROM_EMAIL, [ch.email])
    msg.mixed_subtype = "related"
    msg.attach_alternative(render_to_string("iam/otp_email.html", ctx), "text/html")
    with open(LOGO_PATH, "rb") as fh:
        img = MIMEImage(fh.read(), "png")
    img.add_header("Content-ID", "<apicon-logo>")
    img.add_header("Content-Disposition", "inline", filename="apicon-logo.png")
    msg.attach(img)
    msg.send(fail_silently=False)


def client_ip(request):
    return (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR"))


@transaction.atomic
def issue(user, email, purpose, request, *, device_hash="", reason=""):
    rate_limit(f"otp-email:{email.lower()}", MAX_PER_EMAIL_PER_HOUR, 3600)
    # Only one live challenge per user+purpose
    OtpChallenge.objects.filter(email__iexact=email, purpose=purpose, consumed_at__isnull=True).update(
        consumed_at=timezone.now())
    now = timezone.now()
    ch = OtpChallenge(user=user, email=email, purpose=purpose, expires_at=now + timedelta(minutes=OTP_TTL_MIN),
                      last_sent_at=now, ip=client_ip(request), user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
                      code_hash="", device_hash=device_hash, reason=reason)
    code = f"{secrets.randbelow(1_000_000):06d}"
    ch.code_hash = _hash(ch.id, code)
    ch.save()
    if user:  # decoy challenges for unknown emails never send mail (no account enumeration)
        _send(ch, code, request)
    return ch


@transaction.atomic
def resend(challenge_id, request):
    ch = OtpChallenge.objects.select_for_update().filter(pk=challenge_id).first()
    if not ch or ch.consumed_at or ch.verified_at:
        raise DomainError("This verification session has ended. Please start again.", code="OTP_SESSION_ENDED", status=410)
    wait = RESEND_COOLDOWN_S - (timezone.now() - ch.last_sent_at).total_seconds()
    if wait > 0:
        raise DomainError(f"Please wait {int(wait) + 1}s before requesting a new code.", code="RESEND_COOLDOWN", status=429)
    if ch.resend_count >= MAX_RESENDS:
        raise DomainError("Resend limit reached. Please start again.", code="RESEND_LIMIT", status=429)
    code = f"{secrets.randbelow(1_000_000):06d}"
    ch.code_hash = _hash(ch.id, code)
    ch.resend_count += 1
    ch.attempts = 0
    ch.last_sent_at = timezone.now()
    ch.expires_at = ch.last_sent_at + timedelta(minutes=OTP_TTL_MIN)
    ch.save()
    if ch.user:
        _send(ch, code, request)
    return ch


def verify(challenge_id, code, purpose):
    """Counters are committed before any error is raised, so failed attempts are never rolled back."""
    error = None
    with transaction.atomic():
        ch = OtpChallenge.objects.select_for_update().filter(pk=challenge_id, purpose=purpose).first()
        if not ch or ch.consumed_at:
            error = DomainError("This verification session has ended. Please start again.",
                                code="OTP_SESSION_ENDED", status=410)
        elif ch.expires_at < timezone.now():
            error = DomainError("The code has expired. Request a new one.", code="OTP_EXPIRED",
                                field_errors={"code": ["expired"]})
        elif ch.attempts >= ch.max_attempts:
            ch.consumed_at = timezone.now()
            ch.save(update_fields=["consumed_at"])
            error = DomainError("Too many wrong attempts. Please start again.", code="OTP_LOCKED", status=429)
        else:
            ch.attempts += 1
            ok = ch.user_id and hmac.compare_digest(ch.code_hash, _hash(ch.id, str(code).strip()))
            if not ok:
                ch.save(update_fields=["attempts"])
                left = ch.max_attempts - ch.attempts
                error = DomainError(f"Incorrect code. {left} attempt{'s' if left != 1 else ''} left.",
                                    code="OTP_INVALID", field_errors={"code": ["invalid"]})
            else:
                ch.verified_at = timezone.now()
                if purpose == OtpChallenge.Purpose.LOGIN:
                    ch.consumed_at = ch.verified_at
                ch.save()
    if error:
        raise error
    return ch
