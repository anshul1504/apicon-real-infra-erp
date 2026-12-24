"""⭐ GST e-invoice for client RA bills (B2G / B2B): NIC IRP schema v1.1 JSON for upload (IRP portal / bulk tool / GSP), and the IRN,
acknowledgement and signed QR recorded back on the bill. Works contract service, SAC 9954."""
import re
from decimal import Decimal

from core.services import DomainError

STATE_CODES = {'jammu and kashmir': '01', 'himachal pradesh': '02', 'punjab': '03', 'chandigarh': '04', 'uttarakhand': '05', 'haryana': '06', 'delhi': '07',
               'rajasthan': '08', 'uttar pradesh': '09', 'bihar': '10', 'sikkim': '11', 'arunachal pradesh': '12', 'nagaland': '13', 'manipur': '14',
               'mizoram': '15', 'tripura': '16', 'meghalaya': '17', 'assam': '18', 'west bengal': '19', 'jharkhand': '20', 'odisha': '21',
               'chhattisgarh': '22', 'madhya pradesh': '23', 'gujarat': '24', 'dadra and nagar haveli and daman and diu': '26', 'maharashtra': '27',
               'karnataka': '29', 'goa': '30', 'lakshadweep': '31', 'kerala': '32', 'tamil nadu': '33', 'puducherry': '34',
               'andaman and nicobar islands': '35', 'telangana': '36', 'andhra pradesh': '37', 'ladakh': '38'}
GSTIN = re.compile(r'^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')
f2 = lambda v: float(Decimal(v or 0).quantize(Decimal('0.01')))


def payload(bill):
    e, o = bill.entity, bill.order
    seller, buyer = (e.gstin or '').upper(), (o.client_gstin or '').upper()
    problems = [m for ok, m in [(GSTIN.match(seller), 'Company GSTIN missing / invalid (Settings → Company)'),
                                (GSTIN.match(buyer), 'Client GSTIN missing / invalid on the sales order'),
                                (e.pincode and len(e.pincode) == 6, 'Company PIN code missing (Settings → Company)'),
                                (bill.status == 'approved', 'Approve the bill before generating the e-invoice')] if not ok]
    if problems: raise DomainError('; '.join(problems), code='EINVOICE_NOT_READY', status=409)
    inter = seller[:2] != buyer[:2]
    tax = Decimal(bill.gst_amount)
    igst = tax if inter else Decimal('0')
    cgst = Decimal('0') if inter else (tax / 2).quantize(Decimal('0.01'))
    sgst = Decimal('0') if inter else tax - cgst
    return {'Version': '1.1',
            'TranDtls': {'TaxSch': 'GST', 'SupTyp': 'B2B', 'RegRev': 'N', 'IgstOnIntra': 'N'},
            'DocDtls': {'Typ': 'INV', 'No': bill.document_no[-16:], 'Dt': bill.bill_date.strftime('%d/%m/%Y')},
            'SellerDtls': {'Gstin': seller, 'LglNm': e.name[:100], 'Addr1': (e.address or e.city or e.name)[:100], 'Loc': (e.city or 'NA')[:50],
                           'Pin': int(e.pincode), 'Stcd': seller[:2], **({'Em': e.email} if e.email else {}), **({'Ph': re.sub(r'\D', '', e.phone)[:12]} if e.phone else {})},
            'BuyerDtls': {'Gstin': buyer, 'LglNm': o.client_name[:100], 'Pos': buyer[:2], 'Addr1': (o.client_division or o.client_name)[:100], 'Loc': 'NA',
                          'Pin': 999999, 'Stcd': buyer[:2]},
            'ItemList': [{'SlNo': '1', 'PrdDesc': f'Works contract — {o.contract_ref} RA {bill.ra_no}'[:300], 'IsServc': 'Y', 'HsnCd': '9954',
                          'Qty': 1, 'Unit': 'OTH', 'UnitPrice': f2(bill.taxable), 'TotAmt': f2(bill.taxable), 'AssAmt': f2(bill.taxable),
                          'GstRt': float(bill.gst_pct), 'IgstAmt': f2(igst), 'CgstAmt': f2(cgst), 'SgstAmt': f2(sgst), 'TotItemVal': f2(Decimal(bill.taxable) + tax)}],
            'ValDtls': {'AssVal': f2(bill.taxable), 'IgstVal': f2(igst), 'CgstVal': f2(cgst), 'SgstVal': f2(sgst), 'TotInvVal': f2(bill.invoice_total)}}


def record(bill, d):
    from datetime import datetime
    irn = str(d.get('irn') or '').strip().lower()
    if not re.fullmatch(r'[0-9a-f]{64}', irn): raise DomainError('IRN is the 64-character code from the IRP', field_errors={'irn': ['Invalid IRN']})
    ack = str(d.get('ackNo') or '').strip()
    if not re.fullmatch(r'\d{10,20}', ack): raise DomainError('Acknowledgement no. is 10–20 digits', field_errors={'ackNo': ['Invalid']})
    try: at = datetime.fromisoformat(str(d.get('ackDate')).replace(' ', 'T')[:19])
    except ValueError: raise DomainError('Enter the acknowledgement date', field_errors={'ackDate': ['Invalid']})
    if bill.irn and bill.irn != irn: raise DomainError('An IRN is already recorded on this bill', code='IRN_EXISTS', status=409)
    bill.irn, bill.irn_ack_no, bill.irn_ack_date, bill.irn_signed_qr = irn, ack, at, str(d.get('signedQr') or '')[:4000]
    bill.save(update_fields=['irn', 'irn_ack_no', 'irn_ack_date', 'irn_signed_qr'])
    return bill
