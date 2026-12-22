from io import BytesIO
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken
from iam.models import User

pytestmark = pytest.mark.django_db

@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    from django.core.signals import request_finished
    from django.db import close_old_connections
    request_finished.disconnect(close_old_connections)
    settings.MEDIA_ROOT = tmp_path
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    yield
    request_finished.connect(close_old_connections)


def photo():
    data = BytesIO()
    Image.new("RGB", (32, 32), (70, 90, 163)).save(data, "PNG")
    return SimpleUploadedFile("me.png", data.getvalue(), "image/png")


def test_self_profile_edit_does_not_grant_administrative_authority(client_for):
    c = client_for("eng.sky")
    before = c.get("/api/v1/me/profile").data
    assert c.patch("/api/v1/me/profile", {"expectedVersion": before["version"], "first_name": "Amit", "is_superuser": True}, format="json").status_code == 422
    changed = c.patch("/api/v1/me/profile", {"expectedVersion": before["version"], "first_name": "Amit", "job_title": "Site Engineer", "bio": "Bridge construction", "mobile": "+919876543210"}, format="json")
    assert changed.status_code == 200 and changed.data["job_title"] == "Site Engineer"
    assert changed.data["version"] == before["version"] + 1
    assert c.patch("/api/v1/me/profile", {"expectedVersion": before["version"], "first_name": "Old"}, format="json").status_code == 409
    assert c.get("/api/v1/settings/users").status_code == 403


def test_photo_upload_private_read_replace_remove_and_invalid_input(client_for):
    c = client_for("eng.sky")
    user = User.objects.get(username="eng.sky")
    version = user.version
    invalid = c.post("/api/v1/me/avatar", {"expectedVersion": version, "file": SimpleUploadedFile("bad.png", b"not an image", "image/png")}, format="multipart")
    assert invalid.status_code == 422
    uploaded = c.post("/api/v1/me/avatar", {"expectedVersion": version, "file": photo()}, format="multipart")
    assert uploaded.status_code == 200 and uploaded.data["has_avatar"]
    assert c.post("/api/v1/me/avatar", {"expectedVersion": version, "file": photo()}, format="multipart").status_code == 409
    url = f"/api/v1/users/{user.pk}/avatar"
    own = c.get(url)
    assert own.status_code == 200 and own["Content-Type"] == "image/jpeg"
    assert own["Cache-Control"] == "private, no-store"
    assert b"".join(own.streaming_content)
    assert APIClient().get(url).status_code == 401
    assert client_for("eng.met").get(url).status_code == 403
    admin = client_for("superadmin").get(url)
    assert admin.status_code == 200
    assert b"".join(admin.streaming_content)
    replaced = c.post("/api/v1/me/avatar", {"expectedVersion": uploaded.data["version"], "file": photo()}, format="multipart")
    assert replaced.status_code == 200
    removed = c.delete("/api/v1/me/avatar", {"expectedVersion": replaced.data["version"]}, format="multipart")
    assert removed.status_code == 200 and not removed.data["has_avatar"]
    assert c.get(url).status_code == 404


def test_photo_size_limit(client_for):
    c = client_for("eng.sky")
    r = c.post("/api/v1/me/avatar", {"expectedVersion": 1, "file": SimpleUploadedFile("big.jpg", b"x" * (2 * 1024 * 1024 + 1), "image/jpeg")}, format="multipart")
    assert r.status_code == 422


def test_email_change_requires_password_and_invalidates_previous_session(client_for):
    c = client_for("eng.sky")
    user = User.objects.get(username="eng.sky")
    body = {"expectedVersion": user.version, "first_name": user.first_name, "email": "new-email@example.test"}
    assert c.patch("/api/v1/me/profile", body, format="json").status_code == 422
    token = RefreshToken.for_user(user)
    body["currentPassword"] = "Demo@123"
    updated = c.patch("/api/v1/me/profile", body, format="json")
    assert updated.status_code == 200 and updated.data["reauthRequired"]
    old = APIClient()
    old.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")
    assert old.get("/api/v1/me").status_code == 401


def test_change_own_password_needs_current_and_signs_out_everywhere(client_for):
    import os
    c = client_for("eng.sky")
    user = User.objects.get(username="eng.sky")
    sv = user.security_version
    current = os.environ["DEMO_PASSWORD"]
    bad = c.post("/api/v1/me/password", {"currentPassword": "wrong-one", "newPassword": "Bridge#Girder2027"}, format="json")
    assert bad.status_code == 422 and "currentPassword" in str(bad.data)
    weak = c.post("/api/v1/me/password", {"currentPassword": current, "newPassword": "12345678"}, format="json")
    assert weak.status_code == 422 and "newPassword" in str(weak.data)
    ok = c.post("/api/v1/me/password", {"currentPassword": current, "newPassword": "Bridge#Girder2027"}, format="json")
    assert ok.status_code == 200 and ok.data["reauthRequired"] is True
    user.refresh_from_db()
    assert user.check_password("Bridge#Girder2027") and user.security_version == sv + 1
    assert APIClient().post("/api/v1/me/password", {"currentPassword": "x", "newPassword": "y" * 9}, format="json").status_code == 401
