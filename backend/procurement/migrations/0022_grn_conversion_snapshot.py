from decimal import Decimal

from django.db import migrations, models


def backfill(apps, schema_editor):
    """Freeze the factor already applied at posting: base qty of the GRN stock event ÷ purchase-UOM qty."""
    Line = apps.get_model('procurement', 'GoodsReceiptLine')
    Event = apps.get_model('procurement', 'StockEvent')
    for ln in Line.objects.filter(base_factor__isnull=True).iterator():
        ev = Event.objects.filter(source_key=f'grn:{ln.pk}').first()
        if not ev or not ln.qty:
            continue
        Line.objects.filter(pk=ln.pk).update(base_qty=ev.qty, base_factor=(ev.qty / ln.qty).quantize(Decimal('0.000001')))


class Migration(migrations.Migration):
    dependencies = [('procurement', '0021_pending_snapshots')]
    operations = [
        migrations.AddField('goodsreceiptline', 'base_factor', models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
        migrations.AddField('goodsreceiptline', 'base_qty', models.DecimalField(blank=True, decimal_places=3, max_digits=18, null=True)),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
