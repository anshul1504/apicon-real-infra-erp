from decimal import Decimal
from django.db import migrations


def migrate_origins(apps,schema_editor):
    QI=apps.get_model('procurement','QualityInspection');Event=apps.get_model('procurement','ReceiptAcceptanceEvent')
    Audit=apps.get_model('core','AuditEvent');Outbox=apps.get_model('core','OutboxEvent');Stock=apps.get_model('procurement','StockEvent')
    initial={str(e.payload.get('id')) for e in Outbox.objects.filter(topic='raw_material_qc.pending')}
    explicit={e.object_id:e.action.rsplit('.',1)[-1] for e in Audit.objects.filter(object_type='procurement.qualityinspection',action__in=['raw_material_qc.return_inspection','raw_material_qc.transfer_inspection'])}
    pending=[];positive={}
    for obj in QI.objects.select_related('lot__receipt_line').order_by('created_at','pk'):
        kind='unknown';pool=obj.sampled_qty
        if explicit.get(str(obj.pk))=='return_inspection':kind='return'
        elif explicit.get(str(obj.pk))=='transfer_inspection':kind='transfer'
        elif str(obj.pk) in initial and obj.lot.receipt_line_id:
            kind='grn';base=Stock.objects.filter(source_key=f'grn:{obj.lot.receipt_line_id}').first();pool=base.qty if base else obj.sampled_qty
        elif obj.supersedes_id:pending.append(obj)
        obj.source_kind=kind;obj.source_pool_qty=pool;obj.save(update_fields=['source_kind','source_pool_qty'])
    # Held reviews inherit only proved parent origin and cannot exceed that parent's own held pool.
    for _ in range(len(pending)+1):
        left=[];changed=False
        for obj in pending:
            parent=QI.objects.get(pk=obj.supersedes_id)
            if parent.source_kind=='unknown':left.append(obj);continue
            if obj.sampled_qty<=parent.held_qty:
                obj.source_kind=parent.source_kind;obj.save(update_fields=['source_kind']);changed=True
        pending=left
        if not changed:break
    for obj in QI.objects.filter(source_kind='grn',status='posted',accepted_qty__gt=0).select_related('lot__receipt_line').order_by('created_at','pk'):
        line_id=obj.lot.receipt_line_id
        if not line_id:continue
        base=Stock.objects.filter(source_key=f'grn:{line_id}').first()
        accepted=Stock.objects.filter(source_key=f'qc:{obj.pk}:accepted').first()
        if not base or not accepted or accepted.qty!=obj.accepted_qty or positive.get(line_id,Decimal('0'))+obj.accepted_qty>base.qty:
            obj.source_kind='unknown';obj.save(update_fields=['source_kind']);continue
        positive[line_id]=positive.get(line_id,Decimal('0'))+obj.accepted_qty
        Event.objects.create(receipt_line_id=line_id,inspection=obj,qty=obj.accepted_qty,kind='qa_accept',source_key=f'qa_accept:{obj.pk}',actor_id=obj.updated_by_id or obj.created_by_id)
    Lot=apps.get_model('procurement','StockLot');ReturnLine=apps.get_model('procurement','PurchaseReturnLine')
    for line in ReturnLine.objects.filter(condition='accepted',purchase_return__status='dispatched').select_related('lot','purchase_return'):
        root=line.lot;seen=set()
        while root.parent_lot_id and root.pk not in seen:
            seen.add(root.pk);root=Lot.objects.get(pk=root.parent_lot_id)
        if root.receipt_line_id:
            Event.objects.create(receipt_line_id=root.receipt_line_id,return_line=line,qty=-line.qty,kind='supplier_return',source_key=f'supplier_return:{line.pk}',actor_id=line.purchase_return.updated_by_id)


SQL='''
CREATE TRIGGER immutable_receipt_acceptance BEFORE UPDATE OR DELETE ON procurement_receiptacceptanceevent
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE TRIGGER immutable_bill_match BEFORE UPDATE OR DELETE ON procurement_materialbillmatch
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
CREATE TRIGGER immutable_procurement_ap BEFORE UPDATE OR DELETE ON procurement_procurementapevent
FOR EACH ROW EXECUTE FUNCTION bridgelink_immutable_stock_event();
'''
REVERSE='''DROP TRIGGER immutable_procurement_ap ON procurement_procurementapevent;
DROP TRIGGER immutable_bill_match ON procurement_materialbillmatch;
DROP TRIGGER immutable_receipt_acceptance ON procurement_receiptacceptanceevent;'''


class Migration(migrations.Migration):
    dependencies=[('procurement','0018_invoicematchpolicy_qualityinspection_source_kind_and_more')]
    operations=[migrations.RunPython(migrate_origins,migrations.RunPython.noop),migrations.RunSQL(SQL,REVERSE)]
