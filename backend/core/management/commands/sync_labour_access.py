"""Install delivered Labour Management authority without resetting users, passwords or transactions."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync LB-01–07 grants and missing approval routes (LTR, LBW, LRT, LAT, LWR, LPB).'

    def handle(self, *args, **options):
        from labour.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Labour access synced; accounts and transactions retained.'))
