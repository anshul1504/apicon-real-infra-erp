"""Install the IT helpdesk (IT_SUPPORT role, grants, access-request approval route) without touching users or data."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Sync IT helpdesk role, grants and the ACR approval route.'

    def handle(self, *args, **options):
        from helpdesk.integration import sync
        sync()
        self.stdout.write(self.style.SUCCESS('Helpdesk access synced; users, tickets and assignments retained.'))
