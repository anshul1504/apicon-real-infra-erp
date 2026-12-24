"""AUTO-06 go-live data workbook: one Excel file with a sheet per department, checked and imported in one go.

* Download: Read me + a sheet per department (company, contracts, EMD/BG, HR incl. insurance / documents / loans, vendors, stores,
  assets & plant, ledgers, BOQ, labour trades / rates / workers) + Lists
  (valid codes). Company and Employees come pre-filled with what BridgeLink already holds, so departments only fill the gaps.
* Check: every sheet runs through the real services in dependency order inside ONE transaction that is always rolled back,
  so a site can refer to a project added two sheets earlier. One ImportJob per sheet records per-row results.
* Import: the same file again (checksum must match); sheets commit in the same order. Re-running a corrected file skips
  rows already imported (row fingerprints) and rows that already exist in BridgeLink.
* Existing records are only filled in: a blank cell never clears a value. Identity numbers are masked in stored rows.
"""
import hashlib
import io
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from core.services import DomainError, audit, business_date, next_document_no
from iam.authz import Authz

from . import imports as im
from .models import ImportJob

BRAND = '465AA3'


def _norm(v): return re.sub(r'[^a-z0-9]', '', str(v or '').lower())
def _code(v): return re.sub(r'[\s\-]+', '_', str(v or '').strip()).upper()
def _low(v): return re.sub(r'[\s\-]+', '_', str(v or '').strip()).lower()


def _money(v, field):
    v = str(v or '').replace(',', '').replace('₹', '').strip()
    if not v: return None
    try: d = Decimal(v)
    except InvalidOperation: raise DomainError('Row has errors', field_errors={field: ['Not a number']})
    if d < 0: raise DomainError('Row has errors', field_errors={field: ['Cannot be negative']})
    return d


def _entity(user, code, field='company'):
    from core.models import LegalEntity
    if not code: raise DomainError('Row has errors', field_errors={field: ['Required']})
    e = LegalEntity.objects.filter(org_id=user.org_id, code__iexact=code.strip(), is_active=True).first()
    if not e: raise DomainError('Row has errors', field_errors={field: [f'Unknown company code "{code}" (see Lists)']})
    return e


def _project(user, code, field='project'):
    from core.models import Project
    p = Project.objects.filter(org_id=user.org_id, code__iexact=(code or '').strip()).first()
    if not p: raise DomainError('Row has errors', field_errors={field: [f'Unknown project code "{code}"' if code else 'Required']})
    return p


def _site(project, code, field='site'):
    from core.models import Site
    if not code: return None
    s = Site.objects.filter(project=project, code__iexact=code.strip()).first()
    if not s: raise DomainError('Row has errors', field_errors={field: [f'Site "{code}" is not a site of {project.code}']})
    return s


def _choice(v, allowed, field, up=True):
    if not v: return ''
    c = _code(v) if up else _low(v)
    if c not in allowed: raise DomainError('Row has errors', field_errors={field: [f'"{v}" is not one of: {", ".join(allowed)}']})
    return c


# ---- sheet kinds ---------------------------------------------------------------------------------------------------------
class CompanyKind:
    label, sheet, dept = 'Company details', 'Company', 'Management / Accounts'
    columns = [('companycode', 'Company code', True, 'Do not change; one row per company'), ('companyname', 'Company name', False, ''),
               ('legaltype', 'Legal type', False, 'Pvt Ltd / LLP / Partnership / Proprietorship'), ('gstin', 'GSTIN', False, '15 characters'),
               ('pan', 'PAN', False, 'ABCDE1234F'), ('cin', 'CIN', False, ''), ('registrationnumber', 'Registration no.', False, ''),
               ('address', 'Registered address', False, ''), ('city', 'City', False, ''), ('state', 'State', False, ''), ('pincode', 'PIN code', False, '6 digits'),
               ('email', 'Email', False, ''), ('phone', 'Phone', False, ''), ('website', 'Website', False, 'https://…')]
    sensitive = []
    FIELDS = {'companyname': 'name', 'legaltype': 'legal_type', 'gstin': 'gstin', 'pan': 'pan', 'cin': 'cin', 'registrationnumber': 'registration_number',
              'address': 'address', 'city': 'city', 'state': 'state', 'pincode': 'pincode', 'email': 'email', 'phone': 'phone', 'website': 'website'}

    def allowed(self, user, authz, job): return authz.has_any_role('SUPER_ADMIN', 'ORG_ADMIN')

    def create(self, user, authz, job, r):
        from django.core.exceptions import ValidationError
        from django.core.validators import EmailValidator, URLValidator
        from vendors.services import GSTIN_RE, PAN_RE
        e = _entity(user, r.get('companycode'), 'companycode')
        errs, changed = {}, []
        for col, f in self.FIELDS.items():
            v = (r.get(col) or '').strip()
            if not v: continue
            if f in ('gstin', 'pan'): v = v.upper()
            if f == 'gstin' and not GSTIN_RE.match(v): errs[col] = ['GSTIN must be 15 characters, e.g. 23ABCDE1234F1Z5']
            if f == 'pan' and not PAN_RE.match(v): errs[col] = ['PAN must look like ABCDE1234F']
            if f == 'pincode' and not re.fullmatch(r'[1-9][0-9]{5}', v): errs[col] = ['6-digit PIN code']
            try:
                if f == 'email': EmailValidator()(v)
                if f == 'website': URLValidator()(v)
            except ValidationError: errs[col] = ['Invalid']
            if getattr(e, f) != v: setattr(e, f, v); changed.append(f)
        if errs: raise DomainError('Row has errors', field_errors=errs)
        if not changed: raise im.Exists(e.code)
        e.save()
        audit('entity.update', e, actor=user, data={'fields': changed, 'source': 'onboarding import'})
        return e.pk, e.code


class ProjectKind:
    label, sheet, dept = 'Projects', 'Projects', 'Planning / Management'
    columns = [('company', 'Company', True, 'Company code (Lists)'), ('projectcode', 'Project code', True, 'A–Z 0–9 - _'), ('projectname', 'Project name', True, ''),
               ('clientname', 'Client name', False, 'e.g. MPRDC Bhopal'), ('clientauthority', 'Client authority', True, 'Lists'), ('worktype', 'Work type', True, 'Lists'),
               ('contractmode', 'Contract mode', True, 'Lists'), ('contractvalue', 'Contract value (₹)', False, ''), ('startdate', 'Start date', False, 'DD-MM-YYYY'),
               ('enddate', 'Completion date', False, 'DD-MM-YYYY'), ('state', 'State', False, ''), ('district', 'District', False, ''), ('location', 'Location', False, ''),
               ('maplink', 'Map link', False, 'Google Maps link')]
    sensitive = []

    def allowed(self, user, authz, job): return True  # per row: project create permission in that company

    def create(self, user, authz, job, r):
        from core.models import Project
        from projects import project_master as pm
        from projects.models import CLIENT_AUTHORITIES, CONTRACT_MODES, WORK_TYPES
        e = _entity(user, r.get('company'))
        code = (r.get('projectcode') or '').strip().upper()
        if code and Project.objects.filter(entity=e, code__iexact=code).exists(): raise im.Exists(code)
        d = {'code': code, 'name': r.get('projectname', ''), 'client_name': r.get('clientname', ''),
             'client_authority': _choice(r.get('clientauthority'), CLIENT_AUTHORITIES, 'clientauthority') or 'OTHER',
             'work_type': _choice(r.get('worktype'), WORK_TYPES, 'worktype') or 'OTHER',
             'contract_mode': _choice(r.get('contractmode'), CONTRACT_MODES, 'contractmode') or 'ITEM_RATE',
             'contract_value': _money(r.get('contractvalue'), 'contractvalue'), 'start_date': im._date(r.get('startdate')), 'end_date': im._date(r.get('enddate')),
             'state': r.get('state', ''), 'district': r.get('district', ''), 'location': r.get('location', ''), 'map_link': r.get('maplink', '')}
        p = pm.create(user, authz, e.pk, d, reason='Onboarding import')
        return p.pk, p.code


class SiteKind:
    label, sheet, dept = 'Project sites', 'Sites', 'Planning / Site'
    columns = [('project', 'Project code', True, ''), ('sitecode', 'Site code', True, 'e.g. S1, PIER-12'), ('sitename', 'Site name', True, ''),
               ('address', 'Address', False, ''), ('latitude', 'Latitude', False, 'e.g. 22.2453'), ('longitude', 'Longitude', False, 'e.g. 76.1512'),
               ('geofencem', 'Attendance radius (m)', False, 'Default 300')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from core.models import Site
        from projects import project_master as pm
        p = _project(user, r.get('project'))
        code = (r.get('sitecode') or '').strip().upper()
        if not code or not r.get('sitename'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('sitecode', 'sitename') if not r.get(k)})
        if Site.objects.filter(project=p, code__iexact=code).exists(): raise im.Exists(f'{p.code}/{code}')
        lat, lng = _money(r.get('latitude'), 'latitude'), _money(r.get('longitude'), 'longitude')
        g = _money(r.get('geofencem'), 'geofencem')
        s = pm.add_site(user, authz, p, code, r['sitename'], r.get('address', ''), lat, lng, int(g) if g else 300)
        return s.pk, f'{p.code}/{s.code}'


class EmployeeKind:
    label, sheet, dept = 'Employees (HR)', 'Employees', 'HR'
    columns = [('employeecode', 'Employee code', True, 'Existing code = fill in details; new code = new employee (draft)'), ('company', 'Company', True, 'Company code'),
               ('firstname', 'First name', True, ''), ('lastname', 'Last name', False, ''), ('designation', 'Designation', True, ''),
               ('department', 'Department', True, 'Lists'), ('grade', 'Grade', False, 'Lists'), ('employmenttype', 'Employment type', False, 'Lists (default permanent)'),
               ('dateofjoining', 'Date of joining', True, 'DD-MM-YYYY'), ('mobile', 'Mobile', False, '10 digits'), ('officialemail', 'Official email', False, ''),
               ('personalemail', 'Personal email', False, ''), ('dateofbirth', 'Date of birth', False, 'DD-MM-YYYY'), ('gender', 'Gender', False, 'male / female / other'),
               ('fathername', "Father's name", False, ''), ('address', 'Address', False, ''), ('pan', 'PAN', False, ''), ('aadhaar', 'Aadhaar', False, '12 digits (only last 4 kept)'),
               ('uan', 'UAN', False, '12 digits'), ('esicno', 'ESIC no.', False, ''), ('bankname', 'Bank name', False, ''), ('bankaccount', 'Bank account no.', False, ''),
               ('ifsc', 'IFSC', False, 'SBIN0001234'), ('ctcannual', 'CTC per year (₹)', False, ''), ('basicmonthly', 'Basic per month (₹)', False, 'Required for salary'),
               ('hramonthly', 'HRA per month (₹)', False, ''), ('conveyancemonthly', 'Conveyance per month (₹)', False, ''),
               ('specialmonthly', 'Special allowance per month (₹)', False, ''), ('othermonthly', 'Other allowance per month (₹)', False, ''),
               ('pfapplicable', 'PF applicable', False, 'yes / no (default yes)'), ('esiapplicable', 'ESI applicable', False, 'yes / no (default no)'),
               ('project', 'Project code', False, 'Where the employee works (first placement); later moves by Transfer'), ('site', 'Site code', False, ''),
               ('emergencyname', 'Emergency contact name', False, 'Family member to call'), ('emergencyphone', 'Emergency contact mobile', False, '10 digits'),
               ('bloodgroup', 'Blood group', False, 'e.g. B+'), ('maritalstatus', 'Marital status', False, 'single / married'),
               ('missing', 'Still missing (info)', False, 'Filled by BridgeLink; ignored on import')]
    sensitive = ['pan', 'aadhaar', 'bankaccount']
    TEXT = {'firstname': 'first_name', 'lastname': 'last_name', 'designation': 'designation', 'mobile': 'mobile', 'officialemail': 'official_email',
            'personalemail': 'personal_email', 'fathername': 'father_name', 'address': 'address', 'pan': 'pan', 'uan': 'uan', 'esicno': 'esic_no',
            'bankname': 'bank_name', 'bankaccount': 'bank_account', 'ifsc': 'ifsc',
            'emergencyname': 'emergency_name', 'emergencyphone': 'emergency_phone', 'bloodgroup': 'blood_group', 'maritalstatus': 'marital_status'}
    MONEY = {'ctcannual': 'ctc_annual', 'basicmonthly': 'basic_monthly', 'hramonthly': 'hra_monthly', 'conveyancemonthly': 'conveyance_monthly',
             'specialmonthly': 'special_monthly', 'othermonthly': 'other_monthly'}

    def allowed(self, user, authz, job): return True  # per row: HR create / correct permission on that employee

    def _data(self, r, new):
        from hr.models import DEPARTMENTS, EMPLOYMENT_TYPES, GENDERS, GRADES
        d, errs = {}, {}
        for col, f in self.TEXT.items():
            v = (r.get(col) or '').strip()
            if v: d[f] = v.upper() if f in ('pan', 'ifsc') else v
        if d.get('mobile'):
            d['mobile'] = re.sub(r'\D', '', d['mobile'])[-10:]
            if len(d['mobile']) != 10: errs['mobile'] = ['10-digit mobile']
        if d.get('emergency_phone'):
            d['emergency_phone'] = re.sub(r'\D', '', d['emergency_phone'])[-10:]
            if len(d['emergency_phone']) != 10: errs['emergencyphone'] = ['10-digit mobile']
        if d.get('blood_group'): d['blood_group'] = d['blood_group'].upper().replace(' ', '')[:5]
        if d.get('marital_status'): d['marital_status'] = d['marital_status'].lower()
        if d.get('bank_account'): d['bank_account'] = re.sub(r'\s', '', d['bank_account'])
        if r.get('aadhaar'): d['aadhaar'] = re.sub(r'\D', '', r['aadhaar'])
        for col, f in self.MONEY.items():
            try:
                v = _money(r.get(col), col)
                if v is not None: d[f] = v
            except DomainError as e: errs.update(e.field_errors)
        for col, f, allowed in (('department', 'department', DEPARTMENTS), ('employmenttype', 'employment_type', EMPLOYMENT_TYPES), ('gender', 'gender', GENDERS)):
            try:
                v = _choice(r.get(col), allowed, col, up=False)
                if v: d[f] = v
            except DomainError as e: errs.update(e.field_errors)
        if r.get('grade'):
            g = r['grade'].strip().upper()
            if g in GRADES: d['grade'] = g
            else: errs['grade'] = [f'One of {", ".join(GRADES)}']
        for col, f in (('dateofjoining', 'date_of_joining'), ('dateofbirth', 'date_of_birth')):
            try:
                v = im._date(r.get(col))
                if v: d[f] = v
            except DomainError: errs[col] = ['Invalid date (DD-MM-YYYY)']
        for col, f in (('pfapplicable', 'pf_applicable'), ('esiapplicable', 'esi_applicable')):
            if r.get(col): d[f] = im._yes(r[col])
        if new:
            for col in ('firstname', 'designation', 'department', 'dateofjoining'):
                if not r.get(col): errs.setdefault(col, ['Required'])
        if errs: raise DomainError('Row has errors', field_errors=errs)
        return d

    def _first_placement(self, user, authz, e, r):
        """An employee who was never placed (no project/site, no assignment history) gets the project/site from the sheet.
        Anyone already placed moves only by a Transfer, so attendance and cost history stay right."""
        if not r.get('project'): return None
        p = _project(user, r['project'])
        s = _site(p, r.get('site'))
        if e.project_id == p.pk and (not s or e.site_id == s.pk): return None
        if e.project_id or e.assignments.exists():
            raise DomainError('Row has errors', field_errors={'project': [f'Already placed at {e.project.code if e.project_id else "a project"} — use HR → Transfers to move'] })
        if p.entity_id != e.entity_id: raise DomainError('Row has errors', field_errors={'project': ['Project belongs to another company']})
        from hr import access as acc
        if not acc.can(authz, 'employee', 'approve', e): raise DomainError('Only HR admin can place employees', code='FORBIDDEN', field_errors={'project': ['Not permitted']})
        return p, s

    def _place(self, user, e, p, s):
        from hr.models import EmployeeAssignment
        e.project, e.site = p, s
        e.save(update_fields=['project', 'site'])
        if e.status in ('active', 'notice'):
            EmployeeAssignment.objects.create(employee=e, project=p, site=s, department=e.department, supervisor=e.supervisor,
                                              valid_from=e.date_of_joining, source='Go-live import')
        audit('employee.placed', e, actor=user, data={'project': p.code, 'site': s.code if s else None, 'source': 'go-live import'})

    def create(self, user, authz, job, r):
        from hr import services as hs
        from hr.models import Employee
        code = (r.get('employeecode') or '').strip()
        if not code: raise DomainError('Row has errors', field_errors={'employeecode': ['Required']})
        e = Employee.objects.filter(org_id=user.org_id, code__iexact=code).exclude(status__in=['cancelled', 'rejected']).first()
        if e:
            d = self._data(r, new=False)
            if 'aadhaar' in d and hs.aadhaar_hash(d['aadhaar']) == e.aadhaar_hash: d.pop('aadhaar')
            d = {k: v for k, v in d.items() if k == 'aadhaar' or getattr(e, k) != v}
            place = self._first_placement(user, authz, e, r)
            if not d and not place: raise im.Exists(e.code)
            if d:
                if e.status == 'draft': e = hs.employee_update(user, authz, e, e.version, d)
                else: e = hs.employee_correct(user, authz, e, e.version, d, reason='Go-live data import')
            if place: self._place(user, e, *place)
            return e.pk, e.code
        entity = _entity(user, r.get('company'))
        d = self._data(r, new=True)
        d['code'] = code
        if r.get('project'):
            d['project'] = _project(user, r['project'])
            if d['project'].entity_id != entity.pk: raise DomainError('Row has errors', field_errors={'project': ['Project belongs to another company']})
            d['site'] = _site(d['project'], r.get('site'))
        e = hs.employee_create(user, authz, entity, d)
        return e.pk, e.code


class LeaveOpeningKind:
    label, sheet, dept = 'Leave opening balance (HR)', 'Leave opening', 'HR'
    CODES = ['CL', 'SL', 'EL', 'CO']
    columns = [('employeecode', 'Employee code', True, ''), ('employeename', 'Employee name (info)', False, 'Ignored on import'),
               ('asondate', 'Balance as on', False, 'DD-MM-YYYY (default today)')] + [(c.lower(), c, False, 'Days left') for c in CODES]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from hr import access as acc
        from hr.models import Employee
        from hr.time_models import LeaveLedger, LeaveType
        from hr.time_services import ensure_defaults
        e = Employee.objects.filter(org_id=user.org_id, code__iexact=(r.get('employeecode') or '').strip(), status__in=['active', 'notice', 'draft']).first()
        if not e: raise DomainError('Row has errors', field_errors={'employeecode': ['Unknown employee code' if r.get('employeecode') else 'Required']})
        if not acc.can(authz, 'employee', 'approve', e): raise DomainError('Only HR admin can set opening leave balances', code='FORBIDDEN', field_errors={'employeecode': ['Not permitted']})
        try: on = im._date(r.get('asondate')) or timezone.localdate()
        except DomainError: raise DomainError('Row has errors', field_errors={'asondate': ['Invalid date']})
        ensure_defaults(e.entity)
        errs, made = {}, []
        for c in self.CODES:
            raw = (r.get(c.lower()) or '').strip()
            if not raw: continue
            try: units = Decimal(raw)
            except InvalidOperation: errs[c.lower()] = ['Not a number']; continue
            if units < 0 or units > 400: errs[c.lower()] = ['0 to 400 days']; continue
            lt = LeaveType.objects.filter(entity=e.entity, code=c, is_active=True).first()
            if not lt: errs[c.lower()] = ['Leave type not set up']; continue
            if LeaveLedger.objects.filter(employee=e, leave_type=lt, kind='opening').exists(): errs[c.lower()] = ['Opening balance already entered']; continue
            made.append(LeaveLedger(org_id=e.org_id, entity=e.entity, employee=e, leave_type=lt, kind='opening', units=units, on_date=on,
                                    period_key=f'opening:{lt.code}', source='Go-live import', note='Opening balance', created_by=user))
        if errs: raise DomainError('Row has errors', field_errors=errs)
        if not made: raise im.Exists(e.code)
        LeaveLedger.objects.bulk_create(made)
        audit('leave.opening_import', e, actor=user, data={'types': [m.leave_type.code for m in made]})
        return e.pk, e.code


class HolidayKind:
    label, sheet, dept = 'Holidays (HR)', 'Holidays', 'HR'
    columns = [('company', 'Company', True, ''), ('date', 'Date', True, 'DD-MM-YYYY'), ('holiday', 'Holiday name', True, ''),
               ('kind', 'Kind', False, 'national / festival / restricted / local'), ('project', 'Project code', False, 'Blank = whole company')]
    sensitive = []

    def allowed(self, user, authz, job): return authz.has_any_role('SUPER_ADMIN', 'ORG_ADMIN', 'HR_ADMIN')

    def create(self, user, authz, job, r):
        from hr.time_models import HOLIDAY_KINDS, Holiday
        e = _entity(user, r.get('company'))
        try: d = im._date(r.get('date'))
        except DomainError: raise DomainError('Row has errors', field_errors={'date': ['Invalid date']})
        if not d or not r.get('holiday'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('date', 'holiday') if not r.get(k)})
        kind = _choice(r.get('kind'), HOLIDAY_KINDS, 'kind', up=False) or 'festival'
        p = _project(user, r['project']) if r.get('project') else None
        if Holiday.objects.filter(entity=e, project=p, date=d).exists(): raise im.Exists(str(d))
        h = Holiday.objects.create(org_id=user.org_id, entity=e, project=p, date=d, name=r['holiday'][:120], kind=kind)
        return h.pk, f'{d} {h.name}'


class VendorKind:
    label, sheet, dept = 'Vendors & contractors (Purchase)', 'Vendors', 'Purchase / Contracts'
    TYPES = ['supplier', 'contractor', 'service', 'transporter', 'equipment']
    columns = [('company', 'Company', True, ''), ('legalname', 'Legal name', True, 'As on GST certificate'), ('tradename', 'Trade name', False, ''),
               ('vendortype', 'Vendor type', True, 'supplier / contractor / service / transporter / equipment'), ('pan', 'PAN', False, ''), ('gstin', 'GSTIN', False, ''),
               ('msmeno', 'MSME / Udyam no.', False, ''), ('services', 'Supplies / work', False, 'e.g. Cement, TMT; Piling'), ('address', 'Address', False, ''),
               ('city', 'City', False, ''), ('state', 'State', False, ''), ('pincode', 'PIN code', False, ''), ('contactname', 'Contact person', False, ''),
               ('contactphone', 'Contact mobile', False, ''), ('contactemail', 'Contact email', False, ''), ('bankaccountname', 'Bank account name', False, ''),
               ('bankaccountno', 'Bank account no.', False, ''), ('bankifsc', 'IFSC', False, ''), ('bankname', 'Bank name', False, '')]
    sensitive = ['bankaccountno']

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from vendors import services as vs
        from vendors.models import Vendor
        e = _entity(user, r.get('company'))
        if not authz.check('vendor', 'create_draft', entity_id=e.pk).allowed: raise DomainError('You cannot add vendors in this company', code='FORBIDDEN', field_errors={'company': ['Not permitted']})
        name = (r.get('legalname') or '').strip()
        if not name: raise DomainError('Row has errors', field_errors={'legalname': ['Required']})
        if Vendor.objects.filter(org_id=user.org_id, legal_name__iexact=name).exists(): raise im.Exists(name)
        vtype = _choice(r.get('vendortype'), self.TYPES, 'vendortype', up=False)
        if not vtype: raise DomainError('Row has errors', field_errors={'vendortype': ['Required']})
        d = {'legal_name': name[:200], 'trade_name': r.get('tradename', '')[:200], 'vendor_type': vtype, 'pan': r.get('pan', ''), 'gstin': r.get('gstin', ''),
             'msme_no': r.get('msmeno', '')[:30], 'services': r.get('services', '')[:300], 'address': r.get('address', '')[:300], 'city': r.get('city', '')[:80],
             'state': r.get('state', '')[:80], 'pincode': r.get('pincode', ''), 'bank_account_name': r.get('bankaccountname', '')[:120],
             'bank_account_no': r.get('bankaccountno', ''), 'bank_ifsc': r.get('bankifsc', ''), 'bank_name': r.get('bankname', '')[:120]}
        if r.get('contactname'):
            d['contacts'] = [{'name': r['contactname'][:120], 'phone': re.sub(r'\D', '', r.get('contactphone', ''))[-10:], 'email': r.get('contactemail', ''), 'is_primary': True}]
        v = vs.create(user, entity=e, data=d)
        return v.pk, v.document_no or v.legal_name


class SheetItemKind(im.ItemKind):
    sheet, dept = 'Items', 'Stores'
    columns = [('code', 'Item code', True, 'e.g. CEM-OPC53'), ('name', 'Item name', True, ''), ('uom', 'Unit', True, 'Lists, e.g. BAG, MT, CUM'),
               ('category', 'Category', False, 'Lists'), ('hsn', 'HSN', False, '4–8 digits'), ('lottracked', 'Lot tracked', False, 'yes / no')]

    def create(self, user, authz, job, r):
        from masters.models import Item
        if r.get('code') and Item.objects.filter(org_id=user.org_id, code__iexact=r['code'].strip()).exists(): raise im.Exists(r['code'].upper())
        return super().create(user, authz, job, r)


WORKER_TITLES = {'name': 'Worker name', 'idtype': 'ID type', 'idnumber': 'ID number', 'trade': 'Trade', 'contractor': 'Contractor', 'site': 'Site code',
              'fathername': "Father's name", 'gender': 'Gender', 'birthyear': 'Birth year', 'mobile': 'Mobile', 'paymode': 'Pay mode', 'banklast4': 'Bank a/c last 4',
              'ifsc': 'IFSC', 'upiid': 'UPI ID', 'inductionon': 'Safety induction on', 'inductionvalidto': 'Induction valid to', 'bocwregno': 'BOCW reg. no.',
              'bocwvalidto': 'BOCW valid to', 'pfapplicable': 'PF applicable', 'uan': 'UAN', 'esiapplicable': 'ESI applicable'}


class SheetWorkerKind(im.WorkerKind):
    sheet, dept = 'Labour workers', 'Site / Labour'
    columns = [('project', 'Project code', True, '')] + [(c, WORKER_TITLES.get(c, c), req, hint.replace('Contractor vendor number, e.g. VND/APC/2026-27/00012', 'Contractor vendor no. or legal name'))
                                                         for c, req, hint in im.WorkerKind.columns]

    def allowed(self, user, authz, job): return True  # per row: labour create permission on that project


class UnitKind:
    label, sheet, dept = 'Units of measure', 'Units', 'Stores'
    columns = [('code', 'Unit code', True, 'e.g. MT, CUM, RMT, BAG'), ('name', 'Unit name', True, 'e.g. Metric tonne'), ('decimals', 'Decimals', False, '0–6 (default 3)')]
    sensitive = []

    def allowed(self, user, authz, job): return authz.has_any_role('SUPER_ADMIN')  # corporate master, as Settings → Items & UOM

    def create(self, user, authz, job, r):
        from masters.models import Uom
        code = (r.get('code') or '').strip().upper()
        if not code or not r.get('name'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('code', 'name') if not r.get(k)})
        if not re.fullmatch(r'[A-Z0-9./_-]{1,10}', code): raise DomainError('Row has errors', field_errors={'code': ['Up to 10 letters / digits']})
        if Uom.objects.filter(org_id=user.org_id, code__iexact=code).exists(): raise im.Exists(code)
        dec = 3
        if r.get('decimals'):
            try: dec = int(Decimal(r['decimals']))
            except (InvalidOperation, ValueError): dec = -1
            if not 0 <= dec <= 6: raise DomainError('Row has errors', field_errors={'decimals': ['0 to 6']})
        u = Uom.objects.create(org_id=user.org_id, code=code, name=r['name'][:50], decimals=dec)
        audit('uom.create', u, actor=user, data={'source': 'go-live import'})
        return u.pk, u.code


class CategoryKind:
    label, sheet, dept = 'Item categories', 'Item categories', 'Stores'
    columns = [('code', 'Category code', True, 'e.g. CEM, STEEL, SHUT'), ('name', 'Category name', True, 'e.g. Cement, Reinforcement steel')]
    sensitive = []

    def allowed(self, user, authz, job): return authz.has_any_role('SUPER_ADMIN')

    def create(self, user, authz, job, r):
        from masters.models import ItemCategory
        code = (r.get('code') or '').strip().upper()
        if not code or not r.get('name'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('code', 'name') if not r.get(k)})
        if not re.fullmatch(r'[A-Z0-9_-]{1,20}', code): raise DomainError('Row has errors', field_errors={'code': ['Up to 20 letters / digits']})
        if ItemCategory.objects.filter(org_id=user.org_id, code__iexact=code).exists() or ItemCategory.objects.filter(org_id=user.org_id, name__iexact=r['name'].strip()).exists():
            raise im.Exists(code)
        c = ItemCategory.objects.create(org_id=user.org_id, code=code, name=r['name'].strip()[:100])
        audit('item_category.create', c, actor=user, data={'source': 'go-live import'})
        return c.pk, c.code


class StoreKind:
    label, sheet, dept = 'Stores / warehouses', 'Stores', 'Stores'
    columns = [('company', 'Company', True, ''), ('storecode', 'Store code', True, 'e.g. OMK-MAIN'), ('storename', 'Store name', True, 'e.g. Omkareshwar site store'),
               ('project', 'Project code', False, 'Blank = central store'), ('site', 'Site code', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return authz.has_any_role('SUPER_ADMIN', 'ORG_ADMIN')

    def create(self, user, authz, job, r):
        from masters.models import Warehouse
        e = _entity(user, r.get('company'))
        code = (r.get('storecode') or '').strip().upper()
        if not code or not r.get('storename'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('storecode', 'storename') if not r.get(k)})
        if not re.fullmatch(r'[A-Z0-9_-]{1,20}', code): raise DomainError('Row has errors', field_errors={'storecode': ['Up to 20 letters / digits']})
        if Warehouse.objects.filter(entity=e, code__iexact=code).exists(): raise im.Exists(code)
        p = _project(user, r['project']) if r.get('project') else None
        if p and p.entity_id != e.pk: raise DomainError('Row has errors', field_errors={'project': ['Project belongs to another company']})
        s = _site(p, r.get('site')) if p else None
        w = Warehouse.objects.create(org_id=user.org_id, entity=e, project=p, site=s, code=code, name=r['storename'].strip()[:100])
        from masters.models import Bin
        Bin.objects.create(warehouse=w, code='MAIN')  # every store gets a main bin so opening stock can be loaded at once
        audit('warehouse.create', w, actor=user, data={'source': 'go-live import'})
        return w.pk, w.code


class OpeningStockKind:
    label, sheet, dept = 'Opening stock', 'Opening stock', 'Stores'
    columns = [('company', 'Company', True, ''), ('store', 'Store code', True, 'Project store (Stores sheet / Lists)'), ('bin', 'Bin', False, 'Default MAIN'),
               ('item', 'Item code', True, ''), ('qty', 'Quantity (base unit)', True, 'In the item unit, e.g. MT, BAG'), ('rate', 'Rate per unit (₹)', True, 'Book value'),
               ('batch', 'Batch / lot', False, 'Default OPENING'), ('heat', 'Heat no. (steel)', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True  # per row: stock adjustment create permission on that store

    def create(self, user, authz, job, r):
        from masters.models import Bin, Item, Warehouse
        from procurement import stock
        from procurement.models import StockAdjustment
        e = _entity(user, r.get('company'))
        w = Warehouse.objects.filter(entity=e, code__iexact=(r.get('store') or '').strip(), status='active').first()
        if not w: raise DomainError('Row has errors', field_errors={'store': ['Unknown store code' if r.get('store') else 'Required']})
        if not w.project_id: raise DomainError('Row has errors', field_errors={'store': ['Opening stock goes into a project store']})
        b = Bin.objects.filter(warehouse=w, code__iexact=(r.get('bin') or 'MAIN').strip(), is_active=True).first()
        if not b: raise DomainError('Row has errors', field_errors={'bin': [f'No bin "{r.get("bin") or "MAIN"}" in {w.code}']})
        it = Item.objects.filter(org_id=user.org_id, code__iexact=(r.get('item') or '').strip(), is_active=True).first()
        if not it: raise DomainError('Row has errors', field_errors={'item': ['Unknown item code' if r.get('item') else 'Required']})
        qty, rate = _money(r.get('qty'), 'qty'), _money(r.get('rate'), 'rate')
        if not qty: raise DomainError('Row has errors', field_errors={'qty': ['Required, more than 0']})
        if rate is None: raise DomainError('Row has errors', field_errors={'rate': ['Required']})
        if not authz.check('stock_adjustment', 'create_draft', entity_id=w.entity_id, project_id=w.project_id, site_id=w.site_id).allowed:
            raise DomainError('You cannot enter stock in this store', code='FORBIDDEN', field_errors={'store': ['Not permitted']})
        batch = (r.get('batch') or 'OPENING').strip()[:100]
        if StockAdjustment.objects.filter(bin=b, item=it, kind='opening', batch__iexact=batch).exclude(status__in=['cancelled', 'rejected']).exists():
            raise im.Exists(f'{w.code}/{it.code}/{batch}')
        a = stock.create_adjustment(user, bin=b, item=it, kind='opening', counted_qty=qty, unit_cost=rate, reason='Opening stock (go-live import)',
                                    batch=batch, heat=(r.get('heat') or '')[:100])
        return a.pk, a.document_no


ASSET_TITLES = {'tag': 'Asset tag', 'name': 'Asset name', 'category': 'Category', 'make': 'Make', 'model': 'Model', 'serial': 'Serial no.', 'project_code': 'Project code',
                'site_code': 'Site code', 'location': 'Location', 'custodian_username': 'Custodian (login)', 'supplier': 'Supplier (vendor legal name)',
                'invoice_no': 'Invoice no.', 'po_ref': 'PO ref.', 'acquisition_date': 'Purchase date', 'cost': 'Cost (₹)', 'method': 'Depreciation method',
                'life_months': 'Life (months)', 'residual_value': 'Residual value (₹)', 'wdv_rate': 'WDV rate %', 'opening_accumulated': 'Depreciation till date (₹)',
                'opening_as_of': 'Depreciation as of', 'put_to_use_on': 'Put to use on', 'critical': 'Critical', 'calibration_required': 'Calibration required',
                'calibration_cert_no': 'Calibration cert. no.', 'calibration_valid_to': 'Calibration valid to', 'insurance_policy': 'Insurance policy',
                'insurance_valid_to': 'Insurance valid to', 'service_interval_days': 'Service every (days)', 'notes': 'Notes'}


class AssetKind:
    label, sheet, dept = 'Asset register (existing assets)', 'Assets', 'Accounts / Assets'
    REQ = {'tag', 'name', 'category', 'acquisition_date', 'cost'}
    sensitive = []

    @property
    def columns(self):
        from assets.services import IMPORT_COLUMNS
        return [('company', 'Company', True, '')] + [(c, ASSET_TITLES.get(c, c), c in self.REQ, 'Lists' if c in ('category', 'method') else '') for c in IMPORT_COLUMNS]

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from core.models import Project
        from assets import services as asv
        from assets.models import Asset
        from iam.models import User
        from vendors.models import Vendor
        e = _entity(user, r.get('company'))
        tag = (r.get('tag') or '').strip()
        if tag and Asset.objects.filter(entity=e, tag__iexact=tag).exclude(status__in=['cancelled', 'rejected']).exists(): raise im.Exists(tag)
        users = {u.username.lower(): u for u in User.objects.filter(org=e.org, is_active=True)}
        projects = {p.code.upper(): p for p in Project.objects.filter(entity=e)}
        vendors = {v.legal_name.lower(): v for v in Vendor.objects.filter(entity=e)}
        d, put = asv._import_row(e.org, e, r, users, projects, vendors)
        a = asv.asset_create(user, authz, e, d)
        if put: Asset.objects.filter(pk=a.pk).update(put_to_use_on=put)
        return a.pk, a.tag


class MachineKind:
    label, sheet, dept = 'Plant & machinery', 'Plant & machinery', 'Plant'
    columns = [('company', 'Company', True, ''), ('project', 'Home project', True, 'Project / plant yard code'), ('site', 'Site code', False, ''),
               ('code', 'Machine code', True, 'e.g. CR-01'), ('name', 'Machine name', True, 'e.g. 80T crawler crane'), ('category', 'Category', True, 'Lists'),
               ('ownership', 'Owned / rented', True, 'owned = asset tag needed (approved asset); rented = vendor + hire details'),
               ('assettag', 'Asset tag (owned)', False, ''), ('vendor', 'Hire vendor (rented)', False, 'Vendor legal name or VND no.'),
               ('agreementref', 'Hire agreement / WO ref.', False, ''), ('hirefrom', 'Hire from', False, 'DD-MM-YYYY'), ('hireto', 'Hire to', False, 'DD-MM-YYYY'),
               ('hirerate', 'Hire rate (₹)', False, ''), ('ratebasis', 'Rate per', False, 'hour / day / month / trip'), ('costrate', 'Internal cost rate (₹)', False, 'Owned machines'),
               ('make', 'Make', False, ''), ('model', 'Model', False, ''), ('serial', 'Serial no.', False, ''), ('registrationno', 'RTO registration no.', False, ''),
               ('year', 'Year of make', False, ''), ('openingmeter', 'Current meter (hours / km)', False, ''), ('insurancepolicy', 'Insurance policy', False, ''),
               ('insurancevalidto', 'Insurance valid to', False, ''), ('fitnessvalidto', 'Fitness valid to', False, 'Road vehicles'),
               ('loadtestcert', 'Load test cert.', False, 'Cranes / lifting'), ('loadtestvalidto', 'Load test valid to', False, ''),
               ('serviceeveryhours', 'Service every (hours / km)', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from django.db.models import Q
        from assets.models import Asset
        from plant import services as ps
        from plant.models import CATEGORY_INFO, OWNERSHIP, RATE_BASIS, Machine
        from vendors.models import Vendor
        e = _entity(user, r.get('company'))
        code = re.sub(r'[^A-Z0-9/_-]', '', (r.get('code') or '').upper())
        if code and Machine.objects.filter(entity=e, code=code).exclude(status__in=['cancelled', 'rejected']).exists(): raise im.Exists(code)
        p = _project(user, r.get('project'))
        d = {'code': code, 'name': r.get('name', ''), 'category': _choice(r.get('category'), list(CATEGORY_INFO), 'category', up=False) or 'other',
             'ownership': _choice(r.get('ownership'), OWNERSHIP, 'ownership', up=False) or 'owned', 'project': p, 'site': _site(p, r.get('site')),
             'rate_basis': _choice(r.get('ratebasis'), RATE_BASIS, 'ratebasis', up=False) or 'hour', 'make': r.get('make', ''), 'model_no': r.get('model', ''),
             'serial_no': r.get('serial', ''), 'registration_no': r.get('registrationno', '')[:20], 'agreement_ref': r.get('agreementref', ''),
             'insurance_policy': r.get('insurancepolicy', ''), 'load_test_cert': r.get('loadtestcert', '')}
        d['meter_unit'] = CATEGORY_INFO[d['category']][3]
        for col, f in (('hirefrom', 'rental_from'), ('hireto', 'rental_to'), ('insurancevalidto', 'insurance_valid_to'), ('fitnessvalidto', 'fitness_valid_to'),
                       ('loadtestvalidto', 'load_test_valid_to')):
            try: d[f] = im._date(r.get(col))
            except DomainError: raise DomainError('Row has errors', field_errors={col: ['Invalid date']})
        for col, f in (('hirerate', 'rental_rate'), ('costrate', 'cost_rate'), ('openingmeter', 'current_meter')):
            v = _money(r.get(col), col)
            if v is not None: d[f] = v
        d.setdefault('current_meter', Decimal('0'))
        for col, f in (('year', 'year'), ('serviceeveryhours', 'service_interval_hours')):
            v = _money(r.get(col), col)
            if v is not None: d[f] = int(v)
        if d['ownership'] == 'owned' and r.get('assettag'):
            a = Asset.objects.filter(entity=e, tag__iexact=r['assettag'].strip()).exclude(status__in=['cancelled', 'rejected']).first()
            if not a: raise DomainError('Row has errors', field_errors={'assettag': ['Unknown asset tag']})
            d['asset'] = a
        if r.get('vendor'):
            v = Vendor.objects.filter(Q(document_no__iexact=r['vendor']) | Q(legal_name__iexact=r['vendor']), org_id=user.org_id).first()
            if not v: raise DomainError('Row has errors', field_errors={'vendor': ['Unknown vendor']})
            d['vendor'] = v
        m = ps.machine_create(user, authz, p.entity, d)
        return m.pk, m.code


def _books(e):
    from accounting.services import books_ready
    if not books_ready(e): raise DomainError('Row has errors', field_errors={'company': [f'Books of {e.code} are not set up — Accounts → Books overview → Set up books, then upload again']})


class LedgerKind:
    label, sheet, dept = 'Ledger accounts (chart of accounts)', 'Ledgers', 'Accounts'
    columns = [('company', 'Company', True, ''), ('code', 'Ledger code', True, 'e.g. 1210-HDFC'), ('name', 'Ledger name', True, 'e.g. HDFC Bank current a/c'),
               ('group', 'Group code', True, 'Lowest-level group (Lists)'), ('kind', 'Type', False, 'ledger / bank / cash / tax (default ledger)'),
               ('bankname', 'Bank name', False, 'Bank ledgers'), ('banklast4', 'Bank a/c last 4', False, ''), ('ifsc', 'IFSC', False, ''),
               ('needsproject', 'Needs project', False, 'yes for income / expense booked by project'), ('description', 'Description', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from accounting import services as acs
        from accounting.models import ACCOUNT_KINDS, AccountGroup, GlAccount
        e = _entity(user, r.get('company'))
        _books(e)
        code = (r.get('code') or '').strip().upper()
        if code and GlAccount.objects.filter(entity=e, code=code).exclude(status='cancelled').exists(): raise im.Exists(code)
        g = AccountGroup.objects.filter(entity=e, code__iexact=(r.get('group') or '').strip()).first()
        if not g: raise DomainError('Row has errors', field_errors={'group': ['Unknown group code (see Lists)' if r.get('group') else 'Required']})
        kind = _choice(r.get('kind'), [k for k in ACCOUNT_KINDS if k in ('ledger', 'bank', 'cash', 'tax')], 'kind', up=False) or 'ledger'
        d = {'code': code, 'name': r.get('name', '')[:160], 'group': g, 'kind': kind, 'bank_name': r.get('bankname', '')[:120],
             'bank_account_last4': re.sub(r'\D', '', r.get('banklast4', ''))[-4:], 'ifsc': (r.get('ifsc') or '').strip().upper(),
             'requires_project': im._yes(r.get('needsproject')), 'description': r.get('description', '')[:300]}
        a = acs.account_create(user, authz, e, d)
        return a.pk, a.code


class LedgerOpeningKind:
    label, sheet, dept = 'Ledger opening balances', 'Ledger opening', 'Accounts'
    columns = [('company', 'Company', True, ''), ('asondate', 'Opening date', True, 'First day in BridgeLink, e.g. 01-04-2026 (same for all rows of a company)'),
               ('ledger', 'Ledger code', True, 'Approved balance-sheet ledger (Lists)'), ('debit', 'Debit (₹)', False, 'Either debit or credit'),
               ('credit', 'Credit (₹)', False, ''), ('project', 'Project code', False, 'Only if the ledger needs a project'), ('narration', 'Narration', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from accounting import services as acs
        from accounting.models import GlAccount, Voucher, VoucherLine
        from assets.services import need
        e = _entity(user, r.get('company'))
        _books(e)
        try: on = im._date(r.get('asondate'))
        except DomainError: raise DomainError('Row has errors', field_errors={'asondate': ['Invalid date']})
        if not on: raise DomainError('Row has errors', field_errors={'asondate': ['Required']})
        a = GlAccount.objects.filter(entity=e, code__iexact=(r.get('ledger') or '').strip()).exclude(status='cancelled').select_related('group').first()
        if not a: raise DomainError('Row has errors', field_errors={'ledger': ['Unknown ledger code' if r.get('ledger') else 'Required']})
        if not acs.account_open_on(a, on): raise DomainError('Row has errors', field_errors={'ledger': [f'{a.code} is not approved / open — finance approves it in Chart of Accounts first']})
        if not a.posting_allowed: raise DomainError('Row has errors', field_errors={'ledger': [f'{a.code} is a control account — party balances come from bills, not here']})
        if a.group.nature in ('income', 'expense'): raise DomainError('Row has errors', field_errors={'ledger': ['Opening balances are for balance-sheet ledgers only']})
        dr, cr = _money(r.get('debit'), 'debit') or Decimal('0'), _money(r.get('credit'), 'credit') or Decimal('0')
        if (dr > 0) == (cr > 0): raise DomainError('Row has errors', field_errors={'debit': ['Enter either a debit or a credit']})
        p = None
        if r.get('project'):
            p = _project(user, r['project'])
            if p.entity_id != e.pk: raise DomainError('Row has errors', field_errors={'project': ['Project belongs to another company']})
        if a.requires_project and not p: raise DomainError('Row has errors', field_errors={'project': [f'{a.code} needs a project']})
        if Voucher.objects.filter(entity=e, kind='opening', status__in=['posted', 'in_review']).exists():
            raise DomainError('Opening balances of this company are already submitted / posted — correct them with a journal', code='OPENING_EXISTS', field_errors={'company': ['Opening already posted']})
        v = Voucher.objects.select_for_update().filter(entity=e, kind='opening', status__in=['draft', 'returned']).first()
        if not v:
            v = Voucher(org_id=e.org_id, entity=e, created_by=user, updated_by=user, kind='opening', voucher_date=on,
                        narrative='Opening balances (go-live import)')
            need(authz, v, 'create_draft')
            v.period = acs.open_period(e.pk, on)
            v.document_no = next_document_no(e, Voucher.DOC_TYPE, on)
            v.save()
            audit('journal.create', v, actor=user, data={'source': 'go-live import'})
        elif v.voucher_date != on:
            raise DomainError('Row has errors', field_errors={'asondate': [f'The opening voucher of {e.code} is dated {v.voucher_date:%d-%m-%Y} — use the same date']})
        if v.lines.filter(account=a, project=p).exists(): raise im.Exists(f'{e.code}/{a.code}')
        VoucherLine.objects.create(voucher=v, seq=v.lines.count() + 1, account=a, debit=dr, credit=cr, project=p, narration=(r.get('narration') or '')[:300],
                                   entity_id=e.pk, on=on)
        v.debit_total, v.credit_total = v.debit_total + dr, v.credit_total + cr
        v.save(update_fields=['debit_total', 'credit_total'])
        return v.pk, f'{v.document_no} · {a.code}'


class WorkItemKind:
    label, sheet, dept = 'Work items (catalogue for BOQ)', 'Work items', 'Planning / Billing'
    columns = [('company', 'Company', True, ''), ('code', 'Work code', True, 'e.g. EW-01, PCC-M15'), ('description', 'Description', True, ''),
               ('unit', 'Unit', True, 'Lists, e.g. CUM, MT, RMT'), ('category', 'Work category', True, 'e.g. EARTHWORK, CONCRETE — new codes are added'),
               ('categoryname', 'Category name', False, 'For a new category'), ('parent', 'Parent work code', False, 'For a sub-work')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from masters.models import Uom
        from projects import work_catalogue as wc
        from projects.models import WorkCategory, WorkItem
        from projects.tenders import normal
        e = _entity(user, r.get('company'))
        code = (r.get('code') or '').strip()
        if not code or not r.get('description'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('code', 'description') if not r.get(k)})
        if WorkItem.objects.filter(entity=e, code_key=normal(code)).exclude(status__in=['cancelled']).exists(): raise im.Exists(code)
        u = Uom.objects.filter(org_id=user.org_id, code__iexact=(r.get('unit') or '').strip(), is_active=True).first()
        if not u: raise DomainError('Row has errors', field_errors={'unit': ['Unknown unit' if r.get('unit') else 'Required']})
        cc = (r.get('category') or '').strip()
        if not cc: raise DomainError('Row has errors', field_errors={'category': ['Required']})
        cat = WorkCategory.objects.filter(entity=e, code_key=normal(cc)).first() or wc.category_create(user, e, code=cc.upper(), name=(r.get('categoryname') or cc).strip()[:200], authz=authz)
        parent = None
        if r.get('parent'):
            parent = WorkItem.objects.filter(entity=e, code_key=normal(r['parent'])).exclude(status='cancelled').order_by('-revision').first()
            if not parent: raise DomainError('Row has errors', field_errors={'parent': ['Unknown parent work code']})
        w = wc.create(user, e, authz, code=code, description=r['description'], uom=u, category=cat, parent=parent)
        return w.pk, w.code


class BoqKind:
    label, sheet, dept = 'Client BOQ', 'Client BOQ', 'Planning / Billing'
    columns = [('project', 'Project code', True, 'Project with an approved client agreement'), ('itemno', 'BOQ item no.', True, 'As in the agreement, e.g. 2.01'),
               ('description', 'Description', True, ''), ('work', 'Work code', True, 'Approved work item (Work items sheet)'), ('qty', 'Quantity', True, ''),
               ('rate', 'Agreed rate (₹)', True, ''), ('ratebasis', 'Rate basis', False, 'Default: agreement rate')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from procurement.receipts import require
        from projects import rate_schedules as rs
        from projects.models import BillOfQuantities, BoqLine, ClientAgreement, WorkItem
        from projects.tenders import changed, normal
        from projects.work_catalogue import work_snapshot
        p = _project(user, r.get('project'))
        ag = ClientAgreement.objects.filter(project=p, status='approved').order_by('-agreement_date').first()
        if not ag: raise DomainError('Row has errors', field_errors={'project': [f'{p.code} has no approved client agreement — add it in Projects → Tenders & agreements first']})
        code = (r.get('itemno') or '').strip()
        if not code or not r.get('description'): raise DomainError('Row has errors', field_errors={k: ['Required'] for k in ('itemno', 'description') if not r.get(k)})
        qty, rate = _money(r.get('qty'), 'qty'), _money(r.get('rate'), 'rate')
        if not qty: raise DomainError('Row has errors', field_errors={'qty': ['Required, more than 0']})
        if rate is None: raise DomainError('Row has errors', field_errors={'rate': ['Required']})
        w = WorkItem.objects.filter(entity_id=ag.entity_id, code_key=normal(r.get('work') or ''), status='approved').first()
        if not w: raise DomainError('Row has errors', field_errors={'work': ['Unknown or not yet approved work code']})
        rs.selectable(w, ag.entity)
        if BillOfQuantities.objects.filter(agreement=ag, status__in=['approved', 'in_review']).exists():
            raise DomainError('Row has errors', field_errors={'project': ['The BOQ is already submitted / approved — change it by a BOQ revision']})
        boq = BillOfQuantities.objects.select_for_update().filter(agreement=ag, status__in=['draft', 'returned']).first()
        if not boq:
            boq = BillOfQuantities(org_id=ag.org_id, entity_id=ag.entity_id, project_id=ag.project_id, agreement=ag, created_by=user, updated_by=user,
                                   effective_date=ag.agreement_date, value_basis='As per signed agreement BOQ (go-live import)',
                                   reconciliation_note='Loaded from the go-live import — reconcile the total with the contract value before approval')
            require(authz, boq, 'create_draft')
            boq.document_no = next_document_no(ag.entity, 'BOQ')
            changed(boq, user, 'create')
        if boq.lines.filter(code_key=normal(code)).exists(): raise im.Exists(f'{p.code}/{code}')
        amount = rs.money(qty * rate)
        BoqLine.objects.create(boq=boq, code=code, code_key=normal(code), description=r['description'], work=w, qty=qty, rate=rate, amount=amount,
                               rate_basis=(r.get('ratebasis') or 'Agreement rate').strip()[:1000],
                               snapshot={'work': work_snapshot(w), 'rateSource': 'client_agreement', 'agreedRate': f'{rate.normalize():f}'})
        boq.total = rs.money(boq.total + amount)
        boq.save(update_fields=['total'])
        return boq.pk, f'{boq.document_no} · {code}'


def _emp(user, code, field='employeecode', live=True):
    from hr.models import Employee
    st = ['active', 'notice'] if live else ['active', 'notice', 'draft']
    e = Employee.objects.filter(org_id=user.org_id, code__iexact=(code or '').strip(), status__in=st).select_related('entity').first()
    if not e: raise DomainError('Row has errors', field_errors={field: ['Unknown / inactive employee code' if code else 'Required']})
    return e


def _date_of(r, col, req=False):
    try: v = im._date(r.get(col))
    except DomainError: raise DomainError('Row has errors', field_errors={col: ['Invalid date (DD-MM-YYYY)']})
    if req and not v: raise DomainError('Row has errors', field_errors={col: ['Required']})
    return v


def _yes(v, default=False):
    v = str(v or '').strip().lower()
    return default if not v else v in ('y', 'yes', 'true', '1')


class InsurancePolicyKind:
    label, sheet, dept = 'Insurance policies (HR)', 'Insurance policies', 'HR'
    columns = [('company', 'Company', True, ''), ('kind', 'Policy type', True, 'group_health / group_accident / group_term_life / employees_compensation'),
               ('insurer', 'Insurer', True, 'e.g. New India Assurance'), ('policyno', 'Policy no.', True, ''), ('tpa', 'TPA', False, ''),
               ('coveragestart', 'Cover from', True, 'DD-MM-YYYY'), ('coverageend', 'Cover to', True, 'DD-MM-YYYY (max ~1 year)'),
               ('suminsured', 'Sum insured (₹)', True, 'Per member'), ('premium', 'Premium (₹)', False, ''),
               ('coversdependants', 'Covers family', False, 'yes / no'), ('project', 'Project code', False, 'Required for Employees\' Compensation (per site)'),
               ('notes', 'Notes', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from hr import benefits_services as bs
        from hr.benefits_models import POLICY_KINDS, InsurancePolicy
        e = _entity(user, r.get('company'))
        no = (r.get('policyno') or '').strip()
        if no and InsurancePolicy.objects.filter(entity=e, policy_no__iexact=no).exclude(status__in=['cancelled', 'rejected']).exists(): raise im.Exists(no)
        d = {'kind': _choice(r.get('kind'), POLICY_KINDS, 'kind', up=False) or 'group_health', 'insurer': r.get('insurer', ''), 'policy_no': no,
             'tpa': (r.get('tpa') or '').strip(), 'coverage_start': _date_of(r, 'coveragestart', True), 'coverage_end': _date_of(r, 'coverageend', True),
             'sum_insured': _money(r.get('suminsured'), 'suminsured'), 'premium': _money(r.get('premium'), 'premium') or Decimal('0'),
             'covers_dependants': _yes(r.get('coversdependants')), 'notes': (r.get('notes') or '').strip()}
        if r.get('project'):
            d['project'] = _project(user, r['project'])
            if d['kind'] != 'employees_compensation': d['project_only'] = True
        p = bs.policy_create(user, authz, e, d)
        return p.pk, p.document_no


class InsuranceMemberKind:
    label, sheet, dept = 'Insurance members & family (HR)', 'Insurance members', 'HR'
    FAMILY = [('spouse', 'Spouse', 'spouse'), ('child1', 'Child 1', 'child'), ('child2', 'Child 2', 'child'), ('child3', 'Child 3', 'child'),
              ('father', 'Father', 'father'), ('mother', 'Mother', 'mother')]
    columns = [('policyno', 'Policy no.', True, 'From the Insurance policies sheet'), ('employeecode', 'Employee code', True, ''),
               ('employeename', 'Employee name (info)', False, 'Ignored on import'), ('suminsured', 'Sum insured (₹)', False, 'Default = policy sum insured'),
               ('memberid', 'Member / card no.', False, '')]
    for k, t, _ in FAMILY: columns += [(f'{k}name', f'{t} name', False, ''), (f'{k}dob', f'{t} date of birth', False, 'DD-MM-YYYY')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from hr import benefits_services as bs
        from hr.benefits_models import InsuranceEnrollment, InsurancePolicy
        no = (r.get('policyno') or '').strip()
        p = InsurancePolicy.objects.filter(org_id=user.org_id, policy_no__iexact=no).exclude(status__in=['cancelled', 'rejected', 'expired']).order_by('-coverage_start').first()
        if not p: raise DomainError('Row has errors', field_errors={'policyno': ['Unknown policy no.' if no else 'Required']})
        emp = _emp(user, r.get('employeecode'))
        deps = []
        for k, _, rel in self.FAMILY:
            name = (r.get(f'{k}name') or '').strip()
            if name: deps.append({'name': name, 'relation': rel, 'dateOfBirth': _date_of(r, f'{k}dob')})
        en = InsuranceEnrollment.objects.filter(policy=p, employee=emp, status='enrolled').first()
        if en and en.dependants == [{**x, 'dateOfBirth': str(x['dateOfBirth']) if x['dateOfBirth'] else None} for x in deps] and not r.get('memberid'): raise im.Exists(emp.code)
        try: en = bs.enroll(user, authz, p, emp, sum_insured=_money(r.get('suminsured'), 'suminsured'), dependants=deps, member_id=(r.get('memberid') or '').strip())
        except DomainError as x:
            if x.field_errors: raise DomainError('Row has errors', field_errors={'employeecode' if 'employeeId' in x.field_errors else 'spousename': sum(x.field_errors.values(), [])})
            raise
        return en.pk, f'{p.policy_no} · {emp.code}'


class EmployeeDocumentKind:
    label, sheet, dept = 'Employee documents & licences (HR)', 'Employee documents', 'HR'
    columns = [('employeecode', 'Employee code', True, ''), ('employeename', 'Employee name (info)', False, 'Ignored on import'),
               ('doctype', 'Document type', True, 'Lists — e.g. driving_licence, crane_operator, welder, medical_fitness, education'),
               ('title', 'Title', False, 'e.g. B.E. Civil'), ('docnumber', 'Document no.', False, 'Aadhaar only masked: XXXX XXXX 1234'),
               ('issuedby', 'Issued by', False, ''), ('issuedon', 'Issued on', False, 'DD-MM-YYYY'), ('validto', 'Valid to', False, 'Needed for licences / fitness'),
               ('notes', 'Notes', False, '')]
    sensitive = ['docnumber']

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from hr import services as hs
        from hr.models import DOC_TYPES, EmployeeDocument
        emp = _emp(user, r.get('employeecode'), live=False)
        t = _choice(r.get('doctype'), list(DOC_TYPES), 'doctype', up=False)
        if not t: raise DomainError('Row has errors', field_errors={'doctype': ['Required']})
        num = (r.get('docnumber') or '').strip()
        q = EmployeeDocument.objects.filter(employee=emp, doc_type=t).exclude(status__in=['cancelled', 'rejected'])
        if q.filter(doc_number__iexact=num).exists() if num else q.exists() and t not in ('education', 'experience', 'other', 'professional'): raise im.Exists(f'{emp.code}/{t}')
        d = {'doc_type': t, 'title': (r.get('title') or DOC_TYPES[t][0]).strip(), 'doc_number': num, 'issued_by': (r.get('issuedby') or '').strip(),
             'issued_on': _date_of(r, 'issuedon'), 'valid_to': _date_of(r, 'validto'), 'notes': (r.get('notes') or '').strip()}
        try: x = hs.document_create(user, authz, emp, d)
        except DomainError as ex:
            if ex.field_errors: raise DomainError('Row has errors', field_errors={'validto' if 'validTo' in ex.field_errors else 'docnumber' if 'docNumber' in ex.field_errors else 'doctype': sum(ex.field_errors.values(), [])})
            raise
        return x.pk, x.document_no


class LoanOpeningKind:
    label, sheet, dept = 'Loans & advances outstanding (HR)', 'Loans & advances', 'HR'
    columns = [('employeecode', 'Employee code', True, ''), ('employeename', 'Employee name (info)', False, 'Ignored on import'),
               ('kind', 'Type', True, 'loan / salary_advance / festival_advance / site_advance'),
               ('outstanding', 'Outstanding today (₹)', True, 'Balance still to recover'), ('emisleft', 'Instalments left', True, '1–60 (advances max 3)'),
               ('firstrecovery', 'Recover from month', False, 'DD-MM-YYYY (default next month)'), ('purpose', 'Purpose', False, ''),
               ('reference', 'Old ref. / sanction no.', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        """Existing loan at go-live: outstanding becomes an active loan with an opening ledger event — no bank payment / GL posting
        (the balance already sits in the 'Employee loans & advances' ledger opening)."""
        from hr import access as acc
        from hr import payroll_services as pys
        from hr.payroll_models import LOAN_KINDS, EmployeeLoan, LoanEvent
        emp = _emp(user, r.get('employeecode'))
        if not acc.can(authz, 'employee', 'approve', emp): raise DomainError('Only HR admin can load opening loans', code='FORBIDDEN', field_errors={'employeecode': ['Not permitted']})
        kind = _choice(r.get('kind'), LOAN_KINDS, 'kind', up=False) or 'loan'
        amt = _money(r.get('outstanding'), 'outstanding')
        if not amt or amt <= 0: raise DomainError('Row has errors', field_errors={'outstanding': ['Positive amount']})
        try: n = int(Decimal(str(r.get('emisleft') or '0')))
        except InvalidOperation: n = 0
        ref = (r.get('reference') or '').strip()
        if EmployeeLoan.objects.filter(employee=emp, kind=kind, events__note='Outstanding at go-live').exclude(status__in=['cancelled', 'rejected', 'closed']).exists(): raise im.Exists(f'{emp.code}/{kind}')
        nxt = (business_date().replace(day=1) + timedelta(days=32)).replace(day=1)
        first = _date_of(r, 'firstrecovery') or nxt
        l = EmployeeLoan(org_id=emp.org_id, entity_id=emp.entity_id, project=emp.project, site=emp.site, employee=emp, created_by=user, updated_by=user,
                         kind=kind, principal=amt, interest_pct=Decimal('0'), installments=n, first_recovery=first,
                         purpose=((r.get('purpose') or '').strip() or 'Outstanding at go-live') + (f' (ref {ref})' if ref else ''))
        acc.need(authz, l, 'create_draft')
        try: pys._loan_validate(l)
        except DomainError as x:
            m = {'principal': 'outstanding', 'installments': 'emisleft', 'firstRecovery': 'firstrecovery', 'kind': 'kind'}
            if x.field_errors: raise DomainError('Row has errors', code=x.code, field_errors={m.get(k, 'employeecode'): v for k, v in x.field_errors.items()})
            raise DomainError('Row has errors', field_errors={'kind': [str(x)]})
        l.effective_date = business_date()
        l.document_no = next_document_no(emp.entity, l.DOC_TYPE)
        l.status, l.approved_at, l.disbursed_at, l.disbursed_by, l.disbursement_ref = 'active', timezone.now(), timezone.now(), user, ref or 'GO-LIVE OPENING'
        l.save()
        LoanEvent.objects.create(loan=l, kind='disburse', amount=amt, on=business_date(), source_key=f'loan:{l.pk}:disburse', note='Outstanding at go-live', actor=user)
        from hr.services import stamp
        stamp(l, user, 'create')
        audit('loan.opening_import', l, actor=user, data={'amount': str(amt), 'installments': n})
        return l.pk, l.document_no


class TradeKind:
    label, sheet, dept = 'Labour trades', 'Labour trades', 'Labour'
    columns = [('company', 'Company', True, ''), ('code', 'Trade code', True, 'e.g. MASON'), ('name', 'Trade name', True, 'e.g. Mason'),
               ('category', 'Skill category', True, 'unskilled / semi_skilled / skilled / highly_skilled (minimum wages)'),
               ('wageunit', 'Wage per', False, 'day / hour / month (default day)'), ('description', 'Description', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from labour import services as ls
        from labour.models import CATEGORIES, WAGE_UNITS, LabourTrade
        e = _entity(user, r.get('company'))
        code = re.sub(r'[^A-Z0-9_-]', '', (r.get('code') or '').upper())
        if code and LabourTrade.objects.filter(entity=e, code=code).exclude(status__in=['cancelled', 'rejected']).exists(): raise im.Exists(code)
        t = ls.trade_create(user, authz, e, {'code': code, 'name': r.get('name', ''), 'category': _choice(r.get('category'), CATEGORIES, 'category', up=False),
                                             'wage_unit': _choice(r.get('wageunit'), WAGE_UNITS, 'wageunit', up=False) or 'day',
                                             'description': (r.get('description') or '').strip()})
        return t.pk, t.code


class RateKind:
    label, sheet, dept = 'Labour wage rates', 'Labour wage rates', 'Labour'
    columns = [('company', 'Company', True, ''), ('trade', 'Trade code', True, 'From Labour trades'), ('rate', 'Wage rate (₹)', True, 'Per day / hour / month'),
               ('unit', 'Rate per', False, 'day / hour / month (default day)'), ('validfrom', 'Valid from', True, 'DD-MM-YYYY'), ('validto', 'Valid to', False, ''),
               ('project', 'Project code', False, 'Blank = company-wide'), ('site', 'Site code', False, ''), ('contractor', 'Contractor', False, 'Vendor legal name — blank = all'),
               ('normalhours', 'Normal hours / day', False, 'Default 8'), ('otmultiplier', 'OT multiplier', False, 'Default 2'), ('basis', 'Basis / notification', False, 'e.g. State MW notification 2026')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from labour import services as ls
        from labour.models import WAGE_UNITS, LabourRate, LabourTrade
        from vendors.models import Vendor
        e = _entity(user, r.get('company'))
        t = LabourTrade.objects.filter(entity=e, code__iexact=(r.get('trade') or '').strip()).exclude(status__in=['cancelled', 'rejected']).first()
        if not t: raise DomainError('Row has errors', field_errors={'trade': ['Unknown trade code' if r.get('trade') else 'Required']})
        if t.status != 'approved': raise DomainError('Row has errors', field_errors={'trade': [f'{t.code} is not approved yet — approve it in Labour → Labour Types, then upload the rates again']})
        d = {'trade': t, 'rate': _money(r.get('rate'), 'rate'), 'unit': _choice(r.get('unit'), WAGE_UNITS, 'unit', up=False) or 'day',
             'valid_from': _date_of(r, 'validfrom', True), 'valid_to': _date_of(r, 'validto'), 'basis': (r.get('basis') or '').strip()[:200]}
        for col, f in (('normalhours', 'normal_hours'), ('otmultiplier', 'ot_multiplier')):
            v = _money(r.get(col), col)
            if v is not None: d[f] = v
        d['project'] = _project(user, r['project']) if r.get('project') else None
        d['site'] = _site(d['project'], r['site']) if r.get('site') and d['project'] else None
        d['contractor'] = None
        if r.get('contractor'):
            d['contractor'] = Vendor.objects.filter(entity=e, legal_name__iexact=r['contractor'].strip()).first()
            if not d['contractor']: raise DomainError('Row has errors', field_errors={'contractor': ['Unknown contractor']})
        if LabourRate.objects.filter(entity=e, trade=t, contractor=d['contractor'], project=d['project'], site=d['site'], valid_from=d['valid_from']).exclude(
                status__in=['cancelled', 'rejected']).exists(): raise im.Exists(t.code)
        x = ls.rate_create(user, authz, e, d)
        return x.pk, x.document_no


class ContractKind:
    label, sheet, dept = 'Client contracts (LOA / agreement)', 'Contracts', 'Management'
    columns = [('project', 'Project code', True, ''), ('authority', 'Client authority', True, 'e.g. NHAI PIU Bhopal'), ('nitno', 'NIT / tender no.', True, ''),
               ('title', 'Work name', True, ''), ('estimatedvalue', 'Estimated cost put to tender (₹)', False, 'Default = contract value'),
               ('bidvalue', 'Our bid value (₹)', False, 'Default = contract value'), ('loano', 'LOA no.', True, ''), ('loadate', 'LOA date', True, 'DD-MM-YYYY'),
               ('agreementno', 'Agreement no.', True, ''), ('agreementdate', 'Agreement date', True, ''), ('contractvalue', 'Contract value (₹)', True, ''),
               ('commencementdate', 'Appointed / start date', True, ''), ('completiondate', 'Scheduled completion', True, ''),
               ('engineer', 'Engineer / AE / IE', False, ''), ('notes', 'Notes', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        """Contract signed before BridgeLink: the tender is recorded as already won (legacy), the agreement is a DRAFT that goes through the
        normal attach-signed-agreement → submit → independent approval."""
        import datetime as dt
        from zoneinfo import ZoneInfo
        from procurement.receipts import require
        from projects import tenders as ts
        from projects.models import ClientAgreement, Tender
        p = _project(user, r.get('project'))
        no = (r.get('agreementno') or '').strip()
        if no and ClientAgreement.objects.filter(entity_id=p.entity_id, agreement_key=ts.normal(no)).exists(): raise im.Exists(no)
        cv = _money(r.get('contractvalue'), 'contractvalue')
        if not cv or cv <= 0: raise DomainError('Row has errors', field_errors={'contractvalue': ['Positive amount']})
        loa, agd = _date_of(r, 'loadate', True), _date_of(r, 'agreementdate', True)
        start, end = _date_of(r, 'commencementdate', True), _date_of(r, 'completiondate', True)
        bid = _money(r.get('bidvalue'), 'bidvalue') or cv
        t = Tender.objects.filter(entity_id=p.entity_id, authority_key=ts.normal(r.get('authority') or ''), nit_key=ts.normal(r.get('nitno') or '')).first()
        if t and t.project_id != p.pk: raise DomainError('Row has errors', field_errors={'nitno': ['This NIT is registered on another project']})
        if not t:
            t = Tender(org_id=p.org_id, entity_id=p.entity_id, project=p, created_by=user, updated_by=user)
            require(authz, t, 'create_draft')
            ts.set_tender(t, {'nit_no': (r.get('nitno') or '').strip(), 'authority': (r.get('authority') or '').strip(), 'title': (r.get('title') or '').strip()[:300],
                              'publication_date': loa, 'submission_deadline': dt.datetime.combine(loa, dt.time(17), ZoneInfo('Asia/Kolkata')),
                              'estimated_value': _money(r.get('estimatedvalue'), 'estimatedvalue') or cv, 'bid_value': bid,
                              'completion_days': max((end - start).days, 1) if start and end else 1, 'location': p.name[:300]})
            t.status, t.result_date = 'won', loa
            t.result_note = 'Contract signed before BridgeLink — recorded by go-live import'
            t.document_no = next_document_no(p.entity, 'TND')
            ts.changed(t, user, 'legacy_import', t.result_note)
        elif t.status != 'won': raise DomainError('Row has errors', field_errors={'nitno': [f'Tender {t.document_no} is {t.status} — finish it in Tenders']})
        a = ts.agreement_create(user, t, t.version, authz, loa_no=(r.get('loano') or '').strip(), loa_date=loa, agreement_no=no, agreement_date=agd, contract_value=cv,
                                commencement_date=start, completion_date=end, engineer=(r.get('engineer') or '').strip(), notes=(r.get('notes') or '').strip(),
                                variation_reason='' if cv == bid else 'Contract value as signed (go-live import)')
        return a.pk, a.document_no


class SecurityKind:
    label, sheet, dept = 'EMD / BG / security deposits', 'EMD & BG', 'Management'
    columns = [('agreementno', 'Agreement no.', True, 'From the Contracts sheet'), ('kind', 'Type', True, 'emd / performance_bg / security_deposit'),
               ('form', 'Form', True, 'bank_guarantee / cash / fdr'), ('instrumentno', 'BG / FDR / UTR no.', True, ''), ('bank', 'Bank', True, ''),
               ('issuedate', 'Issue date', True, 'DD-MM-YYYY'), ('amount', 'Amount (₹)', True, ''), ('expirydate', 'Valid to', False, 'Required for BG'),
               ('claimdeadline', 'Claim period ends', False, 'Required for BG'), ('returndue', 'Expected return', False, 'Cash / FDR'),
               ('custodian', 'Held by', True, 'e.g. Accounts HO / client'), ('notes', 'Notes', False, '')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from projects import securities as ss
        from projects.models import ClientAgreement, ContractSecurity
        from projects.tenders import normal
        no = (r.get('agreementno') or '').strip()
        a = ClientAgreement.objects.filter(org_id=user.org_id, agreement_key=normal(no)).select_related('tender').first() if no else None
        if not a: raise DomainError('Row has errors', field_errors={'agreementno': ['Unknown agreement no.' if no else 'Required']})
        kind = _choice(r.get('kind'), list(ss.KINDS), 'kind', up=False)
        inst, bank = (r.get('instrumentno') or '').strip(), (r.get('bank') or '').strip()
        if ContractSecurity.objects.filter(entity_id=a.entity_id, bank_key=normal(bank), instrument_key=normal(inst)).exists(): raise im.Exists(inst)
        try:
            x = ss.create(user, a.tender, authz, agreement=None if kind == 'emd' else a, kind=kind, form=_choice(r.get('form'), list(ss.FORMS), 'form', up=False),
                          instrument_no=inst, bank=bank, issue_date=_date_of(r, 'issuedate', True), amount=_money(r.get('amount'), 'amount') or Decimal('0'),
                          expiry_date=_date_of(r, 'expirydate'), claim_deadline=_date_of(r, 'claimdeadline'), return_due_date=_date_of(r, 'returndue'),
                          custodian=(r.get('custodian') or '').strip(), notes=(r.get('notes') or '').strip())
        except DomainError as ex:
            if ex.field_errors: raise
            raise DomainError('Row has errors', code=ex.code, field_errors={'agreementno' if ex.code == 'APPROVED_AGREEMENT_REQUIRED' else 'kind': [str(ex)]})
        return x.pk, x.document_no


class MachineSpecKind:
    label, sheet, dept = 'Machine technical specs', 'Machine specs', 'Plant'
    columns = [('company', 'Company', True, ''), ('machine', 'Machine code', True, 'From Plant & machinery'), ('capacity', 'Capacity', False, 'e.g. 80'),
               ('capacityunit', 'Capacity unit', False, 't / m³ / m³/h / kVA / cfm / m'), ('fueltype', 'Fuel', False, 'diesel / petrol / electric / none'),
               ('tanklitres', 'Tank (litres)', False, ''), ('fuelnorm', 'Fuel norm (L per hour / km)', False, 'Required for diesel / petrol'),
               ('tolerancepct', 'Fuel tolerance %', False, 'Default 20'), ('attachments', 'Attachments', False, 'e.g. 45 m boom, 6 m jib'),
               ('inspectionparams', 'Daily check points', False, 'Separate with ;'), ('effectivefrom', 'Effective from', False, 'Default today')]
    sensitive = []

    def allowed(self, user, authz, job): return True

    def create(self, user, authz, job, r):
        from plant import services as ps
        from plant.models import FUEL_TYPES, Machine
        e = _entity(user, r.get('company'))
        m = Machine.objects.filter(entity=e, code__iexact=(r.get('machine') or '').strip()).exclude(status__in=['cancelled', 'rejected', 'retired']).first()
        if not m: raise DomainError('Row has errors', field_errors={'machine': ['Unknown machine code' if r.get('machine') else 'Required']})
        if m.specs.exclude(status__in=['cancelled', 'rejected']).exists(): raise im.Exists(m.code)
        d = {'capacity': _money(r.get('capacity'), 'capacity'), 'capacity_unit': (r.get('capacityunit') or '').strip(),
             'fuel_type': _choice(r.get('fueltype'), FUEL_TYPES, 'fueltype', up=False) or 'diesel', 'tank_litres': _money(r.get('tanklitres'), 'tanklitres'),
             'fuel_norm': _money(r.get('fuelnorm'), 'fuelnorm'), 'tolerance_pct': _money(r.get('tolerancepct'), 'tolerancepct') or Decimal('20'),
             'attachments': (r.get('attachments') or '').strip()[:500], 'meter_unit': m.meter_unit,
             'inspection_params': '\n'.join(x.strip() for x in (r.get('inspectionparams') or '').split(';') if x.strip()),
             'effective_from': _date_of(r, 'effectivefrom') or business_date(), 'change_note': 'Go-live import'}
        try: sp = ps.spec_create(user, authz, m, d)
        except DomainError as ex:
            if ex.field_errors:
                mp = {'fuelNorm': 'fuelnorm', 'tolerancePct': 'tolerancepct', 'fuelType': 'fueltype', 'capacity': 'capacity', 'tankLitres': 'tanklitres'}
                raise DomainError('Row has errors', field_errors={mp.get(k, 'machine'): v for k, v in ex.field_errors.items()})
            raise
        return sp.pk, sp.document_no


SHEETS = [CompanyKind(), ProjectKind(), SiteKind(), ContractKind(), SecurityKind(), EmployeeKind(), LeaveOpeningKind(), HolidayKind(), InsurancePolicyKind(),
          InsuranceMemberKind(), EmployeeDocumentKind(), LoanOpeningKind(), VendorKind(), UnitKind(), CategoryKind(), SheetItemKind(), StoreKind(),
          OpeningStockKind(), AssetKind(), MachineKind(), MachineSpecKind(), LedgerKind(), LedgerOpeningKind(), WorkItemKind(), BoqKind(), TradeKind(),
          RateKind(), SheetWorkerKind()]
KIND_OF = {'Company': 'company', 'Projects': 'projects', 'Sites': 'sites', 'Employees': 'employees', 'Leave opening': 'leave_opening', 'Holidays': 'holidays',
           'Vendors': 'vendors', 'Units': 'units', 'Item categories': 'item_categories', 'Items': 'items', 'Stores': 'stores', 'Opening stock': 'opening_stock',
           'Assets': 'assets', 'Plant & machinery': 'machines', 'Ledgers': 'ledgers', 'Ledger opening': 'ledger_opening', 'Work items': 'work_items',
           'Client BOQ': 'client_boq', 'Labour workers': 'labour_workers_sheet', 'Contracts': 'contracts', 'EMD & BG': 'securities',
           'Insurance policies': 'insurance_policies', 'Insurance members': 'insurance_members', 'Employee documents': 'employee_documents',
           'Loans & advances': 'loan_openings', 'Machine specs': 'machine_specs', 'Labour trades': 'labour_trades', 'Labour wage rates': 'labour_rates'}
ADMINS = ('SUPER_ADMIN', 'ORG_ADMIN')
# department → who downloads / uploads its sheets (admins always can); the services still check every row
DEPTS = [
    {'key': 'management', 'label': 'Company & projects', 'owner': 'Management / Planning', 'sheets': ['Company', 'Projects', 'Sites', 'Contracts', 'EMD & BG', 'Work items', 'Client BOQ'],
     'roles': ('PROJECT_MANAGER', 'PMO_PLANNER', 'BILLING_ENGINEER', 'CONTRACTS_MAKER')},
    {'key': 'hr', 'label': 'HR & payroll', 'owner': 'HR', 'sheets': ['Employees', 'Leave opening', 'Holidays', 'Insurance policies', 'Insurance members',
     'Employee documents', 'Loans & advances'], 'roles': ('HR_ADMIN', 'PAYROLL_MAKER')},
    {'key': 'purchase', 'label': 'Vendors & contractors', 'owner': 'Purchase / Contracts', 'sheets': ['Vendors'],
     'roles': ('VENDOR_ADMIN', 'PROCUREMENT_BUYER', 'PROCUREMENT_APPROVER', 'CONTRACTS_MAKER')},
    {'key': 'stores', 'label': 'Item master & stores', 'owner': 'Stores', 'sheets': ['Units', 'Item categories', 'Items', 'Stores', 'Opening stock'],
     'roles': ('STORE_KEEPER', 'STORE_CHECKER', 'PROCUREMENT_BUYER')},
    {'key': 'assets', 'label': 'Assets & machinery', 'owner': 'Accounts / Plant', 'sheets': ['Assets', 'Plant & machinery', 'Machine specs'],
     'roles': ('ASSET_CUSTODIAN', 'PLANT_DISPATCHER', 'MAINTENANCE_CHECKER', 'ACCOUNTANT')},
    {'key': 'accounts', 'label': 'Accounts & ledgers', 'owner': 'Accounts', 'sheets': ['Ledgers', 'Ledger opening'],
     'roles': ('ACCOUNTANT', 'FINANCE_CHECKER', 'AP_AR_MAKER')},
    {'key': 'labour', 'label': 'Site labour', 'owner': 'Site / Labour', 'sheets': ['Labour trades', 'Labour wage rates', 'Labour workers'], 'roles': ('LABOUR_SUPERVISOR', 'SITE_ENGINEER', 'PROJECT_MANAGER', 'HR_ADMIN')},
]
DEPT_OF = {sh: d for d in DEPTS for sh in d['sheets']}


def sheet_ok(authz, sheet): return authz.has_any_role(*ADMINS, *DEPT_OF[sheet]['roles'])


def my_sheets(authz, dept=None):
    out = [k for k in SHEETS if sheet_ok(authz, k.sheet) and (not dept or DEPT_OF[k.sheet]['key'] == dept)]
    if dept and dept not in {d['key'] for d in DEPTS}: raise DomainError('Unknown department', field_errors={'dept': ['Unknown']})
    return out


def register():
    for k in SHEETS: im.KINDS.setdefault(KIND_OF[k.sheet], k)


register()


# ---- workbook ------------------------------------------------------------------------------------------------------------
def _can_download(authz): return bool(my_sheets(authz))


def _missing(e):
    m = []
    if e.basic_monthly <= 0: m.append('salary')
    if not e.bank_account: m.append('bank')
    if e.pf_applicable and not e.uan: m.append('UAN')
    if not e.mobile: m.append('mobile')
    if not e.date_of_birth: m.append('DOB')
    if not e.pan: m.append('PAN')
    return ', '.join(m)


def _prefill(user, names):
    from core.models import LegalEntity
    from hr.models import Employee
    if not names & {'Company', 'Employees', 'Leave opening'}: return {}
    ents = list(LegalEntity.objects.filter(org_id=user.org_id, is_active=True).order_by('code'))
    company = [[x.code, x.name, x.legal_type, x.gstin, x.pan, x.cin, x.registration_number, x.address, x.city, x.state, x.pincode, x.email, x.phone, x.website] for x in ents]
    emps = list(Employee.objects.filter(org_id=user.org_id, status__in=['active', 'notice', 'draft']).select_related('entity', 'project', 'site').order_by('entity__code', 'code'))
    d = lambda v: v.strftime('%d-%m-%Y') if v else ''
    employees = [[e.code, e.entity.code, e.first_name, e.last_name, e.designation, e.department, e.grade, e.employment_type, d(e.date_of_joining), e.mobile,
                  e.official_email, e.personal_email, d(e.date_of_birth), e.gender, e.father_name, '', '', '', '', '', '', '', '', '', '', '', '', '', '', '', '',
                  e.project.code if e.project_id else '', e.site.code if e.site_id else '',
                  e.emergency_name, e.emergency_phone, e.blood_group, e.marital_status, _missing(e)] for e in emps]
    leave = [[e.code, f'{e.first_name} {e.last_name}'.strip()] for e in emps if e.status != 'draft']
    return {'Company': company, 'Employees': employees, 'Leave opening': leave}


def _lists(user):
    from core.models import LegalEntity, Project, Site
    from hr.models import DEPARTMENTS, EMPLOYMENT_TYPES, GRADES
    from hr.time_models import HOLIDAY_KINDS
    from labour.models import LabourTrade
    from accounting.models import AccountGroup, GlAccount
    from assets.models import CATEGORY_POLICY, METHODS
    from masters.models import Item, ItemCategory, Uom, Warehouse
    from projects.models import WorkItem
    from plant.models import CATEGORY_INFO, OWNERSHIP, RATE_BASIS
    from projects.models import CLIENT_AUTHORITIES, CONTRACT_MODES, WORK_TYPES
    from hr.benefits_models import POLICY_KINDS
    from hr.models import DOC_TYPES
    from hr.payroll_models import LOAN_KINDS
    from labour.models import CATEGORIES as LCATS, WAGE_UNITS
    from plant.models import FUEL_TYPES, Machine
    o = user.org_id
    return [('Company', [x.code for x in LegalEntity.objects.filter(org_id=o, is_active=True).order_by('code')]),
            ('Project', [p.code for p in Project.objects.filter(org_id=o).order_by('code')]),
            ('Site (project/site)', [f'{s.project.code}/{s.code}' for s in Site.objects.filter(project__org_id=o).select_related('project').order_by('project__code', 'code')]),
            ('Client authority', CLIENT_AUTHORITIES), ('Work type', WORK_TYPES), ('Contract mode', CONTRACT_MODES),
            ('Department', DEPARTMENTS), ('Grade', GRADES), ('Employment type', EMPLOYMENT_TYPES), ('Gender', ['male', 'female', 'other']), ('Yes / no', ['yes', 'no']),
            ('Holiday kind', HOLIDAY_KINDS), ('Vendor type', VendorKind.TYPES),
            ('Unit (UOM)', list(Uom.objects.filter(org_id=o, is_active=True).order_by('code').values_list('code', flat=True))),
            ('Item category', list(ItemCategory.objects.filter(org_id=o).order_by('name').values_list('name', flat=True))),
            ('Labour trade', list(LabourTrade.objects.filter(org_id=o).order_by('code').values_list('code', flat=True))),
            ('ID type', ['aadhaar', 'voter_id', 'driving_licence', 'other']), ('Pay mode', ['bank', 'upi', 'cash']),
            ('Store', list(Warehouse.objects.filter(org_id=o, status='active').order_by('code').values_list('code', flat=True))),
            ('Item', list(Item.objects.filter(org_id=o, is_active=True).order_by('code').values_list('code', flat=True))),
            ('Asset category', list(CATEGORY_POLICY)), ('Depreciation method', METHODS),
            ('Machine category', list(CATEGORY_INFO)), ('Owned / rented', OWNERSHIP), ('Rate basis', RATE_BASIS),
            ('Account group (company/code)', [f'{g.entity.code}/{g.code} {g.name}' for g in AccountGroup.objects.filter(org_id=o, is_active=True, children__isnull=True).select_related('entity').order_by('entity__code', 'sort')]),
            ('Ledger (company/code)', [f'{a.entity.code}/{a.code} {a.name}' for a in GlAccount.objects.filter(org_id=o, status='approved', posting_allowed=True).select_related('entity').order_by('entity__code', 'code')]),
            ('Ledger type', ['ledger', 'bank', 'cash', 'tax']),
            ('Work item (approved)', list(WorkItem.objects.filter(org_id=o, status='approved').order_by('code').values_list('code', flat=True))),
            ('Policy type', POLICY_KINDS), ('Document type', list(DOC_TYPES)), ('Loan type', LOAN_KINDS), ('Skill category', LCATS), ('Wage per', WAGE_UNITS),
            ('Security type', ['emd', 'performance_bg', 'security_deposit']), ('Security form', ['bank_guarantee', 'cash', 'fdr']), ('Fuel', FUEL_TYPES),
            ('Machine code', list(Machine.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected', 'retired']).order_by('code').values_list('code', flat=True)))]


DROPDOWNS = {'clientauthority': 'Client authority', 'worktype': 'Work type', 'contractmode': 'Contract mode', 'department': 'Department', 'grade': 'Grade',
             'employmenttype': 'Employment type', 'gender': 'Gender', 'pfapplicable': 'Yes / no', 'esiapplicable': 'Yes / no', 'kind': 'Holiday kind',
             'vendortype': 'Vendor type', 'uom': 'Unit (UOM)', 'category': 'Item category', 'trade': 'Labour trade', 'idtype': 'ID type', 'paymode': 'Pay mode',
             'company': 'Company', 'project': 'Project', 'lottracked': 'Yes / no', 'project_code': 'Project', 'critical': 'Yes / no', 'calibration_required': 'Yes / no'}
SHEET_DROPDOWNS = {'Assets': {'category': 'Asset category', 'method': 'Depreciation method'},
                   'Plant & machinery': {'category': 'Machine category', 'ownership': 'Owned / rented', 'ratebasis': 'Rate basis'},
                   'Opening stock': {'store': 'Store', 'item': 'Item'}, 'Stores': {},
                   'Ledgers': {'kind': 'Ledger type', 'needsproject': 'Yes / no'}, 'Work items': {'unit': 'Unit (UOM)'}, 'Client BOQ': {'work': 'Work item (approved)'},
                   'Contracts': {'kind': None}, 'EMD & BG': {'kind': 'Security type', 'form': 'Security form'},
                   'Insurance policies': {'kind': 'Policy type', 'coversdependants': 'Yes / no'}, 'Employee documents': {'doctype': 'Document type'},
                   'Loans & advances': {'kind': 'Loan type'}, 'Labour trades': {'category': 'Skill category', 'wageunit': 'Wage per'},
                   'Labour wage rates': {'unit': 'Wage per'}, 'Machine specs': {'machine': 'Machine code', 'fueltype': 'Fuel'}}


def workbook(user, dept=None):
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    sheets = my_sheets(Authz(user), dept)
    if not sheets: raise DomainError('Your role has no go-live sheet to fill here', code='FORBIDDEN', status=403)
    names = {k.sheet for k in sheets}
    title = next(d['label'] for d in DEPTS if d['key'] == dept) if dept else 'All departments'
    wb = Workbook()
    head = Font(name='Poppins', bold=True, color='FFFFFF')
    fill, req_fill = PatternFill('solid', fgColor=BRAND), PatternFill('solid', fgColor='0E121D')
    readme = wb.active
    readme.title = 'Read me'
    lines = [(f'BridgeLink go-live data — {title}', True), (f'Downloaded {timezone.localtime():%d-%m-%Y %H:%M} by {user.get_full_name() or user.email}', False), ('', False),
             ('How to use', True), ('1. Each sheet belongs to one department (below). Send the sheet to that department; they fill one row per record.', False),
             ('2. Dark header = required column. Hover a header for help. Valid codes are on the Lists sheet (dropdowns in most columns).', False),
             ('3. Company and Employees already show what BridgeLink has. Fill only the blank cells — a blank cell never clears a value.', False),
             ('4. Dates as DD-MM-YYYY. Amounts as plain numbers (no ₹ or commas needed).', False),
             ('5. Upload the filled file at Settings → Go-live data (or the Data import page of your module). Check shows every error per row; nothing is saved until you import.', False),
             ('6. Fix errors and upload the same file again — rows already imported are skipped.', False), ('', False), ('Sheet → department', True)]
    lines += [(f'{k.sheet}  →  {DEPT_OF[k.sheet]["owner"]}   ({k.label})', False) for k in sheets]
    lines += [('', False), ('Salary needs: Employees (basic + allowances, PF/ESI, bank, UAN), Leave opening, Holidays. Attendance needs: Employees + Sites (radius).', False)]
    for i, (t, b) in enumerate(lines, start=1):
        c = readme.cell(row=i, column=1, value=t)
        c.font = Font(name='Poppins', bold=b, size=14 if i == 1 else 11, color=BRAND if b else '0E121D')
    readme.column_dimensions['A'].width = 130
    lists = _lists(user)
    ls = wb.create_sheet('Lists')
    ref = {}
    for ci, (name, vals) in enumerate(lists, start=1):
        c = ls.cell(row=1, column=ci, value=name); c.font, c.fill = head, fill
        for ri, v in enumerate(vals, start=2): ls.cell(row=ri, column=ci, value=v)
        col = get_column_letter(ci)
        ls.column_dimensions[col].width = max(14, min(40, max([len(name)] + [len(str(v)) for v in vals]) + 2))
        if vals: ref[name] = f"Lists!${col}$2:${col}${len(vals) + 1}"
    pre = _prefill(user, names)
    for k in sheets:
        ws = wb.create_sheet(k.sheet, index=len(wb.sheetnames) - 1)
        for ci, (key, title, req, hint) in enumerate(k.columns, start=1):
            c = ws.cell(row=1, column=ci, value=title + (' *' if req else ''))
            c.font, c.fill, c.alignment = head, req_fill if req else fill, Alignment(wrap_text=True, vertical='center')
            if hint: c.comment = Comment(hint, 'BridgeLink')
            ws.column_dimensions[get_column_letter(ci)].width = max(14, min(34, len(title) + 4))
            lst = SHEET_DROPDOWNS.get(k.sheet, {}).get(key) or DROPDOWNS.get(key)
            if lst and ref.get(lst):
                dv = DataValidation(type='list', formula1=ref[lst], allow_blank=True, showErrorMessage=False)
                ws.add_data_validation(dv)
                dv.add(f'{get_column_letter(ci)}2:{get_column_letter(ci)}2000')
        for ri, row in enumerate(pre.get(k.sheet, []), start=2):
            for ci, v in enumerate(row, start=1): ws.cell(row=ri, column=ci, value=v or None)
        ws.freeze_panes = 'B2' if k.sheet in ('Employees', 'Leave opening') else 'A2'
        ws.row_dimensions[1].height = 32
    buf = io.BytesIO()
    wb.save(buf)
    audit('import.workbook_downloaded', None, actor=user, org_id=user.org_id, object_type='autofill.importjob', object_id='workbook', data={'sheets': sorted(names)})
    return buf.getvalue()


# ---- check + import ------------------------------------------------------------------------------------------------------
def read_sheets(filename, content):
    if not (filename or '').lower().endswith('.xlsx'): raise DomainError('Upload the go-live workbook (.xlsx)', code='BAD_FILE', field_errors={'file': ['Not .xlsx']})
    if len(content) > im.MAX_BYTES * 2: raise DomainError('File is larger than 10 MB', code='FILE_TOO_LARGE', field_errors={'file': ['Too large']})
    import openpyxl
    try: wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception: raise DomainError('Could not read this Excel file', code='BAD_FILE', field_errors={'file': ['Unreadable']})
    out = []
    for k in SHEETS:
        if k.sheet not in wb.sheetnames: continue
        rows = []
        for r in wb[k.sheet].iter_rows(values_only=True):
            rows.append(['' if c is None else (c.strftime('%Y-%m-%d') if hasattr(c, 'strftime') else (str(int(c)) if isinstance(c, float) and c.is_integer() else str(c))) for c in r])
        rows = [r for r in rows if any(str(c).strip() for c in r)]
        if len(rows) < 2: continue
        if len(rows) - 1 > im.MAX_ROWS: raise DomainError(f'{k.sheet}: at most {im.MAX_ROWS} rows', code='TOO_MANY_ROWS', field_errors={'file': [k.sheet]})
        headers = [_norm(h) for h in rows[0]]
        keys = {_norm(title): key for key, title, _, _ in k.columns} | {key: key for key, *_ in k.columns}
        head = [keys.get(h, h) for h in headers]
        data = [{head[i]: str(v).strip() for i, v in enumerate(r) if i < len(head) and head[i]} for r in rows[1:]]
        missing = [title for key, title, req, _ in k.columns if req and key not in head]
        out.append((k, data, missing))
    if not out: raise DomainError('No filled sheet found — use the go-live workbook from BridgeLink', code='EMPTY_FILE', field_errors={'file': ['Empty']})
    return out


def _run(user, jobs_rows, commit):
    """Each (job, rows) in order. Check: everything in one transaction rolled back at the end (cross-sheet references work)."""
    results = []
    if commit:
        for job, rows in jobs_rows: results.append(im._process(user, job, rows, commit=True))
        return results
    try:
        with transaction.atomic():
            for job, rows in jobs_rows: results.append(im._process(user, job, rows, commit=True))
            raise im._Rollback
    except im._Rollback:
        pass
    for res in results:
        for r in res:
            r['status'] = {'created': 'valid', 'failed': 'error'}.get(r['status'], r['status'])
            if r['status'] == 'valid': r['record_id'], r['record_ref'] = None, ''
    return results


def check(user, filename, content):
    authz = Authz(user)
    if not _can_download(authz): raise DomainError('Your role has no go-live sheet to import', code='FORBIDDEN', status=403)
    sheets = read_sheets(filename, content)
    sha = hashlib.sha256(content).hexdigest()
    jobs_rows = []
    for k, rows, missing in sheets:
        kind = KIND_OF[k.sheet]
        job = ImportJob(org_id=user.org_id, kind=kind, filename=f'{(filename or "")[:200]} · {k.sheet}', file_sha256=sha, created_by=user)
        if missing: raise DomainError(f'{k.sheet}: missing column(s) {", ".join(missing)} — download the workbook again', code='MISSING_COLUMNS', field_errors={'file': missing})
        jobs_rows.append((job, rows))
    results = _run(user, jobs_rows, commit=False)
    out = []
    for (job, _), res in zip(jobs_rows, results):
        sheet = next(k.sheet for k in SHEETS if KIND_OF[k.sheet] == job.kind)
        if not sheet_ok(authz, sheet) or not im.KINDS[job.kind].allowed(user, authz, job):
            for r in res: r.update(status='error', errors=[{'field': '', 'message': f'{sheet} is filled by {DEPT_OF[sheet]["owner"]} — your role cannot import it'}], record_id=None, record_ref='')
        job.save()
        im._store(job, res)
        job.save()
        out.append(job)
    audit('import.workbook_checked', None, actor=user, org_id=user.org_id, object_type='autofill.importjob', object_id=str(out[0].pk),
          data={'sheets': [j.kind for j in out], 'rows': sum(j.total for j in out), 'errors': sum(j.errors for j in out)})
    return out


def commit(user, job_ids, filename, content):
    authz = Authz(user)
    sha = hashlib.sha256(content).hexdigest()
    with transaction.atomic():
        jobs = {str(j.pk): j for j in ImportJob.objects.select_for_update().filter(pk__in=job_ids, org_id=user.org_id, created_by=user)}
        if not jobs or len(jobs) != len(set(map(str, job_ids))): raise DomainError('Check the file again', code='NOT_FOUND', status=404)
        if any(j.status != 'validated' for j in jobs.values()): raise DomainError('This file was already imported; check the corrected file again', code='ALREADY_COMMITTED', status=409)
        if any(j.file_sha256 != sha for j in jobs.values()): raise DomainError('This is not the file that was checked; check it again', code='FILE_CHANGED', status=409)
        by_kind = {j.kind: j for j in jobs.values()}
        jobs_rows = [(by_kind[KIND_OF[k.sheet]], rows) for k, rows, _ in read_sheets(filename, content) if KIND_OF[k.sheet] in by_kind
                     and sheet_ok(authz, k.sheet) and im.KINDS[KIND_OF[k.sheet]].allowed(user, authz, by_kind[KIND_OF[k.sheet]])]
        for (job, _), res in zip(jobs_rows, _run(user, jobs_rows, commit=True)):
            im._store(job, res)
            job.status, job.committed_at = 'committed', timezone.now()
            job.save()
        for j in jobs.values():
            if j.status == 'validated': j.status, j.committed_at = 'committed', timezone.now(); j.save()
        audit('import.workbook_committed', None, actor=user, org_id=user.org_id, object_type='autofill.importjob', object_id=str(next(iter(jobs))),
              data={'created': sum(j.created for j in jobs.values()), 'failed': sum(j.errors for j in jobs.values())})
    order = [KIND_OF[k.sheet] for k in SHEETS]
    return sorted(jobs.values(), key=lambda j: order.index(j.kind) if j.kind in order else 99)


# ---- overview ------------------------------------------------------------------------------------------------------------
def _m(label, done, total=None, hint=''):
    return {'label': label, 'done': done, 'total': total, 'hint': hint}


def status(user):
    """Readiness per department for the overview page: what is already in BridgeLink and what is still missing."""
    from django.db.models import Q
    from core.models import LegalEntity, Project, Site
    from hr.models import Employee
    from hr.time_models import Holiday, LeaveLedger, Shift
    from labour.models import LabourTrade, LabourWorker
    from masters.models import Item, ItemCategory, Uom, Warehouse
    from vendors.models import Vendor
    from assets.models import Asset
    from plant.models import Machine
    from procurement.models import StockAdjustment
    from accounting.models import AccountGroup, GlAccount, Voucher
    from projects.models import BillOfQuantities, ClientAgreement, ContractSecurity, WorkItem
    from hr.benefits_models import InsuranceEnrollment, InsurancePolicy
    from hr.models import EmployeeDocument
    from labour.models import LabourRate
    from plant.models import MachineSpec
    authz, o = Authz(user), user.org_id
    today = timezone.localdate()
    ents = LegalEntity.objects.filter(org_id=o, is_active=True)
    sites = Site.objects.filter(project__org_id=o)
    emp = Employee.objects.filter(org_id=o, status__in=['active', 'notice'])
    n = emp.count()
    vend = Vendor.objects.filter(org_id=o)
    items = Item.objects.filter(org_id=o, is_active=True)
    metrics = {
        'management': [_m('Client contracts entered', ClientAgreement.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count(),
                          hint='Contracts sheet — then attach the signed agreement and approve'),
                       _m('EMD / BG / security deposits', ContractSecurity.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                       _m('Client agreements approved', ClientAgreement.objects.filter(org_id=o, status='approved').count(), hint='Projects → Tenders & agreements'),
                       _m('Work items approved', WorkItem.objects.filter(org_id=o, status='approved').count()),
                       _m('Client BOQs', BillOfQuantities.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                       _m('Companies with GSTIN, PAN & address', ents.exclude(gstin='').exclude(pan='').exclude(address='').count(), ents.count()),
                       _m('Projects', Project.objects.filter(org_id=o).count(), hint='Every running project'),
                       _m('Sites', sites.count(), hint='Each work front / casting yard'),
                       _m('Sites with location for attendance', sites.exclude(latitude=None).count(), sites.count())],
        'hr': [_m('Active employees', n), _m('Salary entered', emp.filter(basic_monthly__gt=0).count(), n), _m('Bank account', emp.exclude(bank_account='').count(), n),
               _m('UAN (PF members)', emp.filter(pf_applicable=True).exclude(uan='').count(), emp.filter(pf_applicable=True).count()),
               _m('Mobile', emp.exclude(mobile='').count(), n), _m('Placed on a project', emp.exclude(project=None).count(), n),
               _m('Login for attendance', emp.exclude(user=None).count(), n),
               _m('Leave opening entered', LeaveLedger.objects.filter(employee__in=emp, kind='opening').values('employee').distinct().count(), n),
               _m(f'Holidays in {today.year}', Holiday.objects.filter(org_id=o, date__year=today.year).count(), hint='Company + festival holidays'),
               _m('Emergency contact', emp.exclude(emergency_phone='').count(), n),
               _m('Health insurance policies', InsurancePolicy.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
               _m('Covered by insurance', InsuranceEnrollment.objects.filter(employee__in=emp, status='enrolled').values('employee').distinct().count(), n),
               _m('Employees with documents', EmployeeDocument.objects.filter(employee__in=emp).exclude(status__in=['cancelled', 'rejected']).values('employee').distinct().count(), n),
               _m('Shifts set up', Shift.objects.filter(org_id=o).count(), hint='HR → Shifts, holidays & leave policy')],
        'purchase': [_m('Vendors & contractors', vend.count()), _m('Approved', vend.filter(status='active').count(), vend.count()),
                     _m('With GSTIN or PAN', vend.filter(~Q(gstin='') | ~Q(pan='')).count(), vend.count()),
                     _m('With bank details', vend.exclude(bank_account_no='').count(), vend.count())],
        'stores': [_m('Units of measure', Uom.objects.filter(org_id=o, is_active=True).count()), _m('Item categories', ItemCategory.objects.filter(org_id=o).count()),
                   _m('Items', items.count()), _m('Items with HSN', items.exclude(hsn_code='').count(), items.count()),
                   _m('Stores / warehouses', Warehouse.objects.filter(org_id=o, status='active').count()),
                   _m('Opening stock entries', StockAdjustment.objects.filter(org_id=o, kind='opening').exclude(status__in=['cancelled', 'rejected']).count(),
                      hint='Store checker approves them')],
        'assets': [_m('Assets in register', Asset.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                   _m('Assets verified by finance', Asset.objects.filter(org_id=o, status__in=['approved', 'active']).count(),
                      Asset.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                   _m('Machines registered', Machine.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                   _m('Machines active', Machine.objects.filter(org_id=o, status='active').count(), Machine.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                   _m('Machines with specs', MachineSpec.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).values('machine').distinct().count(),
                      Machine.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count())],
        'accounts': [_m('Books set up (companies)', AccountGroup.objects.filter(org_id=o).values('entity').distinct().count(), ents.count(), hint='Accounts → Books overview → Set up books'),
                     _m('Ledgers approved', GlAccount.objects.filter(org_id=o, status='approved').count()),
                     _m('Companies with opening balances', Voucher.objects.filter(org_id=o, kind='opening').exclude(status__in=['cancelled', 'rejected']).values('entity').distinct().count(), ents.count())],
        'labour': [_m('Labour trades', LabourTrade.objects.filter(org_id=o).count(), hint='Labour → Labour Types'),
                   _m('Wage rates', LabourRate.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']).count()),
                   _m('Workers registered', LabourWorker.objects.filter(org_id=o).count()), _m('Workers active', LabourWorker.objects.filter(org_id=o, status='active').count())],
    }

    def score(ms):
        parts = [(m['done'] / m['total']) if m['total'] else (1.0 if m['done'] else 0.0) for m in ms if m['total'] is None or m['total'] > 0]
        return round(100 * sum(parts) / len(parts)) if parts else 0
    depts = [{**{k: d[k] for k in ('key', 'label', 'owner', 'sheets')}, 'canImport': any(sheet_ok(authz, sh) for sh in d['sheets']),
              'metrics': metrics[d['key']], 'score': score(metrics[d['key']])} for d in DEPTS]
    jobs = ImportJob.objects.filter(org_id=o, kind__in=list(KIND_OF.values())).select_related('created_by').order_by('-created_at')[:12]
    return {'score': round(sum(d['score'] for d in depts) / len(depts)), 'departments': depts,
            'recent': [{'id': str(j.pk), 'sheet': j.filename.rsplit(' · ', 1)[-1], 'status': j.status, 'created': j.created, 'errors': j.errors, 'total': j.total,
                        'at': j.committed_at or j.created_at, 'by': j.created_by.get_full_name() or j.created_by.email} for j in jobs]}


# ---- bulk documents & photos ---------------------------------------------------------------------------------------------
ATTACH_HELP = ('Name each file <code>_<what>.pdf/jpg (/ in a code becomes -, or just the last digits): 00001_photo.jpg, EMP-001_pan.pdf, EMP-001_driving_licence.pdf (employee code + document type), '
               'CR-01_photo.jpg (machine code), AST-0001_invoice.pdf (asset tag), AGR-77.pdf (agreement no.), BG-9.pdf (BG / FDR no.), '
               'or any BridgeLink document no. (LBW…, VND…, LON…).')


def _splits(name):
    """Codes may contain '_' themselves: try the whole name, then every '_' from the right (EMP_001_driving_licence)."""
    stem = re.sub(r'\.[A-Za-z0-9]{2,5}$', '', name.strip())
    stem = re.sub(r'\s*\(\d+\)$', '', stem).strip()  # "EMP-001_pan (1).pdf" from a browser download
    out = [(stem, '')]
    for i in sorted((i for i, ch in enumerate(stem) if ch == '_'), reverse=True):
        if stem[:i].strip(): out.append((stem[:i].strip(), _low(stem[i + 1:])))
    return out


def _by_code(qs, field, code):
    """Codes like EMP/APC/2026-27/00001 cannot sit in a file name: match ignoring / - _ spaces, or a unique tail (…00001)."""
    x = qs.filter(**{f'{field}__iexact': code}).first()
    if x: return x
    key = _norm(code)
    if not key: return None
    rows = list(qs.values_list('pk', field))
    hit = [pk for pk, c in rows if _norm(c) == key] or ([pk for pk, c in rows if _norm(c).endswith(key)] if len(key) >= 3 else [])
    return qs.get(pk=hit[0]) if len(hit) == 1 else None


def _target(user, code, what):
    """(owner_type, record, files doc type, label) for a file name; raises DomainError when nothing matches."""
    from hr.models import DOC_TYPES, Employee, EmployeeDocument
    from plant.models import Machine
    from assets.models import Asset
    from projects.models import ClientAgreement, ContractSecurity
    from projects.tenders import normal
    o = user.org_id
    kind = 'photo' if what in ('photo', 'pic', 'image', 'selfie') else 'other'
    e = _by_code(Employee.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']), 'code', code)
    if e:
        if what in DOC_TYPES:
            d = EmployeeDocument.objects.filter(employee=e, doc_type=what, status__in=['draft', 'returned']).order_by('-created_at').first()
            if not d:
                from hr import services as hs
                d = hs.document_create(user, Authz(user), e, {'doc_type': what, 'title': DOC_TYPES[what][0]})
            return 'hr.employeedocument', d, 'other', f'{e.code} · {DOC_TYPES[what][0]} ({d.document_no})'
        return 'hr.employee', e, kind, f'{e.code} · {"photo" if kind == "photo" else what or "document"}'
    m = _by_code(Machine.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']), 'code', code)
    if m: return 'plant.machine', m, kind, f'Machine {m.code}'
    a = _by_code(Asset.objects.filter(org_id=o).exclude(status__in=['cancelled', 'rejected']), 'tag', code)
    if a: return 'assets.asset', a, 'invoice' if what == 'invoice' else kind, f'Asset {a.tag}'
    key = normal(code)
    ag = ClientAgreement.objects.filter(org_id=o, agreement_key=key).first()
    if ag: return 'projects.clientagreement', ag, 'contract', f'Agreement {ag.agreement_no}'
    s = ContractSecurity.objects.filter(org_id=o, instrument_key=key).first()
    if s: return 'projects.contractsecurity', s, 'signed_copy', f'{s.get_kind_display() if hasattr(s, "get_kind_display") else s.kind} {s.instrument_no}'
    from files.api import _owner_models
    for ot, (model, _) in _owner_models().items():
        if any(f.name == 'document_no' for f in model._meta.fields):
            x = model.objects.filter(org_id=o, document_no__iexact=code).first() or model.objects.filter(org_id=o, document_no__iexact=code.replace('-', '/')).first()
            if x: return ot, x, kind, f'{x.document_no}'
    raise DomainError(f'No employee, machine, asset, agreement, BG or document numbered "{code}"', code='NO_MATCH', status=404)


@transaction.atomic
def attach(user, up):
    """Attach one scanned document / photo to the record its file name points at (same checks as a normal attachment)."""
    import uuid
    from pathlib import Path
    from django.core.files.storage import default_storage
    from files.api import owner, owner_revision, scan, validate_file, event
    from files.models import FileObject
    mime, ext = validate_file(up)
    engine = scan(up)
    found, tries = None, _splits(up.name)
    for code, what in tries:
        try: found = _target(user, code, what); break
        except DomainError as x:
            if x.code != 'NO_MATCH': raise
    if not found: raise DomainError(f'No employee, machine, asset, agreement, BG or document numbered "{tries[-1][0]}"', code='NO_MATCH', status=404)
    ot, rec, doc_type, label = found
    try: doc = owner(user, ot, rec.pk, True)
    except Exception: raise DomainError(f'{label}: you cannot add files to this record now (closed or not permitted)', code='FORBIDDEN', status=403)
    digest = hashlib.sha256()
    for ch in up.chunks(): digest.update(ch)
    up.seek(0)
    if FileObject.objects.filter(owner_type=ot, owner_id=doc.pk, checksum_sha256=digest.hexdigest(), is_removed=False).exists():
        return {'file': up.name, 'status': 'skipped', 'record': label, 'message': 'Already attached'}
    stored = default_storage.save(f'evidence/{user.org_id}/{uuid.uuid4()}{ext}', up)
    try:
        f = FileObject.objects.create(org_id=user.org_id, entity_id=doc.entity_id, filename=Path(up.name).name[:255], content_type=mime, size=up.size,
                                      checksum_sha256=digest.hexdigest(), storage_key=stored, uploaded_by=user, operation_id=uuid.uuid4(), owner_type=ot,
                                      owner_id=doc.pk, doc_type=doc_type, owner_revision=owner_revision(doc), scan_status='clean', scan_engine=engine,
                                      status='complete')
    except Exception:
        default_storage.delete(stored)
        raise
    event(f, user, 'upload')
    return {'file': up.name, 'status': 'attached', 'record': label, 'fileId': str(f.pk)}
