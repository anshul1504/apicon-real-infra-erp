import re

import pytest
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from iam.models import OtpChallenge

pytestmark = pytest.mark.django_db
EMAIL = "eng.sky@apicon.demo"


@pytest.fixture(autouse=True)
def _mail(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    cache.clear()


def _code():
    return re.search(r"Code: (\d{6})", mail.outbox[-1].body).group(1)


def test_password_login_is_direct_without_email_otp(seeded):
    c = APIClient()
    r = c.post("/api/v1/auth/login", {"email": EMAIL, "password": "Demo@123"}, format="json")
    assert r.status_code == 200 and r.data["access"] and not mail.outbox
    assert "challengeId" not in r.data and "otpRequired" not in r.data
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert c.get("/api/v1/me").data["username"] == "eng.sky"


def test_wrong_password_sends_no_mail(seeded):
    r = APIClient().post("/api/v1/auth/login", {"email": EMAIL, "password": "wrong"}, format="json")
    assert r.status_code == 401 and r.data["code"] == "INVALID_CREDENTIALS" and not mail.outbox


def test_otp_locks_after_five_failures(seeded):
    c = APIClient()
    cid = c.post("/api/v1/auth/otp/request", {"email": EMAIL}, format="json").data["challengeId"]
    for _ in range(5):
        c.post("/api/v1/auth/otp/verify", {"challengeId": cid, "code": "111111"}, format="json")
    r = c.post("/api/v1/auth/otp/verify", {"challengeId": cid, "code": _code()}, format="json")
    assert r.status_code == 429 and r.data["code"] == "OTP_LOCKED"


def test_resend_cooldown(seeded):
    c = APIClient()
    cid = c.post("/api/v1/auth/otp/request", {"email": EMAIL}, format="json").data["challengeId"]
    r = c.post("/api/v1/auth/otp/resend", {"challengeId": cid}, format="json")
    assert r.status_code == 429 and r.data["code"] == "RESEND_COOLDOWN"


def test_forgot_and_reset_password(seeded):
    c = APIClient()
    unknown = c.post("/api/v1/auth/password/forgot", {"email": "nobody@x.com"}, format="json")
    assert unknown.status_code == 200 and unknown.data["challengeId"] and not mail.outbox  # no enumeration
    cid = c.post("/api/v1/auth/password/forgot", {"email": EMAIL}, format="json").data["challengeId"]
    code = _code()
    weak = c.post("/api/v1/auth/password/reset", {"challengeId": cid, "code": code, "newPassword": "12345678"}, format="json")
    assert weak.status_code == 422 and weak.data["code"] == "WEAK_PASSWORD"
    ok = c.post("/api/v1/auth/password/reset", {"challengeId": cid, "code": code, "newPassword": "Site@Sky2026"}, format="json")
    assert ok.status_code == 200
    assert c.post("/api/v1/auth/login", {"email": EMAIL, "password": "Demo@123"}, format="json").status_code == 401
    assert c.post("/api/v1/auth/login", {"email": EMAIL, "password": "Site@Sky2026"}, format="json").status_code == 200
    assert OtpChallenge.objects.get(pk=cid).consumed_at


def _pw(c, device="dev-1", password="Demo@123", email=EMAIL):
    return c.post("/api/v1/auth/login", {"email": email, "password": password, "deviceId": device}, format="json")


def test_password_login_is_direct_on_new_devices_and_after_failures(seeded):
    c = APIClient()
    for _ in range(3): assert _pw(c, password="bad").status_code == 401
    for device in ["new-device", "other-device", ""]:
        r = _pw(c, device=device)
        assert r.status_code == 200 and r.data["access"] and "challengeId" not in r.data
    assert not mail.outbox


def test_passwordless_otp_login(seeded):
    c = APIClient()
    r = c.post("/api/v1/auth/otp/request", {"email": EMAIL, "deviceId": "dev-9"}, format="json")
    assert r.status_code == 200 and len(mail.outbox) == 1
    ok = c.post("/api/v1/auth/otp/verify", {"challengeId": r.data["challengeId"], "code": _code(), "deviceId": "dev-9"}, format="json")
    assert ok.status_code == 200 and ok.data["access"]
    unknown = c.post("/api/v1/auth/otp/request", {"email": "ghost@x.com"}, format="json")
    assert unknown.status_code == 200 and unknown.data["challengeId"] and len(mail.outbox) == 1


def test_superadmin_sees_everything(seeded):
    from core.models import Project
    c = APIClient()
    from iam.models import User
    c.force_authenticate(User.objects.get(username="superadmin"))
    me = c.get("/api/v1/me").data
    assert me["roles"] == ["SUPER_ADMIN"]
    codes = {p["code"] for e in c.get("/api/v1/contexts").data["items"] for p in e["projects"]}
    assert codes == set(Project.objects.values_list("code", flat=True))
    keys = {a["key"] for a in c.get("/api/v1/qr/APICON-MAIN/actions").data["actions"]}
    assert {"mr_new", "approvals", "stock_mr", "admin_qr"} <= keys


def _signed_in(c, remember=False):
    """Password sign-in returning the token payload."""
    return c.post("/api/v1/auth/login", {"email": EMAIL, "password": "Demo@123", "deviceId": "sess-dev", "remember": remember}, format="json").data


def test_session_lasts_one_shift_and_refresh_never_extends_it(seeded):
    from datetime import datetime, timedelta, timezone as tz

    from freezegun import freeze_time
    from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

    c = APIClient()
    t0 = datetime.now(tz.utc)
    with freeze_time(t0):
        tok = _signed_in(c)
    end = datetime.fromisoformat(tok["sessionExpiresAt"])
    assert timedelta(hours=8, minutes=59) < end - t0 <= timedelta(hours=9) and tok["remember"] is False
    assert RefreshToken(tok["refresh"])["exp"] == int(end.timestamp())
    # 8h45m in: refresh works but the new tokens still end at the original shift end
    with freeze_time(t0 + timedelta(hours=8, minutes=45)):
        r = c.post("/api/v1/auth/refresh", {"refresh": tok["refresh"]}, format="json")
        assert r.status_code == 200 and r.data["sessionExpiresAt"] == tok["sessionExpiresAt"]
        assert RefreshToken(r.data["refresh"])["exp"] == int(end.timestamp())
        assert AccessToken(r.data["access"])["exp"] <= int(end.timestamp())
        nxt = r.data["refresh"]
    # after 9h: signed out
    with freeze_time(t0 + timedelta(hours=9, minutes=1)):
        r = c.post("/api/v1/auth/refresh", {"refresh": nxt}, format="json")
        assert r.status_code == 401


def test_keep_me_signed_in_gives_seven_days(seeded):
    from datetime import datetime, timedelta, timezone as tz

    tok = _signed_in(APIClient(), remember=True)
    left = datetime.fromisoformat(tok["sessionExpiresAt"]) - datetime.now(tz.utc)
    assert timedelta(days=6, hours=23) < left <= timedelta(days=7) and tok["remember"] is True


def test_modules_follow_roles(seeded, client_for):
    eng = client_for("eng.sky").get("/api/v1/me").data["modules"]
    assert "procurement" in eng and "projects" in eng and "accounts" not in eng and "settings" not in eng
    assert set(client_for("superadmin").get("/api/v1/me").data["modules"]) >= {"procurement", "accounts", "hr", "settings"}
    assert "settings" in client_for("admin").get("/api/v1/me").data["modules"]


def test_privileged_user_password_is_direct_without_otp(seeded):
    r = APIClient().post("/api/v1/auth/login", {"email": "admin@apicon.demo", "password": "Demo@123"}, format="json")
    assert r.status_code == 200 and r.data["access"] and not mail.outbox
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert c.get("/api/v1/me").status_code == 200
