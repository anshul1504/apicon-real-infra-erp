"""Install delivered quality authority without resetting users, passwords or transactions."""
from django.core.management.base import BaseCommand
from django.db import transaction


class Command(BaseCommand):
    help='Sync QC, snag and bridge QA grants, missing approval routes and scoped site QR actions.'

    @transaction.atomic
    def handle(self, *args, **options):
        from quality.integration import sync as inspections
        from snags.integration import sync as snags
        from bridge_quality.integration import sync as bridge
        from qr.models import QrActionRoute
        for sync in (inspections, snags, bridge):
            sync()
        for key, label, route, resource in [
            ('quality-inspection', 'New activity inspection', '/quality/checklists/new', 'qc_inspection'),
            ('quality-snag', 'Raise issue / snag', '/quality/snags/new', 'quality_snag'),
        ]:
            # Preserve administrator-managed routing when it already exists.
            QrActionRoute.objects.get_or_create(key=key, defaults={
                'label': label, 'web_route': route, 'resource': resource,
                'action': 'create_draft', 'icon': 'CheckSquareOutlined', 'sort': 75})
        self.stdout.write(self.style.SUCCESS('QC, snags and bridge QA access synced; accounts and existing routes retained.'))
