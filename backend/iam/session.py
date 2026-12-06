"""Sign-in session length.

Default session = one work shift (SESSION_HOURS, 9h) with a hard end: refresh rotation never moves
the end time, so the user signs in again after the shift. "Keep me signed in" = REMEMBER_DAYS (7d),
sliding with each refresh as before.
"""
from datetime import datetime, timedelta, timezone as dt_tz

from django.conf import settings
from django.utils import timezone
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.views import TokenRefreshView

SESSION_HOURS = getattr(settings, "SESSION_HOURS", 9)
REMEMBER_DAYS = getattr(settings, "REMEMBER_DAYS", 7)
CLAIM = "sess_end"  # absolute session end (unix ts); absent for "keep me signed in" sessions


def _cap(token, end_ts):
    """Never let a token outlive the session end."""
    if token["exp"] > end_ts:
        token["exp"] = end_ts


def session_end(token):
    """Session end as an aware datetime (sess_end for shift sessions, else refresh exp)."""
    ts = token.get(CLAIM) or token["exp"]
    return datetime.fromtimestamp(ts, tz=dt_tz.utc)


def issue(refresh, remember: bool) -> dict:
    """Shape a fresh RefreshToken for the chosen session length and return the token payload."""
    if remember:
        refresh.set_exp(lifetime=timedelta(days=REMEMBER_DAYS))
    else:
        end = int((timezone.now() + timedelta(hours=SESSION_HOURS)).timestamp())
        refresh[CLAIM] = end
        refresh["exp"] = end
    access = refresh.access_token
    _cap(access, refresh["exp"])
    return {"access": str(access), "refresh": str(refresh),
            "sessionExpiresAt": session_end(refresh).isoformat(), "remember": remember}


class BoundedRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        original = self.token_class(attrs["refresh"])
        from .models import User
        user = User.objects.filter(pk=original["user_id"], is_active=True).first()
        if not user or original.get("sv", 1) != user.security_version:
            raise InvalidToken("Account security changed. Please sign in again.")
        end = original.get(CLAIM)
        if end and end <= int(timezone.now().timestamp()):
            raise InvalidToken("Session ended")
        data = super().validate(attrs)  # rotates + blacklists the old refresh
        if end:
            new = self.token_class(data["refresh"], verify=False)
            new[CLAIM] = end
            _cap(new, end)
            data["refresh"] = str(new)
            access = new.access_token
            _cap(access, end)
            data["access"] = str(access)
        data["sessionExpiresAt"] = session_end(self.token_class(data["refresh"], verify=False)).isoformat()
        return data


class BoundedRefreshView(TokenRefreshView):
    serializer_class = BoundedRefreshSerializer
