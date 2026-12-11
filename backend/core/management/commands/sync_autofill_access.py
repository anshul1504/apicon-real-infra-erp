"""Install the AUTO-05 data-entry metrics grant without touching users or data."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync data-entry (AUTO-01..05) grants.'

    def handle(self, *args, **options):
        from autofill.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Data-entry metrics access synced.'))
