from django.core.management.base import BaseCommand
from vendors.integration import sync
class Command(BaseCommand):
    help='Sync vendor grants and missing workflows only; preserve accounts and configured routes.'
    def handle(self,*args,**kwargs):
        sync();self.stdout.write(self.style.SUCCESS('Vendor grants/templates synced; accounts and transactions preserved.'))
