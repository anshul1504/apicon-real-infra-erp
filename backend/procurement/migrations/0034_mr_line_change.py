import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("procurement", "0033_mr_line_decision"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField("materialrequestline", "decided_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
        migrations.AddField("materialrequestline", "approved_spec", models.CharField(blank=True, max_length=300)),
        migrations.AddField("materialrequestline", "proposed_qty", models.DecimalField(blank=True, decimal_places=3, max_digits=18, null=True)),
        migrations.AddField("materialrequestline", "proposed_spec", models.CharField(blank=True, max_length=300)),
        migrations.AddField("materialrequestline", "proposed_note", models.CharField(blank=True, max_length=200)),
        migrations.AddField("materialrequestline", "proposed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
    ]
