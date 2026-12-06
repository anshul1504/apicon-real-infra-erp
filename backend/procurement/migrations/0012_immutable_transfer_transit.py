from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('procurement', '0011_stocklot_parent_lot_materialtransfer_and_more')]
    operations = [migrations.RunSQL(
        'CREATE TRIGGER immutable_transfer_transit BEFORE UPDATE OR DELETE ON procurement_transfertransitevent FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();',
        'DROP TRIGGER immutable_transfer_transit ON procurement_transfertransitevent;')]
