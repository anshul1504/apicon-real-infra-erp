from django.db import migrations
from django.utils import timezone


def baseline(apps,schema_editor):
    Event=apps.get_model('procurement','StockReservationEvent')
    for model_name in ['MaterialIssue','PurchaseReturn','MaterialTransfer']:
        Model=apps.get_model('procurement',model_name)
        states=['reserved'] if model_name=='MaterialIssue' else ['draft','returned','in_review','approved']
        for doc in Model.objects.filter(status__in=states).iterator():
            rows=[(doc.pk,doc.lot_id,'accepted',doc.qty)] if model_name=='MaterialIssue' else [(l.pk,l.lot_id,getattr(l,'condition','accepted'),l.qty) for l in doc.lines.all()]
            for line,lot,condition,qty in rows:
                Event.objects.create(lot_id=lot,condition=condition,qty=qty,source_type=Model._meta.label_lower,
                    source_id=doc.pk,source_line_id=line,source_key=f'baseline:{line}:{condition}',actor_id=doc.updated_by_id or doc.created_by_id)
    apps.get_model('procurement','ReservationHistoryEpoch').objects.create(id=1,started_at=timezone.now())


SQL='''
CREATE TRIGGER immutable_reservation_event BEFORE UPDATE OR DELETE ON procurement_stockreservationevent
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE TRIGGER immutable_reservation_epoch BEFORE UPDATE OR DELETE ON procurement_reservationhistoryepoch
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE TRIGGER immutable_statement_row BEFORE UPDATE OR DELETE ON procurement_stockstatementrow
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE TRIGGER immutable_statement_movement BEFORE UPDATE OR DELETE ON procurement_stockstatementmovement
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE FUNCTION bridgelink_sealed_stock_statement() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'posted' THEN
        RAISE EXCEPTION 'Saved stock statements are immutable; generate a new snapshot';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER sealed_stock_statement BEFORE UPDATE OR DELETE ON procurement_stockstatement
FOR EACH ROW EXECUTE FUNCTION bridgelink_sealed_stock_statement();
'''
REVERSE='''
DROP TRIGGER sealed_stock_statement ON procurement_stockstatement;
DROP FUNCTION bridgelink_sealed_stock_statement();
DROP TRIGGER immutable_statement_movement ON procurement_stockstatementmovement;
DROP TRIGGER immutable_statement_row ON procurement_stockstatementrow;
DROP TRIGGER immutable_reservation_epoch ON procurement_reservationhistoryepoch;
DROP TRIGGER immutable_reservation_event ON procurement_stockreservationevent;
'''


class Migration(migrations.Migration):
    dependencies=[('procurement','0015_reservationhistoryepoch_stockstatement_and_more')]
    operations=[migrations.RunPython(baseline,migrations.RunPython.noop),migrations.RunSQL(SQL,REVERSE)]
