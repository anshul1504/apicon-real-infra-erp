"""PR-15: give pre-existing unclassified attachments the default type of their owning record (data only)."""
from django.db import migrations

DEFAULTS = {'procurement.gateentry': 'photo', 'procurement.qualityinspection': 'test_certificate', 'procurement.materialbill': 'invoice',
            'procurement.purchasereturncredit': 'credit_note'}


def forwards(apps, schema_editor):
    FileObject = apps.get_model('files', 'FileObject')
    for owner, doc_type in DEFAULTS.items():
        FileObject.objects.filter(owner_type=owner, doc_type='').update(doc_type=doc_type)
    FileObject.objects.filter(doc_type='').update(doc_type='other')


class Migration(migrations.Migration):
    dependencies = [('files', '0005_document_revisions_and_approval_evidence')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
