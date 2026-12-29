import uuid
from decimal import Decimal

import django.db.models.deletion
from django.db import migrations, models


def backfill(apps, schema_editor):
    """Seed history from records that already exist: opened quotes, every released PO revision snapshot, posted bills.
    Uses today's masters only for documents that predate the ledger (documented in plan §11)."""
    # fresh database: nothing to backfill, and the live models may carry columns added by later migrations
    if not any(apps.get_model('procurement', m).objects.exists() for m in ('Rfq', 'PurchaseOrder', 'MaterialBill')):
        return
    from procurement import models as live
    from procurement.rates import record_bill, record_po, record_quote
    from procurement.rfqs import counts_for_opening
    for rfq in live.Rfq.objects.exclude(status__in=['draft', 'published']).exclude(opened_at__isnull=True):
        for q in rfq.quotations.filter(is_current=True):
            if counts_for_opening(q):record_quote(q)
    for p in live.PurchaseOrder.objects.filter(status__in=['released', 'amending', 'closed']):
        record_po(p)
    for b in live.MaterialBill.objects.filter(status__in=['posted', 'reversed']):
        record_bill(b)


class Migration(migrations.Migration):
    dependencies = [('procurement', '0022_grn_conversion_snapshot'), ('masters', '0002_bin_created_at_bin_updated_at_bin_version_and_more'), ('vendors', '0001_initial'), ('core', '0006_legalentity_city_legalentity_country_and_more')]
    operations = [
        migrations.CreateModel(
            name='MaterialRate',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('kind', models.CharField(choices=[('quoted', 'Quoted'), ('ordered', 'Ordered'), ('invoiced', 'Invoiced')], max_length=10)),
                ('resource', models.CharField(max_length=40)),
                ('source_id', models.UUIDField()),
                ('source_line_id', models.UUIDField()),
                ('document_no', models.CharField(max_length=60)),
                ('revision', models.PositiveIntegerField(default=0)),
                ('effective_date', models.DateField()),
                ('currency', models.CharField(default='INR', max_length=3)),
                ('fx_rate', models.DecimalField(decimal_places=4, default=Decimal('1'), max_digits=12)),
                ('fx_at', models.DateTimeField()),
                ('source_rate', models.DecimalField(decimal_places=4, max_digits=18)),
                ('base_factor', models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ('rate_base_inr', models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ('qty_base', models.DecimalField(blank=True, decimal_places=3, max_digits=18, null=True)),
                ('tax_pct', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=5)),
                ('freight_inr', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=18)),
                ('basis', models.CharField(blank=True, max_length=500)),
                ('source_key', models.CharField(max_length=150, unique=True)),
                ('recorded_at', models.DateTimeField(auto_now_add=True)),
                ('base_uom', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='masters.uom')),
                ('entity', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.legalentity')),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='rate_history', to='masters.item')),
                ('org', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.organisation')),
                ('project', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.project')),
                ('source_uom', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='masters.uom')),
                ('vendor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='rate_history', to='vendors.vendor')),
            ],
            options={'ordering': ['-effective_date', '-recorded_at'], 'indexes': [models.Index(fields=['entity', 'item', 'effective_date'], name='procurement_entity__rate_idx')]},
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
