from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("procurement", "0031_mr_line_usage")]

    operations = [
        migrations.AddField(model_name="indentline", name="spec", field=models.CharField(blank=True, max_length=500)),
    ]
