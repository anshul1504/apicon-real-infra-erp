"""Install the Reports → Audit trail grant without touching users or data."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync audit-trail grants.'

    def handle(self, *args, **options):
        from core.audit_api import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Audit-trail access synced.'))
