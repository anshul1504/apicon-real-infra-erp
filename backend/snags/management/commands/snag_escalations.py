from django.core.management.base import BaseCommand
from snags.services import escalate

class Command(BaseCommand):
    help='Queue deduplicated overdue snag notices; never fabricates external delivery.'
    def handle(self,*args,**options):self.stdout.write(str(escalate()))
