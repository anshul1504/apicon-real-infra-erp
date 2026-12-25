"""AUTO-06 go-live workbook: download per-department sheets, check everything in one rolled-back pass, import, re-run skips."""
import io
from datetime import timedelta

import openpyxl
import pytest
from django.utils import timezone

from core.models import LegalEntity, Project, Site
from hr.models import Employee
from hr.time_models import LeaveLedger
from masters.models import Item
from vendors.models import Vendor

pytestmark = pytest.mark.django_db


def _up(c, url, wb_bytes, **data):
    f = io.BytesIO(wb_bytes); f.name = 'go-live.xlsx'
    return c.post(url, {'file': f, **data}, format='multipart')


def _put(ws, row):
    heads = [str(c.value or '').rstrip(' *') for c in ws[1]]
    r = ws.max_row + 1
    for k, v in row.items(): ws.cell(row=r, column=heads.index(k) + 1, value=v)


def test_go_live_workbook_check_then_import_fills_gaps_and_rerun_skips(client_for):
    from hr.tests.test_hr import employee
    old = employee(client_for, first='Mohan', uan='', bankAccount='', ifsc='', bankName='', mobile='', pfApplicable=False)
    sa = client_for('superadmin')
    assert client_for('eng.sky').get('/api/v1/go-live-data?dept=hr').status_code == 403  # site engineer: only the labour sheet
    r = sa.get('/api/v1/go-live-data')
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames[:2] == ['Read me', 'Company'] and {'Employees', 'Leave opening', 'Vendors', 'Items', 'Labour workers', 'Lists'} <= set(wb.sheetnames)
    sky = Project.objects.get(code='SKY')
    ent = sky.entity.code
    emp_rows = {ws_row[0].value: ws_row for ws_row in wb['Employees'].iter_rows(min_row=2)}
    assert old['code'] in emp_rows and 'bank' in emp_rows[old['code']][-1].value  # prefilled with "still missing"
    # fill gaps of the existing employee: bank + UAN; a blank cell keeps the old value
    heads = [str(c.value or '').rstrip(' *') for c in wb['Employees'][1]]
    row = emp_rows[old['code']]
    row[heads.index('Bank account no.')].value = '123456789012'
    row[heads.index('IFSC')].value = 'HDFC0001234'
    row[heads.index('UAN')].value = '100200300999'
    _put(wb['Company'], {'Company code': ent, 'City': 'Indore'})
    _put(wb['Projects'], {'Company': ent, 'Project code': 'OMK2', 'Project name': 'Omkareshwar approach', 'Client authority': 'STATE_PWD',
                          'Work type': 'FOB', 'Contract mode': 'ITEM_RATE', 'Contract value (₹)': '12,50,000'})
    _put(wb['Sites'], {'Project code': 'OMK2', 'Site code': 'S1', 'Site name': 'Ghat side', 'Latitude': '22.24', 'Longitude': '76.15'})  # project from 2 sheets up
    _put(wb['Employees'], {'Employee code': 'NEW-001', 'Company': ent, 'First name': 'Kavita', 'Designation': 'Store keeper', 'Department': 'Stores',
                           'Date of joining': (timezone.localdate() - timedelta(days=10)).strftime('%d-%m-%Y'), 'Basic per month (₹)': '18000'})
    from hr.tests.test_hr import aadhaar
    unplaced = employee(client_for, first='Suresh', aadhaar=aadhaar('34567890123'), pan='ABCPS1234F', pfApplicable=False)
    Employee.objects.filter(pk=unplaced['id']).update(project=None, site=None)
    Employee.objects.get(pk=unplaced['id']).assignments.all().delete()
    _put(wb['Employees'], {'Employee code': unplaced['code'], 'Company': ent, 'First name': 'Suresh', 'Designation': 'Site Engineer (Structures)',
                           'Department': 'execution', 'Project code': 'OMK2', 'Site code': 'S1'})  # first placement on a project added in this file
    _put(wb['Employees'], {'Employee code': 'NEW-002', 'Company': ent, 'First name': 'Bad', 'Designation': 'X', 'Department': 'canteen', 'Date of joining': '31-02-2026'})
    lv = wb['Leave opening']
    lh = [str(c.value or '').rstrip(' *') for c in lv[1]]
    for lr in lv.iter_rows(min_row=2):
        if lr[0].value == old['code']: lr[lh.index('CL')].value, lr[lh.index('EL')].value = 3, 12.5
    _put(wb['Vendors'], {'Company': ent, 'Legal name': 'Narmada Cement Traders', 'Vendor type': 'supplier', 'GSTIN': '23ABCDE1234F1Z5', 'PAN': 'ABCDE1234F',
                         'Contact person': 'Ramesh', 'Contact mobile': '9876500000'})
    _put(wb['Items'], {'Item code': 'TMT-12', 'Item name': 'TMT bar 12mm', 'Unit': 'MT', 'HSN': '7214'})
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()

    c = _up(sa, '/api/v1/go-live-data/check', data)
    assert c.status_code == 201, c.data
    jobs = {j['kind']: j for j in c.data['jobs']}
    assert jobs['sites']['valid'] == 1 and jobs['projects']['valid'] == 1, jobs['sites']['rows']
    emp_st = {x['data'].get('employeecode'): x for x in jobs['employees']['rows']}
    assert emp_st[old['code']]['status'] == 'valid' and emp_st['NEW-001']['status'] == 'valid'
    assert {e['field'] for e in emp_st['NEW-002']['errors']} >= {'department'}
    assert emp_st[old['code']]['data']['bankaccount'] == 'XXXX9012'
    assert jobs['company']['valid'] == 1 and jobs['leave_opening']['valid'] == 1 and jobs['vendors']['valid'] == 1 and jobs['items']['valid'] == 1
    # check wrote nothing
    assert not Project.objects.filter(code='OMK2').exists() and not Employee.objects.filter(code='NEW-001').exists() and not Vendor.objects.filter(legal_name='Narmada Cement Traders').exists()
    assert Employee.objects.get(pk=old['id']).bank_account == ''

    ids = ','.join(j['id'] for j in c.data['jobs'])
    m = _up(sa, '/api/v1/go-live-data/commit', data, jobIds=ids)
    assert m.status_code == 200, m.data
    e = Employee.objects.get(pk=old['id'])
    assert (e.bank_account, e.ifsc, e.uan, e.first_name) == ('123456789012', 'HDFC0001234', '100200300999', 'Mohan')
    assert Employee.objects.get(code='NEW-001').status == 'draft'
    sp = Employee.objects.get(pk=unplaced['id'])
    assert (sp.project.code, sp.site.code) == ('OMK2', 'S1') and sp.assignments.get(valid_to=None).site_id == sp.site_id
    assert Site.objects.filter(project__code='OMK2', code='S1').exists() and LegalEntity.objects.get(code=ent).city == 'Indore'
    assert sorted(LeaveLedger.objects.filter(employee=e, kind='opening').values_list('leave_type__code', 'units')) == [('CL', 3), ('EL', 12.5)]
    assert Item.objects.filter(code='TMT-12').exists() and Vendor.objects.get(legal_name='Narmada Cement Traders').contacts.count() == 1
    assert _up(sa, '/api/v1/go-live-data/commit', data, jobIds=ids).data['code'] == 'ALREADY_COMMITTED'
    # same file again: everything already there is skipped, nothing is created twice
    again = {j['kind']: j for j in _up(sa, '/api/v1/go-live-data/check', data).data['jobs']}
    assert again['projects']['valid'] == 0 and again['projects']['duplicates'] == 1 and again['leave_opening']['valid'] == 0
    assert again['employees']['valid'] == 0 and again['employees']['errors'] == 1, [(x['data'].get('employeecode'), x['errors']) for x in again['employees']['rows'] if x['errors']]  # only the bad row remains


def test_department_sheets_overview_and_new_masters(client_for):
    sa, hr = client_for('superadmin'), client_for('hr.admin')
    wb = openpyxl.load_workbook(io.BytesIO(hr.get('/api/v1/go-live-data?dept=hr').content))
    assert wb.sheetnames == ['Read me', 'Employees', 'Leave opening', 'Holidays', 'Insurance policies', 'Insurance members', 'Employee documents', 'Loans & advances', 'Lists']
    assert hr.get('/api/v1/go-live-data?dept=stores').status_code == 403  # HR cannot take the stores sheets
    assert client_for('eng.sky').get('/api/v1/go-live-data/status').data['departments'][0]['canImport'] is False
    st = sa.get('/api/v1/go-live-data/status').data
    assert [d['key'] for d in st['departments']] == ['management', 'hr', 'purchase', 'stores', 'assets', 'accounts', 'labour'] and 0 <= st['score'] <= 100
    wb = openpyxl.load_workbook(io.BytesIO(sa.get('/api/v1/go-live-data?dept=stores').content))
    assert wb.sheetnames == ['Read me', 'Units', 'Item categories', 'Items', 'Stores', 'Opening stock', 'Lists']
    _put(wb['Units'], {'Unit code': 'KIT', 'Unit name': 'Kit', 'Decimals': '2'})
    _put(wb['Item categories'], {'Category code': 'POTB', 'Category name': 'POT-PTFE bearings'})
    _put(wb['Items'], {'Item code': 'POT-BRG-500', 'Item name': 'POT-PTFE bearing 500T', 'Unit': 'KIT', 'Category': 'POT-PTFE bearings'})  # unit + category from sheets above
    sky = Project.objects.get(code='SKY')
    _put(wb['Stores'], {'Company': sky.entity.code, 'Store code': 'SKY-YARD', 'Store name': 'Casting yard store', 'Project code': 'SKY'})
    _put(wb['Opening stock'], {'Company': sky.entity.code, 'Store code': 'SKY-YARD', 'Item code': 'POT-BRG-500', 'Quantity (base unit)': '4', 'Rate per unit (₹)': '185000'})
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()
    c = _up(sa, '/api/v1/go-live-data/check', data).data
    assert all(j['errors'] == 0 and j['valid'] == 1 for j in c['jobs']), [(j['kind'], j['valid'], j['duplicates'], [x['errors'] for x in j['rows']]) for j in c['jobs']]
    assert _up(hr, '/api/v1/go-live-data/check', data).data['jobs'][0]['errors'] == 1  # wrong department: every row refused
    _up(sa, '/api/v1/go-live-data/commit', data, jobIds=','.join(j['id'] for j in c['jobs']))
    assert Item.objects.get(code='POT-BRG-500').base_uom.code == 'KIT'
    from procurement.models import StockAdjustment
    adj = StockAdjustment.objects.get(item__code='POT-BRG-500', kind='opening')
    assert (adj.status, adj.counted_qty, adj.bin.code, adj.batch) == ('draft', 4, 'MAIN', 'OPENING')  # store checker approves it as usual
    # assets & machinery sheets
    from assets.models import Asset
    from plant.models import Machine
    wb = openpyxl.load_workbook(io.BytesIO(sa.get('/api/v1/go-live-data?dept=assets').content))
    assert wb.sheetnames == ['Read me', 'Assets', 'Plant & machinery', 'Machine specs', 'Lists']
    ent = sky.entity.code
    _put(wb['Assets'], {'Company': ent, 'Asset tag': 'TS-77', 'Asset name': 'Total station', 'Category': 'survey_instrument', 'Purchase date': '15-04-2024',
                        'Cost (₹)': '450000', 'Project code': 'SKY'})
    konkan = Vendor.objects.get(legal_name='Konkan Piling Works Pvt Ltd')
    _put(wb['Plant & machinery'], {'Company': ent, 'Home project': 'SKY', 'Machine code': 'HYD-09', 'Machine name': 'Hydra 14T', 'Category': 'hydra',
                                   'Owned / rented': 'rented', 'Hire vendor (rented)': konkan.legal_name, 'Hire agreement / WO ref.': 'WO-77',
                                   'Hire from': '01-12-2026', 'Hire to': '31-03-2027', 'Hire rate (₹)': '1800', 'Rate per': 'day'})
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()
    c = _up(sa, '/api/v1/go-live-data/check', data).data
    assert all(j['errors'] == 0 and j['valid'] == 1 for j in c['jobs']), [(j['kind'], [x['errors'] for x in j['rows']]) for j in c['jobs']]
    _up(sa, '/api/v1/go-live-data/commit', data, jobIds=','.join(j['id'] for j in c['jobs']))
    assert Asset.objects.get(tag='TS-77').status == 'draft' and Machine.objects.get(code='HYD-09').ownership == 'rented'
    st2 = sa.get('/api/v1/go-live-data/status').data
    assert st2['recent'] and next(d for d in st2['departments'] if d['key'] == 'stores')['score'] >= 0


def test_ledger_opening_and_boq_sheets(client_for):
    from accounting.models import AccountGroup, GlAccount, Voucher
    from accounting.services import install_chart, books_ready
    from iam.authz import Authz
    from iam.models import User
    from projects.models import BillOfQuantities
    sa = client_for('superadmin'); u = User.objects.get(username='superadmin')
    sky = Project.objects.get(code='SKY'); e = sky.entity
    if not books_ready(e): install_chart(u, Authz(u), e)
    wb = openpyxl.load_workbook(io.BytesIO(sa.get('/api/v1/go-live-data?dept=accounts').content))
    assert wb.sheetnames == ['Read me', 'Ledgers', 'Ledger opening', 'Lists']
    bs = GlAccount.objects.filter(entity=e, status='approved', posting_allowed=True, requires_project=False, group__nature__in=['asset', 'liability', 'equity']).select_related('group')
    asset = bs.filter(group__nature='asset').first(); liab = bs.exclude(group__nature='asset').first()
    leaf = AccountGroup.objects.filter(entity=e, children__isnull=True, nature='asset').first()
    _put(wb['Ledgers'], {'Company': e.code, 'Ledger code': 'HDFC-OMK', 'Ledger name': 'HDFC current a/c Omkareshwar', 'Group code': leaf.code, 'Type': 'ledger'})
    for led, dr, cr in ((asset.code, '250000', ''), (liab.code, '', '250000')):
        _put(wb['Ledger opening'], {'Company': e.code, 'Opening date': '01-04-2026', 'Ledger code': led, 'Debit (₹)': dr, 'Credit (₹)': cr})
    _put(wb['Ledger opening'], {'Company': e.code, 'Opening date': '01-04-2026', 'Ledger code': 'HDFC-OMK', 'Debit (₹)': '5'})  # new ledger is still draft
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()
    c = {j['kind']: j for j in _up(sa, '/api/v1/go-live-data/check', data).data['jobs']}
    assert c['ledgers']['valid'] == 1 and c['ledger_opening']['valid'] == 2 and c['ledger_opening']['errors'] == 1
    assert 'not approved' in c['ledger_opening']['rows'][2]['errors'][0]['message']
    _up(sa, '/api/v1/go-live-data/commit', data, jobIds=','.join(j['id'] for j in c.values()))
    v = Voucher.objects.get(entity=e, kind='opening', status='draft')
    assert (v.debit_total, v.credit_total, v.lines.count()) == (250000, 250000, 2)  # finance submits → checker posts as usual
    # BOQ: needs an approved agreement and approved work items
    wb = openpyxl.load_workbook(io.BytesIO(sa.get('/api/v1/go-live-data?dept=management').content))
    assert {'Work items', 'Client BOQ'} <= set(wb.sheetnames)
    _put(wb['Work items'], {'Company': e.code, 'Work code': 'EW-99', 'Description': 'Excavation in hard rock', 'Unit': 'CUM', 'Work category': 'EARTH99'})
    _put(wb['Client BOQ'], {'Project code': 'SKY', 'BOQ item no.': '2.01', 'Description': 'Excavation', 'Work code': 'EW-99', 'Quantity': '120', 'Agreed rate (₹)': '450'})
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()
    c = {j['kind']: j for j in _up(sa, '/api/v1/go-live-data/check', data).data['jobs']}
    assert c['work_items']['valid'] == 1 and c['client_boq']['errors'] == 1  # work item is a draft until published
    assert not BillOfQuantities.objects.filter(lines__code='2.01').exists()
    st = sa.get('/api/v1/go-live-data/status').data
    assert 'accounts' in [d['key'] for d in st['departments']]


def test_contracts_insurance_documents_loans_labour_rates_sheets(client_for):
    from hr.benefits_models import InsuranceEnrollment, InsurancePolicy
    from hr.models import EmployeeDocument
    from hr.payroll_models import EmployeeLoan
    from hr.payroll_services import outstanding
    from hr.tests.test_hr import employee
    from labour.models import LabourRate, LabourTrade
    from projects.models import ClientAgreement, ContractSecurity, Tender
    emp = employee(client_for, first='Ramesh', pfApplicable=False)
    sa = client_for('superadmin')
    sky = Project.objects.get(code='SKY'); ent = sky.entity.code
    today = timezone.localdate(); d = lambda n: (today + timedelta(days=n)).strftime('%d-%m-%Y')
    wb = openpyxl.load_workbook(io.BytesIO(sa.get('/api/v1/go-live-data').content))
    assert {'Contracts', 'EMD & BG', 'Insurance policies', 'Insurance members', 'Employee documents', 'Loans & advances', 'Machine specs',
            'Labour trades', 'Labour wage rates'} <= set(wb.sheetnames)
    assert 'Emergency contact mobile' in [str(c.value or '').rstrip(' *') for c in wb['Employees'][1]]
    _put(wb['Contracts'], {'Project code': 'SKY', 'Client authority': 'NHAI PIU Indore', 'NIT / tender no.': 'NHAI/IDR/2025/77', 'Work name': 'Major bridge km 42',
                           'LOA no.': 'LOA-77', 'LOA date': d(-200), 'Agreement no.': 'AGR-77', 'Agreement date': d(-180), 'Contract value (₹)': '48,00,00,000',
                           'Appointed / start date': d(-170), 'Scheduled completion': d(500)})
    _put(wb['EMD & BG'], {'Agreement no.': 'AGR-77', 'Type': 'emd', 'Form': 'fdr', 'BG / FDR / UTR no.': 'FDR-1', 'Bank': 'SBI', 'Issue date': d(-220),
                          'Amount (₹)': '4800000', 'Expected return': d(30), 'Held by': 'Client'})
    _put(wb['EMD & BG'], {'Agreement no.': 'AGR-77', 'Type': 'performance_bg', 'Form': 'bank_guarantee', 'BG / FDR / UTR no.': 'BG-9', 'Bank': 'HDFC',
                          'Issue date': d(-175), 'Amount (₹)': '24000000', 'Valid to': d(600), 'Claim period ends': d(700), 'Held by': 'Client'})  # agreement still draft
    _put(wb['Insurance policies'], {'Company': ent, 'Policy type': 'group_health', 'Insurer': 'New India Assurance', 'Policy no.': 'GMC-2026-1',
                                    'Cover from': d(-30), 'Cover to': d(300), 'Sum insured (₹)': '300000', 'Covers family': 'yes'})
    _put(wb['Insurance members'], {'Policy no.': 'GMC-2026-1', 'Employee code': emp['code'], 'Spouse name': 'Sunita', 'Child 1 name': 'Aarav', 'Child 1 date of birth': '05-06-2018'})
    _put(wb['Employee documents'], {'Employee code': emp['code'], 'Document type': 'driving_licence', 'Document no.': 'MP09 2015 0012345', 'Valid to': d(900)})
    _put(wb['Employee documents'], {'Employee code': emp['code'], 'Document type': 'crane_operator'})  # licence without validity
    _put(wb['Loans & advances'], {'Employee code': emp['code'], 'Type': 'loan', 'Outstanding today (₹)': '20000', 'Instalments left': '10', 'Purpose': 'Medical'})
    _put(wb['Labour trades'], {'Company': ent, 'Trade code': 'BARBENDER2', 'Trade name': 'Bar bender', 'Skill category': 'skilled'})
    _put(wb['Labour wage rates'], {'Company': ent, 'Trade code': 'BARBENDER2', 'Wage rate (₹)': '780', 'Valid from': d(0), 'Project code': 'SKY'})
    _put(wb['Machine specs'], {'Company': ent, 'Machine code': 'NOPE-1', 'Fuel': 'diesel', 'Fuel norm (L per hour / km)': '12'})
    buf = io.BytesIO(); wb.save(buf); data = buf.getvalue()
    c = {j['kind']: j for j in _up(sa, '/api/v1/go-live-data/check', data).data['jobs']}
    assert c['contracts']['valid'] == 1 and c['securities']['valid'] == 1 and c['securities']['errors'] == 1
    assert c['insurance_policies']['valid'] == 1 and c['insurance_members']['valid'] == 1
    assert c['employee_documents']['valid'] == 1 and c['employee_documents']['errors'] == 1
    assert c['loan_openings']['valid'] == 1 and c['labour_trades']['valid'] == 1 and c['labour_rates']['errors'] == 1 and c['machine_specs']['errors'] == 1
    assert not ClientAgreement.objects.filter(agreement_no='AGR-77').exists()  # check never saves
    _up(sa, '/api/v1/go-live-data/commit', data, jobIds=','.join(j['id'] for j in c.values()))
    a = ClientAgreement.objects.get(agreement_no='AGR-77')
    assert a.status == 'draft' and a.tender.status == 'won' and Tender.objects.filter(nit_no='NHAI/IDR/2025/77').count() == 1
    assert ContractSecurity.objects.get(instrument_no='FDR-1').kind == 'emd'
    en = InsuranceEnrollment.objects.get(policy__policy_no='GMC-2026-1', employee_id=emp['id'])
    assert [x['relation'] for x in en.dependants] == ['spouse', 'child'] and InsurancePolicy.objects.get(policy_no='GMC-2026-1').status == 'draft'
    assert EmployeeDocument.objects.get(employee_id=emp['id'], doc_type='driving_licence').status == 'draft'
    l = EmployeeLoan.objects.get(employee_id=emp['id'])
    assert l.status == 'active' and outstanding(l) == 20000 and l.emi == 2000
    assert 'not approved' in c['labour_rates']['rows'][0]['errors'][0]['message']
    LabourTrade.objects.filter(code='BARBENDER2').update(status='approved')  # labour head approves the trade
    c2 = {j['kind']: j for j in _up(sa, '/api/v1/go-live-data/check', data).data['jobs']}  # re-run: nothing new
    assert all(c2[k]['valid'] == 0 for k in ('contracts', 'insurance_policies', 'insurance_members', 'loan_openings', 'labour_trades'))
    assert c2['labour_rates']['valid'] == 1
    _up(sa, '/api/v1/go-live-data/commit', data, jobIds=','.join(j['id'] for j in c2.values()))
    assert LabourRate.objects.get(trade__code='BARBENDER2').project_id == sky.pk
    st = sa.get('/api/v1/go-live-data/status').data
    hr = next(x for x in st['departments'] if x['key'] == 'hr')
    assert any(m['label'] == 'Covered by insurance' and m['done'] == 1 for m in hr['metrics'])


def test_bulk_documents_and_photos_attach_by_file_name(client_for):
    from files.models import FileObject
    from hr.models import EmployeeDocument
    from hr.tests.test_hr import employee
    from PIL import Image
    emp = employee(client_for, first='Gopal', pfApplicable=False)
    sa = client_for('superadmin')
    img = io.BytesIO(); Image.new('RGB', (8, 8), 'blue').save(img, 'JPEG')

    def send(name, data):
        f = io.BytesIO(data); f.name = name
        return sa.post('/api/v1/go-live-data/attach', {'file': f}, format='multipart')
    r = send(f'{emp["code"].replace("/", "-")}_photo.jpg', img.getvalue())
    assert r.status_code == 201 and r.data["status"] == "attached", r.data
    ph = EmployeeDocument.objects.get(employee_id=emp['id'], doc_type='photo')  # photo is a joining-checklist document (HR-07b)
    assert FileObject.objects.filter(owner_type='hr.employeedocument', owner_id=ph.pk).exists()
    pdf = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF'
    tail = emp['code'].rsplit('/', 1)[-1]
    r = send(f'{tail}_pan.pdf', pdf)  # just the last digits
    assert r.status_code == 201, r.data
    d = EmployeeDocument.objects.get(employee_id=emp['id'], doc_type='pan')
    assert FileObject.objects.filter(owner_type='hr.employeedocument', owner_id=d.pk).exists()
    assert send(f'{tail}_pan.pdf', pdf).data['status'] == 'skipped'  # same file again
    r = send('NOPE-9_photo.jpg', img.getvalue())
    assert r.status_code == 404 and 'NOPE-9' in str(r.data)
