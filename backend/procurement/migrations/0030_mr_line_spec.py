from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("procurement", "0029_mr_line_size_grade")]

    operations = [
        migrations.AddField(model_name="materialrequestline", name="spec",
                            field=models.CharField(blank=True, max_length=300)),
    ]
