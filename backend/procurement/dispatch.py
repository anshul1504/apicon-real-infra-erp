"""Vendor dispatch intimation from the public PO link (client 2026-12-29)."""
import hashlib, json, re, uuid
from datetime import date
from pathlib import Path
from django.core.files.storage import default_storage
from django.db import transaction
from core.services import DomainError, audit
from .models import VendorDispatch

PHONE = re.compile(r'^[6-9]\d{9}$')
DOCS = {'challan': 'challan', 'invoice': 'invoice', 'materialPhoto': 'material_photo', 'vehiclePhoto': 'vehicle_photo',
        'testCertificate': 'test_certificate', 'weightSlip': 'weight_slip', 'lr': 'other'}
MAX_FILES = 12


def _vehicle(v):
    v = re.sub(r'[^A-Z0-9]', '', (v or '').upper())
    m = re.match(r'^([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{1,4})$', v)
    return f'{m[1]} {m[2].zfill(2)} {m[3]} {m[4].zfill(4)}'.replace('  ', ' ') if m else v[:20]


def _phone(v, field):
    v = re.sub(r'\D', '', v or '')[-10:]
    if v and not PHONE.match(v):
        raise DomainError('Enter a 10-digit mobile number', field_errors={field: ['invalid']})
    return v


def _date(v, field):
    if not v: return None
    try: return date.fromisoformat(str(v)[:10])
    except ValueError: raise DomainError('Invalid date', field_errors={field: ['invalid']})


def row(d, files=None):
    from files.models import FileObject
    fs = FileObject.objects.filter(pk__in=d.file_ids, status='complete', is_removed=False) if files is None else files
    return {'id': str(d.pk), 'createdAt': d.created_at.isoformat(), 'senderName': d.sender_name, 'senderPhone': d.sender_phone,
            'vehicleNo': d.vehicle_no, 'driverName': d.driver_name, 'driverPhone': d.driver_phone, 'transporter': d.transporter,
            'lrNo': d.lr_no, 'challanNo': d.challan_no, 'challanDate': d.challan_date.isoformat() if d.challan_date else None,
            'invoiceNo': d.invoice_no, 'ewayBill': d.eway_bill, 'dispatchDate': d.dispatch_date.isoformat() if d.dispatch_date else None,
            'eta': d.eta.isoformat() if d.eta else None, 'lines': d.lines, 'remarks': d.remarks,
            'files': [{'id': str(f.pk), 'filename': f.filename, 'docType': f.doc_type, 'contentType': f.content_type} for f in fs]}


def create(po, data, files):
    from files.api import validate_file, scan
    from files.models import FileObject
    from .po_links import accept
    if po.status not in ('released', 'amending', 'partially_received'):
        raise DomainError('This PO is not open for dispatch', status=409)
    name = ' '.join(str(data.get('senderName', '')).split())[:120]
    if not name: raise DomainError('Enter your name', field_errors={'senderName': ['required']})
    vehicle = _vehicle(data.get('vehicleNo'))
    if not vehicle: raise DomainError('Enter the vehicle number', field_errors={'vehicleNo': ['required']})
    try: raw_lines = json.loads(data.get('lines') or '[]') if isinstance(data.get('lines'), str) else (data.get('lines') or [])
    except ValueError: raw_lines = []
    po_lines = {l.line_no: l for l in po.lines.select_related('item', 'uom')}
    lines = []
    for x in raw_lines:
        try: n, qty = int(x.get('lineNo')), float(x.get('qty') or 0)
        except (TypeError, ValueError, AttributeError): continue
        if n in po_lines and qty > 0:
            l = po_lines[n]; lines.append({'lineNo': n, 'item': l.item.name, 'qty': round(qty, 3), 'uom': l.uom.code})
    if not lines: raise DomainError('Enter the quantity dispatched for at least one item', field_errors={'lines': ['required']})
    ups = [(k, f) for k in DOCS for f in files.getlist(k)][:MAX_FILES]
    stored = []
    try:
        with transaction.atomic():
            if not po.acknowledged_at: accept(po, name, '')  # dispatching means the vendor accepts the PO
            d = VendorDispatch.objects.create(
                po=po, sender_name=name, sender_phone=_phone(data.get('senderPhone'), 'senderPhone'), vehicle_no=vehicle,
                driver_name=' '.join(str(data.get('driverName', '')).split())[:120], driver_phone=_phone(data.get('driverPhone'), 'driverPhone'),
                transporter=str(data.get('transporter', ''))[:160].strip(), lr_no=str(data.get('lrNo', ''))[:60].strip(),
                challan_no=str(data.get('challanNo', ''))[:60].strip(), challan_date=_date(data.get('challanDate'), 'challanDate'),
                invoice_no=str(data.get('invoiceNo', ''))[:60].strip(), eway_bill=re.sub(r'\D', '', str(data.get('ewayBill', '')))[:30],
                dispatch_date=_date(data.get('dispatchDate'), 'dispatchDate') or date.today(), eta=_date(data.get('eta'), 'eta'),
                lines=lines, remarks=str(data.get('remarks', ''))[:2000].strip())
            ids = []
            for key, up in ups:
                mime, ext = validate_file(up); engine = scan(up)
                h = hashlib.sha256()
                for c in up.chunks(): h.update(c)
                up.seek(0)
                key_path = default_storage.save(f'evidence/{po.org_id}/{uuid.uuid4()}{ext}', up); stored.append(key_path)
                f = FileObject.objects.create(org_id=po.org_id, entity_id=po.entity_id, filename=f'Vendor dispatch · {Path(up.name).name}'[:255], content_type=mime, size=up.size,
                                              checksum_sha256=h.hexdigest(), storage_key=key_path, uploaded_by_id=po.created_by_id, owner_type='procurement.purchaseorder', owner_id=po.pk,
                                              doc_type=DOCS[key], status='complete', scan_status='clean', scan_engine=engine)
                ids.append(str(f.pk))
            d.file_ids = ids; d.save(update_fields=['file_ids'])
            audit('purchase_order.vendor_dispatch', po, actor=None, data={'dispatch': str(d.pk), 'vehicle': vehicle, 'by': name, 'files': len(ids)})
    except Exception:
        for k in stored: default_storage.delete(k)
        raise
    _notify(po, d)
    return d


def _notify(po, d):
    try:
        from .handoff import BUYER_ROLES, STORE_ROLES, _send, _users
        users = set(_users(STORE_ROLES + BUYER_ROLES + ['MANAGEMENT_VIEWER', 'SUPER_ADMIN'], 'purchase_order', po))
        if po.created_by_id: users.add(po.created_by)
        items = ', '.join(f"{x['item']} {x['qty']:g} {x['uom']}" for x in d.lines[:3])
        when = f' · arriving {d.eta:%d %b}' if d.eta else ''
        _send(users, f'podispatch:{d.pk}', f'Material dispatched · {po.document_no}',
              f'{po.vendor.legal_name} · {d.vehicle_no}' + (f' · driver {d.driver_name} {d.driver_phone}'.rstrip() if d.driver_name or d.driver_phone else '') + f' · {items}{when}',
              f'/procurement/grn/new?po={po.pk}', 'alert')
    except Exception:
        pass
