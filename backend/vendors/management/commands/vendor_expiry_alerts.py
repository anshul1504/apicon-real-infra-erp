from django.core.management.base import BaseCommand
from vendors.governance import generate_alerts
class Command(BaseCommand):
    help='Generate idempotent current vendor document expiry alerts into the transactional outbox.'
    def handle(self,*args,**kwargs):self.stdout.write(str(generate_alerts()))
