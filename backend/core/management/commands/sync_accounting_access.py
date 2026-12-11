"""Install delivered accounting authority without resetting users, passwords, books or transactions."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync accounting grants and missing approval routes (GLA, PPM, JV).'

    def handle(self, *args, **options):
        from accounting.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Accounting access synced; books and transactions retained.'))
