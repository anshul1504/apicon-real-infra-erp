"""Auth endpoints: email + password → email OTP → JWT; forgot/reset password via OTP; logout."""
from django.contrib.auth import password_validation
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from core.services import DomainError, audit

from . import otp, risk, session
from .models import OtpChallenge, User

DUMMY_HASH = make_password("timing-equaliser")


class LoginIn(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField()
    deviceId = serializers.CharField(required=False, allow_blank=True, max_length=100)
    remember = serializers.BooleanField(required=False, default=False)


class OtpRequestIn(serializers.Serializer):
    email = serializers.EmailField()
    deviceId = serializers.CharField(required=False, allow_blank=True, max_length=100)


class VerifyIn(serializers.Serializer):
    challengeId = serializers.UUIDField()
    code = serializers.RegexField(r"^\d{6}$", error_messages={"invalid": "Enter the 6-digit code"})
    deviceId = serializers.CharField(required=False, allow_blank=True, max_length=100)
    remember = serializers.BooleanField(required=False, default=False)


class ResendIn(serializers.Serializer):
    challengeId = serializers.UUIDField()


class ForgotIn(serializers.Serializer):
    email = serializers.EmailField()


class ResetIn(serializers.Serializer):
    challengeId = serializers.UUIDField()
    code = serializers.RegexField(r"^\d{6}$")
    newPassword = serializers.CharField(min_length=8)


class LogoutIn(serializers.Serializer):
    refresh = serializers.CharField()


def _challenge_out(ch):
    return {"challengeId": str(ch.id), "maskedEmail": otp.mask_email(ch.email), "expiresIn": otp.OTP_TTL_MIN * 60,
            "resendIn": otp.RESEND_COOLDOWN_S}


def _find_user(email):
    return User.objects.filter(email__iexact=email.strip(), is_active=True).first()


def _tokens(user, request, method, remember=False):
    from core.app_config import gate
    gate(request, user, issuing=True)  # app maintenance / blocked role / forced update — before any session is issued
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    audit("auth.login", object_type="iam.user", object_id=str(user.pk), actor=user,
          data={"ip": otp.client_ip(request), "method": method, "remember": remember})
    refresh = RefreshToken.for_user(user)
    refresh["sv"] = user.security_version
    refresh["mfa"] = method == "otp" or method.startswith("password+otp:")
    return session.issue(refresh, remember)


@extend_schema(request=LoginIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    """Client-approved policy: correct email/password signs in directly; email OTP is a separate choice."""
    s = LoginIn(data=request.data)
    s.is_valid(raise_exception=True)
    email = s.validated_data["email"].lower()
    device_id = s.validated_data.get("deviceId", "")
    ip = otp.client_ip(request)
    otp.rate_limit(f"login-ip:{ip}", 30, 900)
    otp.rate_limit(f"login-email:{email}", 10, 900)
    user = _find_user(email)
    if not user or not user.check_password(s.validated_data["password"]):
        if user:
            risk.record_failure(user)
        else:
            check_password("x", DUMMY_HASH)  # equalise timing
        audit("auth.login_failed", object_type="iam.user", object_id=str(user.pk) if user else email,
              actor=user, data={"ip": ip})
        raise DomainError("Email or password is incorrect.", code="INVALID_CREDENTIALS", status=401)
    from . import temp_password as tp
    if tp.expired(user):
        raise DomainError("This temporary password has expired. Ask your administrator / HR for a new one.", code="TEMP_PASSWORD_EXPIRED", status=401)
    risk.clear_failures(user)
    risk.touch(user, device_id, ip)
    return Response({**_tokens(user, request, "password", s.validated_data["remember"]), "mustChangePassword": user.must_change_password})


@extend_schema(request=OtpRequestIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def otp_request(request):
    """Passwordless sign-in: email a code. Same response for unknown emails (no account enumeration)."""
    s = OtpRequestIn(data=request.data)
    s.is_valid(raise_exception=True)
    otp.rate_limit(f"otp-ip:{otp.client_ip(request)}", 20, 900)
    email = s.validated_data["email"].lower()
    ch = otp.issue(_find_user(email), email, OtpChallenge.Purpose.LOGIN, request,
                   device_hash=risk.device_hash(s.validated_data.get("deviceId", "")))
    return Response(_challenge_out(ch))


@extend_schema(request=VerifyIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def verify_login(request):
    """Verify the email code (OTP sign-in or risky password sign-in), trust the device, issue tokens."""
    s = VerifyIn(data=request.data)
    s.is_valid(raise_exception=True)
    ch = otp.verify(s.validated_data["challengeId"], s.validated_data["code"], OtpChallenge.Purpose.LOGIN)
    user = ch.user
    device_id = s.validated_data.get("deviceId", "")
    if device_id and (not ch.device_hash or ch.device_hash == risk.device_hash(device_id)):
        risk.trust(user, device_id, request.META, otp.client_ip(request))
    risk.clear_failures(user)
    return Response(_tokens(user, request, "otp" if not ch.reason else f"password+otp:{ch.reason}",
                            s.validated_data["remember"]))


@extend_schema(request=ResendIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def resend(request):
    s = ResendIn(data=request.data)
    s.is_valid(raise_exception=True)
    return Response(_challenge_out(otp.resend(s.validated_data["challengeId"], request)))


@extend_schema(request=ForgotIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def forgot(request):
    """Always returns a challenge, even for unknown emails, to avoid account enumeration."""
    s = ForgotIn(data=request.data)
    s.is_valid(raise_exception=True)
    otp.rate_limit(f"forgot-ip:{otp.client_ip(request)}", 10, 900)
    email = s.validated_data["email"].lower()
    ch = otp.issue(_find_user(email), email, OtpChallenge.Purpose.RESET, request)
    return Response(_challenge_out(ch))


@extend_schema(request=ResetIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def reset(request):
    s = ResetIn(data=request.data)
    s.is_valid(raise_exception=True)
    ch = otp.verify(s.validated_data["challengeId"], s.validated_data["code"], OtpChallenge.Purpose.RESET)
    user = ch.user
    try:
        password_validation.validate_password(s.validated_data["newPassword"], user)
    except Exception as e:  # noqa: BLE001
        # keep challenge usable so the user can choose a better password with the same code
        OtpChallenge.objects.filter(pk=ch.pk).update(verified_at=None, attempts=ch.attempts - 1)
        raise DomainError("Choose a stronger password.", code="WEAK_PASSWORD",
                          field_errors={"newPassword": list(getattr(e, "messages", [str(e)]))})
    with transaction.atomic():
        _apply_reset(user, ch, s.validated_data["newPassword"])
    return Response({"ok": True})


def _apply_reset(user, ch, new_password):
    from . import temp_password as tp
    user.set_password(new_password)
    user.save(update_fields=["password", *tp.cleared(user)])
    OtpChallenge.objects.filter(pk=ch.pk).update(consumed_at=timezone.now())
    # Invalidate all existing sessions
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    for t in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=t)
    audit("auth.password_reset", object_type="iam.user", object_id=str(user.pk), actor=user)


@extend_schema(request=LogoutIn, responses=serializers.DictField())
@api_view(["POST"])
@permission_classes([AllowAny])
def logout(request):
    s = LogoutIn(data=request.data)
    s.is_valid(raise_exception=True)
    try:
        RefreshToken(s.validated_data["refresh"]).blacklist()
    except TokenError:
        pass
    return Response({"ok": True})
