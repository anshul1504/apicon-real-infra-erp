"""Install delivered Asset Management authority without resetting users, passwords or transactions."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync AS-01–06 grants and missing approval routes (AST, AIS, ADS, ADR, AMJ, AVF).'

    def handle(self, *args, **options):
        from assets.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Asset access synced; accounts and transactions retained.'))
