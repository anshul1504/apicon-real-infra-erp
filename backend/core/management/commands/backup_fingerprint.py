"""NFR-04 restore drill: print a JSON fingerprint of the books, stock, evidence and outbox so a restored copy can be reconciled
against the source before writes are reopened. Run against another database with POSTGRES_DB=<name> in the environment.

  python manage.py backup_fingerprint            # current DB
  python manage.py backup_fingerprint --check    # also exit 1 if the books do not balance or evidence is missing
"""
import json
import sys

from django.core.management.base import BaseCommand
from django.db.models import Count, Q, Sum


class Command(BaseCommand):
    help = 'Fingerprint journals, stock, evidence and outbox for backup / restore reconciliation.'

    def add_arguments(self, parser):
        parser.add_argument('--check', action='store_true')

    def handle(self, *args, **o):
        from accounting.models import Voucher, VoucherLine
        from core.models import AuditEvent, OutboxEvent
        from files.models import FileObject
        from procurement.models import StockEvent
        lines = VoucherLine.objects.filter(voucher__status='posted').aggregate(dr=Sum('debit'), cr=Sum('credit'), n=Count('id'))
        unbalanced = [v.document_no for v in Voucher.objects.filter(status='posted') if v.debit_total != v.credit_total][:20]
        stock = {r['condition']: str(r['q'] or 0) for r in StockEvent.objects.values('condition').annotate(q=Sum('qty')).order_by('condition')}
        files = FileObject.objects.filter(status='complete', is_removed=False)
        no_key = files.filter(Q(storage_key='') | Q(storage_key__isnull=True)).count()
        outbox = {'total': OutboxEvent.objects.count(), 'pending': OutboxEvent.objects.filter(processed_at__isnull=True, dead=False).count(),
                  'dead': OutboxEvent.objects.filter(dead=True).count()}
        fp = {
            'journals': {'posted': Voucher.objects.filter(status='posted').count(), 'lines': lines['n'], 'debit': str(lines['dr'] or 0), 'credit': str(lines['cr'] or 0),
                         'unbalanced': unbalanced},
            'stock': {'events': StockEvent.objects.count(), 'qtyByCondition': stock},
            'evidence': {'files': files.count(), 'bytes': files.aggregate(s=Sum('size'))['s'] or 0, 'missingStorageKey': no_key},
            'outbox': outbox,
            'audit': {'events': AuditEvent.objects.count(), 'lastId': AuditEvent.objects.order_by('-id').values_list('id', flat=True).first()},
        }
        self.stdout.write(json.dumps(fp, sort_keys=True))
        if o['check'] and (unbalanced or (lines['dr'] or 0) != (lines['cr'] or 0) or no_key):
            sys.exit(1)
