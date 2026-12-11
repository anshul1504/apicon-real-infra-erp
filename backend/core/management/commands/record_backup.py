"""Called by the nightly backup job: `manage.py record_backup --status ok --size 123 --location s3://… [--restore-tested]`.
The System health dashboard (IT-04) flags a failed, stale (> 26 h) or missing backup."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Record the outcome of a backup run for the health dashboard.'

    def add_arguments(self, parser):
        parser.add_argument('--status', choices=['ok', 'failed'], required=True)
        parser.add_argument('--kind', default='database')
        parser.add_argument('--size', type=int)
        parser.add_argument('--location', default='')
        parser.add_argument('--note', default='')
        parser.add_argument('--restore-tested', action='store_true')

    def handle(self, *args, **o):
        from helpdesk.models import BackupRun
        r = BackupRun.objects.create(status=o['status'], kind=o['kind'][:20], size_bytes=o['size'], location=o['location'][:300],
                                     note=o['note'][:500], restore_tested=o['restore_tested'])
        self.stdout.write(self.style.SUCCESS(f'Backup run {r.pk} recorded ({r.status}).'))
