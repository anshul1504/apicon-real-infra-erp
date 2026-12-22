"""Install the role catalogue (roles + grants, super-admin union) without touching users, assignments or data. Run on every deploy."""
from django.core.management.base import BaseCommand
from django.db import transaction

from iam.catalogue import ROLES
from iam.models import Role, RoleGrant


class Command(BaseCommand):
    help = "Create / update role templates and their grants from iam.catalogue (live-safe, idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        from core.management.commands.seed_demo import QR_ROUTES
        made = 0
        for code, (name, priv, ext, desc, grants) in ROLES.items():
            role, created = Role.objects.update_or_create(code=code, defaults={"name": name, "is_privileged": priv, "is_external": ext, "description": desc})
            made += created
            for resource, (scope, actions) in grants.items():
                for a in actions:
                    RoleGrant.objects.update_or_create(role=role, resource=resource, action=a, defaults={"scope": scope})
        pairs = set(RoleGrant.objects.exclude(role_id="SUPER_ADMIN").values_list("resource", "action"))
        pairs |= {(r[6], r[7]) for r in QR_ROUTES}
        for resource, a in pairs:
            RoleGrant.objects.update_or_create(role_id="SUPER_ADMIN", resource=resource, action=a, defaults={"scope": "entity"})
        self.stdout.write(self.style.SUCCESS(f"Roles synced: {len(ROLES)} templates ({made} new)."))
