"""Track holds alongside the owning atomic command, preserving quantity amendments and releases."""
from decimal import Decimal
from django.db.models import Sum
from .models import MaterialIssue, PurchaseReturn, MaterialTransfer, StockReservationEvent

RESERVING=('draft','returned','in_review','approved')


def capture(doc,user):
    if isinstance(doc,MaterialIssue):
        rows=[(doc.pk,doc.lot_id,'accepted',doc.qty if doc.status=='reserved' else Decimal('0'))]
    elif isinstance(doc,PurchaseReturn):
        rows=[(l.pk,l.lot_id,l.condition,l.qty if doc.status in RESERVING else Decimal('0')) for l in doc.lines.all()]
    elif isinstance(doc,MaterialTransfer):
        rows=[(l.pk,l.lot_id,'accepted',l.qty if doc.status in RESERVING else Decimal('0')) for l in doc.lines.all()]
    else:return
    totals={(e['source_line_id'],e['lot_id'],e['condition']):e['qty'] for e in StockReservationEvent.objects.filter(
        source_type=doc._meta.label_lower,source_id=doc.pk).values('source_line_id','lot_id','condition').annotate(qty=Sum('qty'))}
    for line,lot,condition,current in rows:
        delta=current-totals.pop((line,lot,condition),Decimal('0'))
        if delta:
            StockReservationEvent.objects.create(lot_id=lot,condition=condition,qty=delta,source_type=doc._meta.label_lower,
                source_id=doc.pk,source_line_id=line,source_key=f'{doc._meta.label_lower}:{doc.pk}:{doc.version}:{line}:{condition}',actor=user)
    # Source batches are normally fixed; release any removed line instead of retaining an orphaned hold.
    for (line,lot,condition),qty in totals.items():
        if qty:
            StockReservationEvent.objects.create(lot_id=lot,condition=condition,qty=-qty,source_type=doc._meta.label_lower,
                source_id=doc.pk,source_line_id=line,source_key=f'{doc._meta.label_lower}:{doc.pk}:{doc.version}:{line}:{condition}:release',actor=user)
