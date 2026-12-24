"""⭐ Temporary passwords: an administrator / HR hands a one-time password to a new user (works without any mail).
Shown once, never stored in clear, valid for TTL_DAYS, and the user must set their own password at first sign-in."""
import secrets
from datetime import timedelta

from django.utils import timezone

from core.services import audit

TTL_DAYS = 7
_A = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
_a = 'abcdefghjkmnpqrstuvwxyz'
_d = '23456789'


def generate():
    # e.g. Kp7m-Xr4t-9w (no 0/O/1/l/I confusion; passes the length / numeric / common-password validators)
    pick = lambda s, n: ''.join(secrets.choice(s) for _ in range(n))
    return f'{pick(_A, 1)}{pick(_a, 1)}{pick(_d, 1)}{pick(_a, 1)}-{pick(_A, 1)}{pick(_a, 1)}{pick(_d, 1)}{pick(_a, 1)}-{pick(_d, 1)}{pick(_a, 1)}'


def issue(user, actor, reason='issued'):
    """Set a fresh temporary password, sign the user out everywhere, return the clear text once."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    pw = generate()
    user.set_password(pw)
    user.must_change_password = True
    user.temp_password_expires_at = timezone.now() + timedelta(days=TTL_DAYS)
    user.security_version += 1
    user.save(update_fields=['password', 'must_change_password', 'temp_password_expires_at', 'security_version'])
    for t in OutstandingToken.objects.filter(user=user): BlacklistedToken.objects.get_or_create(token=t)
    audit('auth.temp_password', object_type='iam.user', object_id=str(user.pk), actor=actor, org_id=user.org_id, data={'reason': reason})
    return {'temporaryPassword': pw, 'expiresAt': user.temp_password_expires_at.isoformat(), 'login': user.email or user.username}


def expired(user):
    return bool(user.must_change_password and user.temp_password_expires_at and user.temp_password_expires_at < timezone.now())


def cleared(user):
    """Call after the user sets their own password."""
    user.must_change_password = False
    user.temp_password_expires_at = None
    return ['must_change_password', 'temp_password_expires_at']
