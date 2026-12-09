from django.db import migrations

SQL="""
CREATE FUNCTION bridgelink_posted_bill_allocation() RETURNS trigger AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM contracts_contractorbill WHERE id=OLD.bill_id AND status IN ('posted','paid')) THEN
   RAISE EXCEPTION 'Posted contractor allocations are immutable; use a credit adjustment';
 END IF;
 IF TG_OP='UPDATE' THEN
   IF EXISTS (SELECT 1 FROM contracts_contractorbill WHERE id=NEW.bill_id AND status IN ('posted','paid')) THEN
     RAISE EXCEPTION 'Cannot move an allocation into a posted contractor bill';
   END IF;
   RETURN NEW;
 END IF;
 RETURN OLD;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER protect_posted_bill_allocation BEFORE UPDATE OR DELETE ON contracts_billallocation FOR EACH ROW EXECUTE FUNCTION bridgelink_posted_bill_allocation();
"""
class Migration(migrations.Migration):
    dependencies=[('contracts','0007_immutable_contract_ledgers')]
    operations=[migrations.RunSQL(SQL,'DROP TRIGGER protect_posted_bill_allocation ON contracts_billallocation; DROP FUNCTION bridgelink_posted_bill_allocation();')]
