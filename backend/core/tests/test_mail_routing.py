"""System mail routing: own-domain addresses use the mail host, outside addresses use SES; mixed messages are split."""
from unittest import mock

from django.core.mail import EmailMessage
from django.test import override_settings

from core.mail_routing import RoutingBackend


@override_settings(SES_SMTP_HOST="email-smtp.example.test", SES_SMTP_USER="u", SES_SMTP_PASSWORD="p", MAIL_LOCAL_DOMAINS=["apicon.in"])
def test_routes_outside_addresses_to_ses_and_splits_mixed():
    b = RoutingBackend()
    with mock.patch.object(b.local, "send_messages", return_value=1) as local, mock.patch.object(b.ses, "send_messages", return_value=1) as ses:
        b.send_messages([EmailMessage("a", "b", "info@apicon.in", ["x@apicon.in"])])
        assert local.call_count == 1 and ses.call_count == 0
        b.send_messages([EmailMessage("a", "b", "info@apicon.in", ["x@gmail.com"])])
        assert ses.call_count == 1 and ses.call_args[0][0][0].to == ["x@gmail.com"]
        b.send_messages([EmailMessage("a", "b", "info@apicon.in", ["x@apicon.in", "y@gmail.com"], cc=["z@Apicon.in"])])
        own, out = local.call_args[0][0][0], ses.call_args[0][0][0]
        assert own.to == ["x@apicon.in"] and own.cc == ["z@Apicon.in"] and out.to == ["y@gmail.com"] and out.cc == []


@override_settings(SES_SMTP_HOST="")
def test_without_ses_everything_uses_the_mail_host():
    b = RoutingBackend()
    assert b.ses is None
    with mock.patch.object(b.local, "send_messages", return_value=1) as local:
        assert b.send_messages([EmailMessage("a", "b", "info@apicon.in", ["x@gmail.com"])]) == 1 and local.call_count == 1
