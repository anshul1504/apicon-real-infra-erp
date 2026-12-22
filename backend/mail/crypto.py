"""Mailbox passwords are encrypted at rest (Fernet / AES). Key: MAIL_SECRET_KEY, or derived from DJANGO SECRET_KEY when not set."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    raw = getattr(settings, "MAIL_SECRET_KEY", "") or ("bridgelink-mail:" + settings.SECRET_KEY)
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""  # key changed: the person is asked to enter the password again
