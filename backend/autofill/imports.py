"""AUTO-02 spreadsheet import with dry run.

* The dry run executes the real create service for every row inside one transaction that is always rolled back, so the
  user sees exactly the errors a commit would hit (duplicates inside the file included) and nothing is written.
* Commit needs the same file again (checksum must match the validated job): no raw identity numbers are kept server-side.
* Every row has a keyed fingerprint; a row already created by an earlier import of the same kind/project is skipped
  as `duplicate`, so a corrected file can be re-run without creating the successful rows twice.
"""
import csv
import hashlib
import hmac
import io
import json
import re
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from core.services import DomainError, audit
from iam.authz import Authz

from .models import IMPORT_KINDS, ImportJob, ImportRow

MAX_ROWS = 2000
MAX_BYTES = 5 * 1024 * 1024


class _Rollback(Exception):
    pass


class Exists(Exception):
    """The record is already in BridgeLink: the row is skipped, not an error."""
    def __init__(self, ref=''):
        super().__init__(ref)
        self.ref = str(ref)


def _norm_header(h):
    return re.sub(r'[^a-z0-9]', '', str(h or '').strip().lower())


def read_table(filename, content):
    """CSV (UTF-8, Excel 'CSV UTF-8') or .xlsx first sheet → list of {header: value} dicts."""
    if len(content) > MAX_BYTES: raise DomainError('File is larger than 5 MB; split it', code='FILE_TOO_LARGE', field_errors={'file': ['Too large']})
    name = (filename or '').lower()
    if name.endswith('.xlsx'):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except ImportError:
            raise DomainError('Excel import is not installed on this server; save the sheet as CSV', code='XLSX_UNAVAILABLE', status=503)
        except Exception:
            raise DomainError('Could not read this Excel file', code='BAD_FILE', field_errors={'file': ['Unreadable']})
        rows = [['' if c is None else (c.isoformat()[:10] if hasattr(c, 'isoformat') else str(c)) for c in r] for r in wb.worksheets[0].iter_rows(values_only=True)]
    elif name.endswith('.csv') or name.endswith('.txt'):
        try: text = content.decode('utf-8-sig')
        except UnicodeDecodeError: raise DomainError('Save the file as CSV UTF-8', code='BAD_ENCODING', field_errors={'file': ['Not UTF-8']})
        rows = list(csv.reader(io.StringIO(text)))
    else:
        raise DomainError('Upload a .csv or .xlsx file', code='BAD_FILE', field_errors={'file': ['Unsupported type']})
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows: raise DomainError('The file is empty', code='EMPTY_FILE', field_errors={'file': ['Empty']})
    head = [_norm_header(h) for h in rows[0]]
    if len(rows) - 1 > MAX_ROWS: raise DomainError(f'At most {MAX_ROWS} rows per file', code='TOO_MANY_ROWS', field_errors={'file': ['Too many rows']})
    return [{head[i]: str(v).strip() for i, v in enumerate(r) if i < len(head) and head[i]} for r in rows[1:]]


def _yes(v): return str(v or '').strip().lower() in ('y', 'yes', 'true', '1', 'haan', 'ha')


def _date(v):
    from datetime import date, datetime
    v = str(v or '').strip()
    if not v: return None
    for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%d/%m/%Y', '%d.%m.%Y'):
        try: return datetime.strptime(v, fmt).date()
        except ValueError: pass
    raise DomainError('Invalid date', field_errors={'date': [f'"{v}" is not a date (use YYYY-MM-DD or DD-MM-YYYY)']})


# ---- kinds -------------------------------------------------------------------------------------------------------
class ItemKind:
    label = 'Item catalogue'
    columns = [('code', True, 'Unique item code, e.g. CEM-OPC53'), ('name', True, 'Item name'), ('uom', True, 'Base unit code, e.g. BAG, MT, CUM'),
               ('category', False, 'Existing item category name'), ('hsn', False, 'HSN code (4–8 digits)'), ('lottracked', False, 'yes / no')]
    sensitive = []

    def allowed(self, user, authz, job):
        # items are a corporate master: super admin, or a role allowed to add items in Item master (ITM-01)
        return authz.has_any_role('SUPER_ADMIN') or any(r == 'item' and a in ('create', 'administer') for (_ro, r, a) in authz.grants)

    def create(self, user, authz, job, r):
        from masters.models import Item, ItemCategory, Uom
        errs = {}
        code, name = r.get('code', '').upper(), r.get('name', '')
        if not code: errs['code'] = ['Required']
        elif not re.fullmatch(r'[A-Z0-9][A-Z0-9\-_/.]{0,29}', code): errs['code'] = ['Letters, digits and - _ / . only (max 30)']
        if not name: errs['name'] = ['Required']
        uom = Uom.objects.filter(org_id=user.org_id, code__iexact=r.get('uom', ''), is_active=True).first() if r.get('uom') else None
        if not uom: errs['uom'] = ['Unknown unit' if r.get('uom') else 'Required']
        cat = None
        if r.get('category'):
            cat = ItemCategory.objects.filter(org_id=user.org_id, name__iexact=r['category']).first()
            if not cat: errs['category'] = ['Unknown category']
        hsn = re.sub(r'\s', '', r.get('hsn', ''))
        if hsn and not re.fullmatch(r'\d{4,8}', hsn): errs['hsn'] = ['4–8 digits']
        if code and Item.objects.filter(org_id=user.org_id, code__iexact=code).exists(): errs['code'] = ['An item with this code already exists']
        if errs: raise DomainError('Row has errors', field_errors=errs)
        it = Item.objects.create(org_id=user.org_id, code=code, name=name[:200], base_uom=uom, category=cat, hsn_code=hsn, lot_tracked=_yes(r.get('lottracked')))
        return it.pk, it.code


class WorkerKind:
    label = 'Labour workers'
    columns = [('name', True, 'Worker full name'), ('idtype', True, 'aadhaar / voter_id / driving_licence / other'), ('idnumber', True, 'Identity number (only last 4 digits are stored)'),
               ('trade', True, 'Trade code, e.g. MSN'), ('contractor', False, 'Contractor vendor number, e.g. VND/APC/2026-27/00012; blank = departmental'),
               ('site', False, 'Site code of the project'), ('fathername', False, ''), ('gender', False, 'male / female / other'), ('birthyear', False, 'e.g. 1992'),
               ('mobile', False, '10-digit mobile'), ('paymode', False, 'bank / upi / cash'), ('banklast4', False, 'Last 4 digits only'), ('ifsc', False, ''),
               ('upiid', False, ''), ('inductionon', False, 'Safety induction date'), ('inductionvalidto', False, ''), ('bocwregno', False, ''), ('bocwvalidto', False, ''),
               ('pfapplicable', False, 'yes / no'), ('uan', False, '12 digits'), ('esiapplicable', False, 'yes / no')]
    sensitive = ['idnumber']

    def allowed(self, user, authz, job):
        return bool(job.project_id) and authz.check('labour_worker', 'create_draft', entity_id=job.project.entity_id, project_id=job.project_id).allowed

    def create(self, user, authz, job, r):
        from core.models import Project, Site
        from labour import services as lsvc
        from labour.models import LabourTrade
        from vendors.models import Vendor
        from django.db.models import Q
        errs = {}
        project = job.project
        if project is None:  # go-live workbook: the project is a column
            project = Project.objects.filter(org_id=user.org_id, code__iexact=r.get('project', '')).first() if r.get('project') else None
            if not project: raise DomainError('Row has errors', field_errors={'project': ['Unknown project code' if r.get('project') else 'Required']})
            if not authz.check('labour_worker', 'create_draft', entity_id=project.entity_id, project_id=project.pk).allowed:
                raise DomainError('You cannot add workers to this project', code='FORBIDDEN', field_errors={'project': ['Not permitted']})
        trade = LabourTrade.objects.filter(org_id=user.org_id, code__iexact=r.get('trade', '')).first() if r.get('trade') else None
        if not trade: errs['trade'] = ['Unknown trade code' if r.get('trade') else 'Required']
        contractor = None
        if r.get('contractor'):
            contractor = Vendor.objects.filter(Q(document_no__iexact=r['contractor']) | Q(legal_name__iexact=r['contractor']), org_id=user.org_id).first()
            if not contractor: errs['contractor'] = ['Unknown contractor number']
        site = None
        if r.get('site'):
            site = Site.objects.filter(project=project, code__iexact=r['site']).first()
            if not site: errs['site'] = ['Not a site of this project']
        d = {'name': r.get('name', ''), 'id_type': r.get('idtype', '').lower(), 'id_number': r.get('idnumber', ''), 'trade': trade, 'contractor': contractor, 'site': site,
             'father_name': r.get('fathername', ''), 'gender': r.get('gender', '').lower(), 'mobile': r.get('mobile', ''), 'pay_mode': (r.get('paymode') or 'bank').lower(),
             'bank_last4': r.get('banklast4', ''), 'ifsc': r.get('ifsc', ''), 'upi_id': r.get('upiid', ''), 'bocw_reg_no': r.get('bocwregno', ''),
             'pf_applicable': _yes(r.get('pfapplicable')), 'uan': r.get('uan', ''), 'esi_applicable': _yes(r.get('esiapplicable'))}
        if r.get('birthyear'):
            try: d['birth_year'] = int(Decimal(r['birthyear']))
            except (InvalidOperation, ValueError): errs['birthYear'] = ['Not a year']
        for col, key in (('inductionon', 'induction_on'), ('inductionvalidto', 'induction_valid_to'), ('bocwvalidto', 'bocw_valid_to')):
            try: d[key] = _date(r.get(col))
            except DomainError: errs[key] = ['Invalid date']
        if errs: raise DomainError('Row has errors', field_errors=errs)
        w = lsvc.worker_create(user, authz, project, d)
        return w.pk, w.document_no


class VendorPriceKind:
    label = 'Vendor price list'
    columns = [('vendor', True, 'Vendor legal name, GSTIN or vendor number'), ('item', True, 'Item code or exact item name'),
               ('rate', True, 'Rate in ₹ before GST, e.g. 1029 or 1029/-'), ('unit', False, 'Unit code; blank = item base unit'),
               ('gst', False, 'GST %, e.g. 18'), ('brand', False, 'Make / brand quoted'), ('validfrom', False, 'Date; blank = today'),
               ('validto', False, 'Date; blank = open'), ('remarks', False, '')]
    sensitive = []

    def allowed(self, user, authz, job):
        return any(r == 'vendor_price' and a in ('create', 'administer') for (_ro, r, a) in authz.grants)

    def create(self, user, authz, job, r):
        from django.db.models import Q
        from django.utils import timezone
        from masters.models import Item, Uom
        from procurement.models import VendorPrice
        from procurement.vendor_price_api import parse_rate, supersede
        from vendors.models import Vendor
        errs, org = {}, user.org
        v = (r.get('vendor') or '').strip()
        vendor = Vendor.objects.filter(Q(legal_name__iexact=v) | Q(gstin__iexact=v) | Q(document_no__iexact=v) | Q(trade_name__iexact=v), org=org).exclude(status='rejected').first() if v else None
        if not vendor: errs['vendor'] = ['Unknown vendor' if v else 'Required']
        i = (r.get('item') or '').strip()
        item = (Item.objects.filter(org=org, code__iexact=i, is_active=True).first() or Item.objects.filter(org=org, name__iexact=i, is_active=True).first()) if i else None
        if not item: errs['item'] = ['Unknown item' if i else 'Required']
        rate = parse_rate(r.get('rate'))
        if not rate: errs['rate'] = ['Not a rate']
        uom = item.base_uom if item else None
        if r.get('unit'):
            uom = Uom.objects.filter(org=org, code__iexact=r['unit'], is_active=True).first()
            if not uom: errs['unit'] = ['Unknown unit']
        gst = None
        if r.get('gst'):
            try:
                gst = Decimal(str(r['gst']).replace('%', '').strip())
                if not (0 <= gst <= 28): raise InvalidOperation
            except (InvalidOperation, ValueError): errs['gst'] = ['0–28']
        vf = vt = None
        try: vf = _date(r.get('validfrom'))
        except DomainError: errs['validfrom'] = ['Invalid date']
        try: vt = _date(r.get('validto'))
        except DomainError: errs['validto'] = ['Invalid date']
        vf = vf or timezone.localdate()
        if vt and vt < vf: errs['validto'] = ['Before valid from']
        if errs: raise DomainError('Row has errors', field_errors=errs)
        if VendorPrice.objects.filter(org=org, vendor=vendor, item=item, uom=uom, rate=rate, is_active=True).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=vf)).exists():
            raise Exists(f'{vendor.legal_name} · {item.code}')
        supersede(org, vendor, item, uom, vf, user)
        p = VendorPrice.objects.create(org=org, vendor=vendor, item=item, uom=uom, rate=rate, gst_pct=gst, brand=(r.get('brand') or '')[:120],
                                       valid_from=vf, valid_to=vt, remarks=(r.get('remarks') or '')[:300], source='import', created_by=user, updated_by=user)
        return p.pk, f'{item.code} · {vendor.legal_name[:40]}'


KINDS = {'items': ItemKind(), 'labour_workers': WorkerKind(), 'vendor_prices': VendorPriceKind()}


def template_csv(kind):
    k = KINDS.get(kind)
    if not k: raise Http404
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([c for c, _, _ in k.columns])
    w.writerow([('required' if req else 'optional') + (f': {hint}' if hint else '') for _, req, hint in k.columns])
    return buf.getvalue()


def _fingerprint(job, row):
    body = json.dumps({'kind': job.kind, 'project': str(job.project_id or ''), 'row': {k: str(v).strip().lower() for k, v in sorted(row.items()) if str(v).strip()}},
                      sort_keys=True)
    return hmac.new(settings.SECRET_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()


def _masked(kind, row):
    k = KINDS[kind]
    return {c: (('XXXX' + v[-4:]) if c in k.sensitive and v else v) for c, v in row.items()}


def _errors(e):
    if isinstance(e, DomainError):
        fe = e.field_errors or {}
        if e.message == 'Row has errors':
            return [{'field': f, 'message': '; '.join(str(x) for x in (m if isinstance(m, list) else [m]))} for f, m in fe.items()]
        return [{'field': next(iter(fe), ''), 'message': e.message}]
    from rest_framework.exceptions import APIException
    if isinstance(e, APIException): return [{'field': '', 'message': str(e.detail)}]
    if isinstance(e, Http404): return [{'field': '', 'message': 'Not permitted for this project'}]
    raise e


def _scope(user, kind, project_id):
    from core.models import Project
    if kind not in KINDS: raise DomainError('Unknown import type', field_errors={'kind': [f'One of {", ".join(IMPORT_KINDS)}']})
    project = None
    if project_id:
        project = Project.objects.filter(pk=project_id, org_id=user.org_id).first()
        if not project: raise Http404
    if kind == 'labour_workers' and not project: raise DomainError('Choose the project the workers join', field_errors={'projectId': ['Required']})
    return project


def _process(user, job, rows, commit):
    """Run every row through the real service. Dry run: one outer transaction, always rolled back."""
    authz, k = Authz(user), KINDS[job.kind]
    seen, results = set(), []
    prior = dict(ImportRow.objects.filter(job__org_id=user.org_id, job__kind=job.kind, job__project_id=job.project_id, status='created')
                 .exclude(job=job).values_list('fingerprint', 'record_ref'))

    def run():
        for i, r in enumerate(rows, start=2):  # row 1 is the header in the user's sheet
            fp = _fingerprint(job, r)
            res = {'row_no': i, 'data': _masked(job.kind, r), 'fingerprint': fp, 'errors': [], 'record_id': None, 'record_ref': ''}
            if fp in prior: res.update(status='duplicate', record_ref=prior[fp] or ''); results.append(res); continue
            if fp in seen: res.update(status='duplicate', errors=[{'field': '', 'message': 'Same row appears earlier in this file'}]); results.append(res); continue
            seen.add(fp)
            try:
                with transaction.atomic():
                    pk, ref = k.create(user, authz, job, r)
                res.update(status='created' if commit else 'valid', record_id=pk if commit else None, record_ref=ref if commit else '')
            except Exists as e:
                res.update(status='duplicate', record_ref=e.ref[:120], errors=[{'field': '', 'message': 'Already in BridgeLink'}])
            except Exception as e:  # noqa: BLE001 — converted to row errors; unexpected errors re-raise in _errors
                res.update(status='failed' if commit else 'error', errors=_errors(e))
            results.append(res)

    if commit: run()
    else:
        try:
            with transaction.atomic():
                run(); raise _Rollback
        except _Rollback:
            pass
    return results


def _store(job, results):
    job.rows.all().delete()
    ImportRow.objects.bulk_create([ImportRow(job=job, row_no=r['row_no'], data=r['data'], fingerprint=r['fingerprint'], status=r['status'], errors=r['errors'],
                                             record_id=r['record_id'], record_ref=r['record_ref']) for r in results])
    job.total = len(results)
    job.valid = sum(1 for r in results if r['status'] in ('valid', 'created'))
    job.errors = sum(1 for r in results if r['status'] in ('error', 'failed'))
    job.duplicates = sum(1 for r in results if r['status'] == 'duplicate')
    job.created = sum(1 for r in results if r['status'] == 'created')


def dry_run(user, kind, filename, content, project_id=None):
    project = _scope(user, kind, project_id)
    rows = read_table(filename, content)
    missing = [c for c, req, _ in KINDS[kind].columns if req and rows and c not in rows[0]]
    if missing: raise DomainError(f'Missing column(s): {", ".join(missing)} — download the template', code='MISSING_COLUMNS', field_errors={'file': missing})
    job = ImportJob(org_id=user.org_id, entity=project.entity if project else None, project=project, kind=kind, filename=(filename or '')[:255],
                    file_sha256=hashlib.sha256(content).hexdigest(), created_by=user)
    if not KINDS[kind].allowed(user, Authz(user), job): raise DomainError('You cannot import these records here', code='FORBIDDEN', status=403)
    job.save()
    _store(job, _process(user, job, rows, commit=False))
    job.save()
    audit('import.validated', None, actor=user, org_id=user.org_id, object_type='autofill.importjob', object_id=str(job.pk),
          data={'kind': kind, 'rows': job.total, 'errors': job.errors, 'duplicates': job.duplicates})
    return job


def commit(user, job_id, filename, content):
    with transaction.atomic():
        job = ImportJob.objects.select_for_update().filter(pk=job_id, org_id=user.org_id, created_by=user).first()
        if not job: raise Http404
        if job.status != 'validated': raise DomainError('This import was already committed; upload the corrected file as a new dry run', code='ALREADY_COMMITTED', status=409)
        if hashlib.sha256(content).hexdigest() != job.file_sha256:
            raise DomainError('This is not the file that was checked; run the dry run again', code='FILE_CHANGED', status=409)
        if not KINDS[job.kind].allowed(user, Authz(user), job): raise DomainError('You cannot import these records here', code='FORBIDDEN', status=403)
        results = _process(user, job, read_table(filename, content), commit=True)
        _store(job, results)
        job.status, job.committed_at = 'committed', timezone.now()
        job.save()
        audit('import.committed', None, actor=user, org_id=user.org_id, object_type='autofill.importjob', object_id=str(job.pk),
              data={'kind': job.kind, 'created': job.created, 'failed': job.errors, 'duplicates': job.duplicates})
    return job


def job_out(job, rows=False):
    d = {'id': str(job.pk), 'kind': job.kind, 'kindLabel': KINDS[job.kind].label, 'filename': job.filename, 'status': job.status, 'project': job.project.code if job.project_id else None,
         'total': job.total, 'valid': job.valid, 'errors': job.errors, 'duplicates': job.duplicates, 'created': job.created,
         'createdAt': job.created_at, 'committedAt': job.committed_at, 'by': job.created_by.get_full_name() or job.created_by.email}
    if rows:
        d['rows'] = [{'row': r.row_no, 'status': r.status, 'data': r.data, 'errors': r.errors, 'recordId': str(r.record_id) if r.record_id else None,
                      'recordRef': r.record_ref, 'fingerprint': r.fingerprint[:12]} for r in job.rows.all()]
    return d
