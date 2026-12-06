"""Sign-in risk: decides when a password sign-in must be confirmed with an email OTP."""
import hashlib
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from .models import TrustedDevice

TRUST_DAYS = 30
FAIL_WINDOW_S = 15 * 60
FAIL_THRESHOLD = 3

REASONS = {
    "privileged": "Your account requires email verification for each sign-in.",
    "new_device": "We don't recognise this device or browser.",
    "failed_attempts": "There were recent failed sign-in attempts on your account.",
    "device_expired": "It's been a while since you signed in on this device.",
    "no_device": "We couldn't identify this device.",
}


def device_hash(device_id: str) -> str:
    return hashlib.sha256(f"bl-device:{device_id}".encode()).hexdigest() if device_id else ""


def record_failure(user):
    k = f"pwfail:{user.pk}"
    cache.add(k, 0, FAIL_WINDOW_S)
    cache.incr(k)


def clear_failures(user):
    cache.delete(f"pwfail:{user.pk}")


def assess(user, device_id: str) -> str | None:
    """Return a reason code when OTP is required, else None."""
    from .models import RoleAssignment
    if user.mfa_required or user.assignments.filter(RoleAssignment.active_q(), role__is_privileged=True).exists():
        return "privileged"
    if (cache.get(f"pwfail:{user.pk}") or 0) >= FAIL_THRESHOLD:
        return "failed_attempts"
    h = device_hash(device_id)
    if not h:
        return "no_device"
    d = TrustedDevice.objects.filter(user=user, device_hash=h).first()
    if not d:
        return "new_device"
    if d.expires_at < timezone.now():
        return "device_expired"
    return None


def trust(user, device_id: str, request_meta: dict, ip):
    h = device_hash(device_id)
    if not h:
        return
    TrustedDevice.objects.update_or_create(user=user, device_hash=h, defaults={
        "user_agent": request_meta.get("HTTP_USER_AGENT", "")[:300], "last_ip": ip,
        "expires_at": timezone.now() + timedelta(days=TRUST_DAYS)})


def touch(user, device_id, ip):
    TrustedDevice.objects.filter(user=user, device_hash=device_hash(device_id)).update(
        last_ip=ip, last_seen_at=timezone.now())
