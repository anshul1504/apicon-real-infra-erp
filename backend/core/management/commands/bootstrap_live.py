"""First-time setup of a LIVE database (no demo data). Idempotent — safe to re-run after upgrades to pick up new roles,
grants, approval templates and QR routes.

    python manage.py bootstrap_live --admin-email it@apicon.in --entity-code APC --entity-name "Apicon Constructions Pvt Ltd"

The administrator password is read from BOOTSTRAP_ADMIN_PASSWORD or asked interactively (never a command-line argument,
never printed). Everything else (projects, sites, people, roles per person, masters) is then set up in Settings."""
import getpass
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.management.commands.seed_demo import foundation
from core.models import LegalEntity, Organisation
from iam.models import RoleAssignment, User


class Command(BaseCommand):
    help = "Prepare a live database: organisation, legal entity, roles, approval templates, QR routes and one super admin"

    def add_arguments(self, parser):
        parser.add_argument("--org-code", default="APICON")
        parser.add_argument("--org-name", default="Apicon Real Infra")
        parser.add_argument("--entity-code", required=True)
        parser.add_argument("--entity-name", required=True)
        parser.add_argument("--admin-email", required=True)
        parser.add_argument("--admin-name", default="Super Admin")

    def handle(self, *args, **o):
        email = o["admin_email"].strip().lower()
        if "@" not in email or email.rsplit(".", 1)[-1] in ("demo", "local", "test", "invalid"):
            raise CommandError("Use a real work email for the administrator.")
        if len(o["entity_code"]) > 10 or not o["entity_code"].isalnum():
            raise CommandError("--entity-code must be a short alphanumeric code (it appears in document numbers, e.g. PO/APC/2026-27/00001).")
        existing = User.objects.filter(email__iexact=email).first()
        pw = None
        if not existing or not existing.has_usable_password():
            pw = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD") or getpass.getpass("Administrator password: ")
            if len(pw) < 12:
                raise CommandError("Administrator password must be at least 12 characters.")
        with transaction.atomic():
            from procurement.models import ReservationHistoryEpoch
            ReservationHistoryEpoch.objects.get_or_create(pk=1)
            org, _ = Organisation.objects.get_or_create(code=o["org_code"].upper(), defaults={"name": o["org_name"], "website": "https://apicon.in"})
            entity, _ = LegalEntity.objects.get_or_create(org=org, code=o["entity_code"].upper(), defaults={"name": o["entity_name"]})
            qr = foundation(org)
            first, _, last = o["admin_name"].partition(" ")
            u = existing or User(username="superadmin" if not User.objects.filter(username="superadmin").exists() else email.split("@")[0],
                                 email=email, first_name=first, last_name=last, org=org, is_staff=True, is_superuser=True)
            if pw:
                u.set_password(pw)
            u.org = u.org or org
            u.save()
            RoleAssignment.objects.get_or_create(user=u, role_id="SUPER_ADMIN", entity=entity, defaults={"org": org, "all_projects": True})
        self.stdout.write(self.style.SUCCESS(
            f"Live setup ready: {org.name} / {entity.code}. Sign in as {email}. Company QR: {qr.url()}\n"
            "Next in Settings: company details (GSTIN, PAN, address), projects & sites, users & role assignments, approval workflows."))
