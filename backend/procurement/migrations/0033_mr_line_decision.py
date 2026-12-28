from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("procurement", "0032_indent_line_spec")]
    operations = [
        migrations.AddField("materialrequestline", "decision", models.CharField(blank=True, max_length=10, choices=[("approved", "Approved"), ("waiting", "Waiting approval"), ("rejected", "Rejected")])),
        migrations.AddField("materialrequestline", "decision_note", models.CharField(blank=True, max_length=200)),
    ]
