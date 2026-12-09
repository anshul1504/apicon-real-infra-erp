"""Install delivered Sales & Client Billing authority without resetting users, passwords or transactions."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync SL-01–07 grants and missing approval routes (SO, JMR, RAB, CCB, CRC, CRV).'

    def handle(self, *args, **options):
        from sales.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Sales & client billing access synced; accounts and transactions retained.'))
