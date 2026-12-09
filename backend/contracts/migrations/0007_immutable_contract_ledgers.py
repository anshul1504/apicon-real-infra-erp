from django.db import migrations

TABLES=['contractorapevent','woledgerentry','cashmovement','publishedreport','ctcinput','workorderlinerevision']

class Migration(migrations.Migration):
    dependencies=[('contracts','0006_billallocation_claimed_qty_cashexpectation_version_and_more'),
                  ('procurement','0009_append_only_stock_events')]
    operations=[migrations.RunSQL(
        f'CREATE TRIGGER immutable_contract_{table} BEFORE UPDATE OR DELETE ON contracts_{table} FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();',
        f'DROP TRIGGER immutable_contract_{table} ON contracts_{table};') for table in TABLES]
