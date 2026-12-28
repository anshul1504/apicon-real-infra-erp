from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("procurement", "0030_mr_line_spec")]

    operations = [
        migrations.AddField(model_name="materialrequestline", name="usage",
                            field=models.CharField(blank=True, max_length=16, choices=[("consumable", "Consumable"), ("non_consumable", "Non-consumable / returnable")])),
    ]
