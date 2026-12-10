"""Install delivered Plant & Machinery authority without resetting users, passwords or transactions."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync MC-01–10 grants and missing approval routes (MCH, MSP, MBK, MMR, MLG, MDT, MFI, MRJ, MSV, MWO).'

    def handle(self, *args, **options):
        from plant.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Plant access synced; accounts and transactions retained.'))
