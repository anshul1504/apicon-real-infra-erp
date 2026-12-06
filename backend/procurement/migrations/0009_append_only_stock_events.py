from django.db import migrations

SQL = """
CREATE FUNCTION bridgelink_immutable_stock_event() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Posted stock and consumption events are append-only; use a linked reversal';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER immutable_stock_event BEFORE UPDATE OR DELETE ON procurement_stockevent
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE TRIGGER immutable_consumption_event BEFORE UPDATE OR DELETE ON procurement_consumptionevent
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
"""
REVERSE = """
DROP TRIGGER immutable_stock_event ON procurement_stockevent;
DROP TRIGGER immutable_consumption_event ON procurement_consumptionevent;
DROP FUNCTION bridgelink_immutable_stock_event();
"""

class Migration(migrations.Migration):
    dependencies = [('procurement', '0008_stockrule')]
    operations = [migrations.RunSQL(SQL, REVERSE)]
