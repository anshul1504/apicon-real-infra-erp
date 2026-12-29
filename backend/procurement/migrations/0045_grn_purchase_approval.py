from django.db import migrations

ROLES = ["PROCUREMENT_BUYER", "PROCUREMENT_APPROVER"]


def add_stage(apps, schema_editor):
    """GRN approval: after the store checker, purchase verifies (client 2026-12-29)."""
    T = apps.get_model("workflow", "ApprovalTemplate")
    S = apps.get_model("workflow", "ApprovalStage")
    for t in T.objects.filter(doc_type="GRN", is_active=True):
        stages = list(S.objects.filter(template=t))
        if any(set(s.roles or []) & set(ROLES) for s in stages):
            continue
        seq = max((s.sequence for s in stages), default=0) + 1
        S.objects.create(template=t, sequence=seq, name="Purchase verification", roles=ROLES, action="approve", sla_hours=48)


def drop_stage(apps, schema_editor):
    apps.get_model("workflow", "ApprovalStage").objects.filter(template__doc_type="GRN", name="Purchase verification").delete()


class Migration(migrations.Migration):
    dependencies = [("procurement", "0044_po_lab_test"), ("workflow", "0002_approvaltemplate_revision_workflowtask_sla_hours")]
    operations = [migrations.RunPython(add_stage, drop_stage)]
