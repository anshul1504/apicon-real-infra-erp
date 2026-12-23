"""System mail routing: messages only for our own mail domain go through the mail host (EMAIL_HOST, local delivery);
messages for any outside address go through AWS SES (SES_SMTP_*). The shared mail host discards all outside mail for an
hour after a few deferrals, so OTPs to Gmail / other company domains must not depend on it.

Set EMAIL_BACKEND=core.mail_routing.RoutingBackend with SES_SMTP_HOST, SES_SMTP_USER, SES_SMTP_PASSWORD (port 465, SSL).
Without SES settings every message uses the normal SMTP backend."""
import copy

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend


def local_domains():
    return {d.strip().lower() for d in getattr(settings, "MAIL_LOCAL_DOMAINS", ["apicon.in"]) if d.strip()}


def is_local(address: str) -> bool:
    return address.rsplit("@", 1)[-1].strip(" >").lower() in local_domains()


class RoutingBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        self.local = SmtpBackend(fail_silently=fail_silently, **kwargs)
        self.ses = SmtpBackend(host=settings.SES_SMTP_HOST, port=settings.SES_SMTP_PORT, username=settings.SES_SMTP_USER,
                               password=settings.SES_SMTP_PASSWORD, use_ssl=True, use_tls=False, timeout=20,
                               fail_silently=fail_silently) if getattr(settings, "SES_SMTP_HOST", "") else None

    def send_messages(self, email_messages):
        sent = 0
        for m in email_messages or []:
            everyone = list(m.to) + list(m.cc) + list(m.bcc)
            inside, outside = [a for a in everyone if is_local(a)], [a for a in everyone if not is_local(a)]
            if not self.ses or not outside:
                sent += self.local.send_messages([m])
                continue
            if inside:  # split: our own addresses via the mail host, the rest via SES
                own = copy.copy(m)
                own.to, own.cc, own.bcc = [a for a in m.to if is_local(a)], [a for a in m.cc if is_local(a)], [a for a in m.bcc if is_local(a)]
                self.local.send_messages([own])
                m = copy.copy(m)
                m.to, m.cc, m.bcc = [a for a in m.to if not is_local(a)], [a for a in m.cc if not is_local(a)], [a for a in m.bcc if not is_local(a)]
            sent += self.ses.send_messages([m])
        return sent
