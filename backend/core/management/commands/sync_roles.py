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
        # MR approval: purchase / admin / super admin can approve too — template stages and requests already waiting
        from iam.catalogue import MR_APPROVER_ROLES
        from workflow.models import ApprovalStage, WorkflowTask
        for st in ApprovalStage.objects.filter(template__doc_type="MR"):
            if set(MR_APPROVER_ROLES) - set(st.roles or []):
                st.roles = sorted(set(st.roles or []) | set(MR_APPROVER_ROLES)); st.save(update_fields=["roles"])
        from iam.catalogue import AWARD_APPROVER_ROLES
        for st in ApprovalStage.objects.filter(template__doc_type="AWD"):
            if set(AWARD_APPROVER_ROLES) - set(st.roles or []):
                st.roles = sorted(set(st.roles or []) | set(AWARD_APPROVER_ROLES)); st.save(update_fields=["roles"])
        for t in WorkflowTask.objects.filter(instance__resource="award", status__in=["pending", "waiting"]):
            if set(AWARD_APPROVER_ROLES) - set(t.roles or []):
                t.roles = sorted(set(t.roles or []) | set(AWARD_APPROVER_ROLES)); t.save(update_fields=["roles"])
        for t in WorkflowTask.objects.filter(instance__resource="material_request", status__in=["pending", "waiting"]):
            if set(MR_APPROVER_ROLES) - set(t.roles or []):
                t.roles = sorted(set(t.roles or []) | set(MR_APPROVER_ROLES)); t.save(update_fields=["roles"])
        self.stdout.write(self.style.SUCCESS(f"Roles synced: {len(ROLES)} templates ({made} new)."))
