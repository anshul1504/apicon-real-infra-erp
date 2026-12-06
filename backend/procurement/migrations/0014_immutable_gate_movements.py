from django.db import migrations


class Migration(migrations.Migration):
    dependencies=[('procurement','0013_materialgatepass_gatemovementevent_and_more')]
    operations=[migrations.RunSQL(
        'CREATE TRIGGER immutable_gate_movement BEFORE UPDATE OR DELETE ON procurement_gatemovementevent FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();',
        'DROP TRIGGER immutable_gate_movement ON procurement_gatemovementevent;')]
