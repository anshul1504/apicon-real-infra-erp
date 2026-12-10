"""Install delivered HR authority without resetting users, passwords or transactions."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync HR grants and missing approval routes (EMP, ECH, SEP, EDC, TRF, VAC, OFR).'

    def handle(self, *args, **options):
        from hr.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('HR access synced; accounts and transactions retained.'))
