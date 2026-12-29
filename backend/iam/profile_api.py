"""Own-account profile editing and private, validated profile photographs."""
from io import BytesIO
import uuid
import warnings

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, Http404
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from core.services import DomainError, audit, check_version, emit
from .models import User, TrustedDevice, OtpChallenge


def out(user):
    return {"id": str(user.pk), "version": user.version, "name": user.get_full_name() or user.username,
            "username": user.username, "first_name": user.first_name, "last_name": user.last_name,
            "email": user.email, "mobile": user.mobile, "preferred_language": user.preferred_language,
            "job_title": user.job_title, "bio": user.bio, "has_avatar": bool(user.avatar), "has_signature": bool(user.signature),
            "is_active": user.is_active, "date_joined": user.date_joined, "last_login": user.last_login}


class ProfileIn(serializers.Serializer):
    expectedVersion = serializers.IntegerField(min_value=1)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(max_length=254, required=False)
    mobile = serializers.RegexField(r"^\+?[0-9]{7,15}$", max_length=15, required=False, allow_blank=True)
    preferred_language = serializers.ChoiceField(choices=["en", "hi"], required=False)
    job_title = serializers.CharField(max_length=120, required=False, allow_blank=True)
    bio = serializers.CharField(max_length=500, required=False, allow_blank=True)
    currentPassword = serializers.CharField(required=False, allow_blank=True, write_only=True)


def changed(user, action):
    audit(action, user, actor=user)
    emit("profile.changed", f"profile:{user.pk}:{user.version}", {"id": str(user.pk), "version": user.version})


@api_view(["GET", "PATCH"])
def profile(request):
    if request.method == "GET": return Response(out(request.user))
    unknown = set(request.data) - set(ProfileIn().fields)
    if unknown: raise DomainError("Unrecognised fields", field_errors={key: ["Not writable"] for key in unknown})
    s = ProfileIn(data=request.data)
    s.is_valid(raise_exception=True)
    data = dict(s.validated_data)
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
        check_version(user, data.pop("expectedVersion"))
        password = data.pop("currentPassword", "")
        email = data.get("email", user.email).strip().lower()
        reauthenticate = email != user.email
        if reauthenticate:
            if not password or not user.check_password(password):
                raise DomainError("Confirm your current password to change your work email.", field_errors={"currentPassword": ["Current password is required and must be correct"]})
            if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
                raise DomainError("Email is already in use.", field_errors={"email": ["Already in use"]})
            user.security_version += 1
            TrustedDevice.objects.filter(user=user).delete()
            OtpChallenge.objects.filter(user=user, consumed_at__isnull=True).update(consumed_at=timezone.now())
        for field, value in data.items(): setattr(user, field, email if field == "email" else value)
        user.version += 1
        user.save()
        changed(user, "profile.update")
    return Response({**out(user), "reauthRequired": reauthenticate})


@api_view(["GET"])
def avatar(request, pk):
    user = User.objects.filter(pk=pk, org=request.user.org).first()
    if not user: raise Http404
    if user.pk != request.user.pk:
        from .settings_api import SettingsViewSet
        scope = SettingsViewSet()
        scope.request = request
        scope.setup_access("users")
        if not scope.qs().filter(pk=pk).exists(): raise Http404
    if not user.avatar: raise Http404
    try: handle = user.avatar.open("rb")
    except FileNotFoundError: raise Http404
    response = FileResponse(handle, content_type="image/jpeg")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["POST", "DELETE"])
@parser_classes([MultiPartParser, FormParser])
def my_avatar(request):
    try: version = int(request.data.get("expectedVersion", ""))
    except (ValueError, TypeError): raise DomainError("A valid expectedVersion is required.")
    content = None
    if request.method == "POST":
        upload = request.FILES.get("file")
        if not upload or upload.size > 2 * 1024 * 1024:
            raise DomainError("Choose a JPG, PNG or WebP photo up to 2 MB.", field_errors={"file": ["Invalid file or exceeds 2 MB"]})
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as image:
                    if image.width * image.height > 16_000_000: raise ValueError("Image dimensions too large")
                    image.load()
                    normal = ImageOps.exif_transpose(image).convert("RGB")
                    normal.thumbnail((512, 512))
                    buffer = BytesIO()
                    normal.save(buffer, "JPEG", quality=88)
                    content = ContentFile(buffer.getvalue())
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError):
            raise DomainError("This file is not a supported photo.", field_errors={"file": ["Choose a valid JPG, PNG or WebP image"]})
    saved = None
    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            check_version(user, version)
            previous = user.avatar.name
            if content:
                saved = default_storage.save(f"avatars/{user.org_id}/{user.pk}/{uuid.uuid4()}.jpg", content)
            user.avatar = saved or ""
            user.version += 1
            user.save(update_fields=["avatar", "version"])
            changed(user, "profile.photo_update" if saved else "profile.photo_remove")
            if previous: transaction.on_commit(lambda: default_storage.delete(previous))
    except Exception:
        if saved: default_storage.delete(saved)
        raise
    return Response(out(user))


def signature_data_uri(user):
    """The person's signature as a PNG data URI ('' if none) — embedded so the PO prints / shares without login."""
    import base64
    if not user or not user.signature:
        return ""
    try:
        with user.signature.open("rb") as fh:
            return "data:image/png;base64," + base64.b64encode(fh.read()).decode()
    except OSError:
        return ""


@api_view(["GET", "POST", "DELETE"])
@parser_classes([MultiPartParser, FormParser])
def my_signature(request):
    """Upload / view / remove my signature (PNG / JPG, white background made transparent, max 2 MB)."""
    if request.method == "GET":
        return Response({"image": signature_data_uri(request.user)})
    content = None
    if request.method == "POST":
        upload = request.FILES.get("file")
        if not upload or upload.size > 2 * 1024 * 1024:
            raise DomainError("Choose a JPG or PNG signature up to 2 MB.", field_errors={"file": ["Invalid file or exceeds 2 MB"]})
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as image:
                    if image.width * image.height > 16_000_000: raise ValueError("Image dimensions too large")
                    image.load()
                    img = ImageOps.exif_transpose(image).convert("RGBA")
                    img.thumbnail((1200, 400))
                    # White / near-white paper becomes transparent, so the sign sits cleanly on the PO.
                    img.putdata([(r, g, b, 0 if r > 225 and g > 225 and b > 225 else a) for r, g, b, a in img.getdata()])
                    box = img.getbbox()
                    if box: img = img.crop(box)
                    img.thumbnail((600, 200))
                    buffer = BytesIO()
                    img.save(buffer, "PNG", optimize=True)
                    content = ContentFile(buffer.getvalue())
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError):
            raise DomainError("This file is not a supported image.", field_errors={"file": ["Choose a valid JPG or PNG image"]})
    saved = None
    try:
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            previous = user.signature.name
            if content:
                saved = default_storage.save(f"signatures/{user.org_id}/{user.pk}/{uuid.uuid4()}.png", content)
            user.signature = saved or ""
            user.save(update_fields=["signature"])
            audit("profile.signature_update" if saved else "profile.signature_remove", user, actor=user)
            if previous: transaction.on_commit(lambda: default_storage.delete(previous))
    except Exception:
        if saved: default_storage.delete(saved)
        raise
    return Response({"image": signature_data_uri(user)})


class PasswordIn(serializers.Serializer):
    currentPassword = serializers.CharField(write_only=True)
    newPassword = serializers.CharField(write_only=True, min_length=8, max_length=128)


@api_view(["POST"])
def change_password(request):
    """Own password change: needs the current password; every session (all devices) is signed out afterwards."""
    from django.contrib.auth import password_validation
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    from . import otp
    s = PasswordIn(data=request.data)
    s.is_valid(raise_exception=True)
    otp.rate_limit(f"pwchange:{request.user.pk}", 10, 900)
    current, new = s.validated_data["currentPassword"], s.validated_data["newPassword"]
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if not user.check_password(current):
            raise DomainError("Current password is not correct.", code="BAD_PASSWORD",
                              field_errors={"currentPassword": ["Not correct"]})
        if current == new:
            raise DomainError("Choose a password different from the current one.", field_errors={"newPassword": ["Same as current"]})
        try:
            password_validation.validate_password(new, user)
        except Exception as e:  # noqa: BLE001
            raise DomainError("Choose a stronger password.", code="WEAK_PASSWORD",
                              field_errors={"newPassword": list(getattr(e, "messages", [str(e)]))})
        from . import temp_password as tp
        user.set_password(new)
        user.security_version += 1
        user.save(update_fields=["password", "security_version", *tp.cleared(user)])
        for t in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=t)
        audit("auth.password_change", object_type="iam.user", object_id=str(user.pk), actor=user)
    return Response({"ok": True, "reauthRequired": True})
