"""AUTO-03 document capture: local OCR → candidate header/lines with page + confidence → master matching → human review.

Nothing here writes a business record. The original file is untouched; every run is a new extraction revision and the
reviewer's final values and corrections are kept next to what was read.
"""
import re
import subprocess
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Max
from django.http import Http404
from django.utils import timezone

from core.services import DomainError, audit
from iam.authz import Authz

from .models import OCR_DOC_TYPES, DocumentExtraction

ENGINE = 'tesseract-5 eng+hin / pdftotext'
MAX_PAGES = 5
GSTIN_RAW = r'(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])'
GSTIN = re.compile(rf'\b{GSTIN_RAW}\b')
VEHICLE = re.compile(r'\b([A-Z]{2}[ -]?\d{1,2}[ -]?[A-Z]{1,3}[ -]?\d{4})\b')
DATE = re.compile(r'\b(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}[ -](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[ -,]+\d{2,4})\b', re.I)
NUMBER = re.compile(r'(?<![A-Za-z0-9])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![A-Za-z0-9])')
DOC_NO = {
    'invoice': r'(?:tax\s*)?(?:invoice|inv|bill)\s*(?:no\.?|number|#)',
    'challan': r'(?:delivery\s*)?(?:challan|d\.?\s*c\.?)\s*(?:no\.?|number|#)',
    'receipt': r'(?:receipt|cash\s*memo|memo|bill)\s*(?:no\.?|number|#)',
    'eway_bill': r'(?:e-?\s*way\s*bill|ewb)\s*(?:no\.?|number|#)?',
    'weighbridge': r'(?:slip|ticket|serial|rst)\s*(?:no\.?|number|#)',
}


def _run(args):
    try: return subprocess.run(args, capture_output=True, text=True, timeout=45, check=True).stdout
    except FileNotFoundError: raise DomainError('Local OCR is not installed on this server; enter the values manually', code='OCR_UNAVAILABLE', status=503)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        raise DomainError('Could not read this document; upload a clearer scan or enter the values manually', code='OCR_FAILED')


_LANGS = None


def _lang():
    """English + Hindi when the Hindi model is installed (Dockerfile adds tesseract-ocr-hin); English otherwise."""
    global _LANGS
    if _LANGS is None:
        try: _LANGS = 'eng+hin' if 'hin' in subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, timeout=10).stdout.split() else 'eng'
        except Exception: _LANGS = 'eng'
    return _LANGS


def _tsv_lines(tsv):
    """Group tesseract TSV words into lines with mean word confidence (0–1)."""
    groups = {}
    for row in tsv.splitlines()[1:]:
        c = row.split('\t')
        if len(c) < 12 or c[0] != '5' or not c[11].strip(): continue
        try: conf = float(c[10])
        except ValueError: continue
        g = groups.setdefault((int(c[2]), int(c[3]), int(c[4])), [[], []])
        g[0].append(c[11]); g[1].append(max(conf, 0))
    return [{'text': ' '.join(w), 'conf': round(sum(cs) / len(cs) / 100, 2)} for _, (w, cs) in sorted(groups.items())]


def read_pages(f):
    """→ [{'page': n, 'lines': [{'text', 'conf'}]}]. PDF text layers are read directly (confidence 1.0)."""
    with tempfile.TemporaryDirectory(prefix='doc-capture-') as d:
        src = Path(d) / 'source'
        with default_storage.open(f.storage_key, 'rb') as s, src.open('wb') as out:
            for chunk in s.chunks(): out.write(chunk)
        pages = []
        if f.content_type == 'application/pdf':
            for n in range(1, MAX_PAGES + 1):
                try: txt = _run(['pdftotext', '-f', str(n), '-l', str(n), '-layout', str(src), '-'])
                except DomainError:
                    break
                if txt.strip(): pages.append({'page': n, 'lines': [{'text': ln.strip(), 'conf': 1.0} for ln in txt.splitlines() if ln.strip()]})
                elif n == 1 or pages and pages[-1].get('scanned'):
                    _run(['pdftoppm', '-f', str(n), '-l', str(n), '-r', '200', '-png', str(src), str(Path(d) / f'p{n}')])
                    imgs = sorted(Path(d).glob(f'p{n}*.png'))
                    if not imgs: break
                    pages.append({'page': n, 'scanned': True, 'lines': _tsv_lines(_run(['tesseract', str(imgs[0]), 'stdout', '-l', _lang(), '--psm', '6', 'tsv']))})
                else: break
        else:
            pages.append({'page': 1, 'lines': _tsv_lines(_run(['tesseract', str(src), 'stdout', '-l', _lang(), '--psm', '6', 'tsv']))})
        return [{'page': p['page'], 'lines': p['lines']} for p in pages]


def _num(s):
    try: return Decimal(str(s).replace(',', ''))
    except (InvalidOperation, ValueError): return None


def _cand(field, value, ln, page, matches=None, conf=None):
    m = matches or []
    return {'field': field, 'value': value, 'confidence': round(conf if conf is not None else ln['conf'], 2), 'page': page, 'sourceText': ln['text'][:300],
            'matches': m, 'ambiguous': len(m) > 1}


def _after_label(pattern, text):
    m = re.search(pattern + r'\s*[:.\-]?\s*([A-Z0-9][A-Z0-9/\-]{1,39})', text, re.I)
    return m.group(1) if m and not re.fullmatch(r'(date|dated|dt)', m.group(1), re.I) else None


def extract(user, doc_type, pages):
    """Pure parser over OCR lines (unit-testable without tesseract)."""
    from masters.models import Item, Uom
    from vendors.models import Vendor
    authz = Authz(user)
    vendors = Vendor.objects.filter(org_id=user.org_id).filter(authz.scope_q('vendor', 'view', project_field=None, site_field=None))
    header, lines, warnings = {}, [], []

    def keep(c):  # highest-confidence candidate per field wins; others are listed as alternatives
        cur = header.get(c['field'])
        if not cur: header[c['field']] = c
        elif c['value'] != cur['value'] and c['confidence'] > cur['confidence']: header[c['field']] = {**c, 'alternatives': [cur['value']]}

    items = list(Item.objects.filter(org_id=user.org_id, is_active=True).select_related('base_uom')[:5000])
    uoms = {u.code.upper() for u in Uom.objects.filter(org_id=user.org_id)}
    words = lambda s: [w for w in re.findall(r'[a-z0-9]+', s.lower()) if len(w) >= 3 and not w.isdigit()]
    for p in pages:
        for i, ln in enumerate(p['lines']):
            t = ln['text']
            for g in set(GSTIN.findall(t.upper()) or re.findall(GSTIN_RAW, t.upper().replace(' ', ''))):
                v = list(vendors.filter(gstin=g)[:3])
                keep(_cand('gstin', g, ln, p['page']))
                if v: keep(_cand('supplier', str(v[0].pk) if len(v) == 1 else None, ln, p['page'], [{'id': str(x.pk), 'label': f'{x.document_no} — {x.legal_name}'} for x in v]))
            no = _after_label(DOC_NO.get(doc_type, DOC_NO['invoice']), t)
            if no: keep(_cand('documentNo', no, ln, p['page']))
            if re.search(r'\bdate|dated|dt\b', t, re.I) and DATE.search(t): keep(_cand('documentDate', DATE.search(t).group(1), ln, p['page']))
            if re.search(r'vehicle|truck|lorry|veh\.?\s*no', t, re.I) or doc_type in ('weighbridge', 'eway_bill'):
                vm = VEHICLE.search(t.upper())
                if vm: keep(_cand('vehicleNo', re.sub(r'[ -]', '', vm.group(1)), ln, p['page']))
            if re.search(r'e-?\s*way', t, re.I):
                em = re.search(r'\b(\d{12})\b', t.replace(' ', ''))
                if em: keep(_cand('ewayBillNo', em.group(1), ln, p['page']))
            nums = [_num(n) for n in NUMBER.findall(t)]
            nums = [n for n in nums if n is not None]
            if re.search(r'\b(cgst|sgst|igst|utgst|gst\s*amount|total\s*tax)\b', t, re.I) and nums:
                prev = header.get('taxAmount')
                if re.search(r'total\s*tax|gst\s*amount', t, re.I) or not prev: keep(_cand('taxAmount', f'{nums[-1]:f}', ln, p['page']))
                elif prev and prev['page'] == p['page'] and re.search(r'cgst|sgst|igst|utgst', prev['sourceText'], re.I):
                    header['taxAmount'] = {**prev, 'value': f"{Decimal(prev['value']) + nums[-1]:f}", 'sourceText': (prev['sourceText'] + ' | ' + t)[:300],
                                           'confidence': round(min(prev['confidence'], ln['conf']), 2)}
            if re.search(r'grand\s*total|total\s*amount|amount\s*payable|net\s*amount|invoice\s*total|^total\b', t, re.I) and nums:
                keep(_cand('totalAmount', f'{nums[-1]:f}', ln, p['page']))
            for label, field in (('gross', 'grossWeight'), ('tare', 'tareWeight'), ('net', 'netWeight')):
                if re.search(rf'\b{label}\b', t, re.I) and doc_type == 'weighbridge' and nums: keep(_cand(field, f'{nums[-1]:f}', ln, p['page']))
            # line items: catalogue code (exact) or every significant word of the item name present
            up, lw = t.upper(), set(words(t))
            hits = [it for it in items if re.search(rf'(?<![A-Z0-9]){re.escape(it.code.upper())}(?![A-Z0-9])', up)]
            partial = False
            if not hits: hits = [it for it in items if (ws := words(it.name)) and set(ws) <= lw]
            if not hits and nums:  # only the leading noun ("Cement 50 BAG"): offer candidates, never auto-pick
                hits = [it for it in items if (ws := words(it.name)) and ws[0] in lw][:6]
                partial = True
            if hits and nums:
                tail = up
                for it in hits[:1]: tail = tail.split(it.code.upper(), 1)[-1]
                qn = [n for n in (_num(x) for x in NUMBER.findall(tail)) if n is not None and n > 0] or [n for n in nums if n > 0]
                if not qn: continue
                uom = next((u for u in re.findall(r'[A-Z]+', tail) if u in uoms), None)
                single = len(hits) == 1 and not partial
                conf = ln['conf'] * (1 if single else 0.6)
                lines.append({'lineNo': len(lines) + 1, 'page': p['page'], 'sourceText': t[:300], 'confidence': round(conf, 2),
                              'itemId': str(hits[0].pk) if single else None, 'matches': [{'id': str(h.pk), 'label': f'{h.code} — {h.name}', 'uom': h.base_uom.code} for h in hits[:5]],
                              'ambiguous': not single, 'qty': f'{qn[0]:f}', 'uom': uom or (hits[0].base_uom.code if single else None),
                              'rate': f'{qn[1]:f}' if len(qn) >= 3 else None, 'amount': f'{qn[-1]:f}' if len(qn) >= 2 else None})
    if 'supplier' not in header:  # no GSTIN: try legal names in the first lines of page 1
        top = ' '.join(ln['text'] for ln in (pages[0]['lines'][:10] if pages else [])).lower()
        hits = [v for v in vendors.only('id', 'document_no', 'legal_name')[:3000] if len(v.legal_name) > 3 and v.legal_name.lower() in top]
        if hits:
            ln = next(l for l in pages[0]['lines'][:10] if any(v.legal_name.lower() in l['text'].lower() for v in hits))
            header['supplier'] = _cand('supplier', str(hits[0].pk) if len(hits) == 1 else None, ln, 1, [{'id': str(v.pk), 'label': f'{v.document_no} — {v.legal_name}'} for v in hits[:5]],
                                       conf=ln['conf'] * 0.8)
    required = OCR_DOC_TYPES[doc_type][1]
    for f in required:
        if f == 'quantities':
            if not lines: warnings.append('No catalogue items were recognised; add the lines while reviewing')
        elif f not in header: warnings.append(f'{f} was not found; enter it while reviewing')
    low = [c['field'] for c in header.values() if c['confidence'] < 0.7] + [f'line {l["lineNo"]}' for l in lines if l['confidence'] < 0.7]
    if low: warnings.append('Low confidence: ' + ', '.join(low))
    for c in header.values(): c['needsReview'] = c['field'] in required or c['ambiguous'] or c['confidence'] < 0.7
    return list(header.values()), lines, warnings


def _file(user, file_id):
    from files.api import _owner_allows
    from files.models import FileObject
    try: f = FileObject.objects.filter(pk=file_id, org_id=user.org_id, is_removed=False).first()
    except Exception: f = None
    if not f or not _owner_allows(user, f, 'view'): raise Http404
    if f.status != 'complete' or f.scan_status != 'clean': raise DomainError('This file is not ready (upload incomplete or failed the scan)', code='FILE_NOT_READY', status=409)
    if not (f.content_type.startswith('image/') or f.content_type == 'application/pdf'):
        raise DomainError('Only photos and PDFs can be read', code='UNSUPPORTED_FILE', field_errors={'fileId': ['Unsupported type']})
    return f


def run(user, file_id, doc_type):
    if doc_type not in OCR_DOC_TYPES: raise DomainError('This document type is not authorised for OCR', field_errors={'docType': [f'One of {", ".join(OCR_DOC_TYPES)}']})
    f = _file(user, file_id)
    pages = read_pages(f)
    header, lines, warnings = extract(user, doc_type, pages)
    text = '\n'.join(f"[page {p['page']}]\n" + '\n'.join(l['text'] for l in p['lines']) for p in pages)[:40000]
    with transaction.atomic():
        DocumentExtraction.objects.select_for_update().filter(file=f, status='proposed').update(status='superseded')
        rev = (DocumentExtraction.objects.filter(file=f).aggregate(m=Max('revision'))['m'] or 0) + 1
        x = DocumentExtraction.objects.create(org_id=user.org_id, file=f, file_revision=f.revision, file_checksum=getattr(f, 'checksum_sha256', '') or '', doc_type=doc_type,
                                              revision=rev, engine=ENGINE, pages=len(pages), text=text, header=header, lines=lines, warnings=warnings, created_by=user)
    audit('ocr.extracted', None, actor=user, org_id=user.org_id, object_type='autofill.documentextraction', object_id=str(x.pk),
          data={'file': str(f.pk), 'docType': doc_type, 'revision': rev, 'fields': len(header), 'lines': len(lines)})
    return x


def get(user, pk):
    x = DocumentExtraction.objects.filter(pk=pk, org_id=user.org_id).select_related('file', 'reviewed_by', 'created_by').first()
    if not x: raise Http404
    _file(user, x.file_id)
    return x


def history(user, file_id):
    f = _file(user, file_id)
    return list(DocumentExtraction.objects.filter(file=f).select_related('reviewed_by', 'created_by').order_by('-revision'))


def _blank(v): return v is None or str(v).strip() == ''


@transaction.atomic
def review(user, pk, version, final):
    """Reviewer confirms supplier, document no., tax and quantities (per document type). Corrections are kept for accuracy tracking."""
    from masters.models import Item
    from vendors.models import Vendor
    x = get(user, pk)
    x = DocumentExtraction.objects.select_for_update().get(pk=x.pk)
    if x.version != version: raise DomainError('Someone else changed this extraction; reload', code='STALE_VERSION', status=409)
    if x.status != 'proposed': raise DomainError('Only the latest unreviewed extraction can be reviewed; read the document again for a new revision', code='NOT_REVIEWABLE', status=409)
    errors = {}
    for f in OCR_DOC_TYPES[x.doc_type][1]:
        if f == 'supplier':
            if _blank(final.get('supplierId')): errors['supplierId'] = ['Confirm the supplier']
            elif not Vendor.objects.filter(pk=final['supplierId'], org_id=user.org_id).filter(Authz(user).scope_q('vendor', 'view', project_field=None, site_field=None)).exists():
                errors['supplierId'] = ['Unknown supplier']
        elif f == 'quantities':
            ls = final.get('lines') or []
            if not ls: errors['lines'] = ['Confirm at least one line with its quantity']
            for i, l in enumerate(ls):
                q = _num(l.get('qty'))
                if q is None or q <= 0: errors[f'lines[{i}].qty'] = ['Confirm a positive quantity']
                if _blank(l.get('itemId')) or not Item.objects.filter(pk=l['itemId'], org_id=user.org_id).exists(): errors[f'lines[{i}].itemId'] = ['Pick the catalogue item']
        elif _blank(final.get(f)): errors[f] = ['Confirm this value']
    for k in ('taxAmount', 'totalAmount', 'netWeight'):
        if not _blank(final.get(k)) and (_num(final[k]) is None or _num(final[k]) < 0): errors[k] = ['Not an amount']
    if errors: raise DomainError('Review the required fields before confirming', code='REVIEW_REQUIRED', field_errors=errors)
    extracted = {c['field']: c['value'] for c in x.header}
    extracted['supplierId'] = extracted.pop('supplier', None)
    corrections = []
    for k, v in final.items():
        if k == 'lines': continue
        if k in extracted and str(extracted[k] or '') != str(v or ''): corrections.append({'field': k, 'extracted': extracted[k], 'final': v})
        elif k not in extracted and not _blank(v): corrections.append({'field': k, 'extracted': None, 'final': v})
    by_no = {l['lineNo']: l for l in x.lines}
    for i, l in enumerate(final.get('lines') or []):
        src = by_no.get(l.get('lineNo'))
        if not src: corrections.append({'field': f'lines[{i}]', 'extracted': None, 'final': l}); continue
        for k in ('itemId', 'qty', 'rate', 'uom'):
            if k not in l: continue  # not sent = reviewer kept the read value
            a, b = src.get(k), l.get(k)
            if k in ('qty', 'rate') and _num(a) is not None and _num(b) is not None: same = _num(a) == _num(b)
            else: same = str(a or '') == str(b or '')
            if not same and not (_blank(a) and _blank(b)): corrections.append({'field': f'lines[{i}].{k}', 'extracted': a, 'final': b})
    x.final, x.corrections, x.status = final, corrections, 'reviewed'
    x.reviewed_by, x.reviewed_at, x.version = user, timezone.now(), x.version + 1
    x.save()
    audit('ocr.reviewed', None, actor=user, org_id=user.org_id, object_type='autofill.documentextraction', object_id=str(x.pk),
          data={'corrections': len(corrections), 'docType': x.doc_type})
    return x


def out(x, full=True):
    d = {'id': str(x.pk), 'fileId': str(x.file_id), 'fileRevision': x.file_revision, 'docType': x.doc_type, 'docTypeLabel': OCR_DOC_TYPES[x.doc_type][0],
         'revision': x.revision, 'status': x.status, 'engine': x.engine, 'pages': x.pages, 'version': x.version,
         'requiredReview': OCR_DOC_TYPES[x.doc_type][1], 'createdAt': x.created_at, 'by': x.created_by.get_full_name() or x.created_by.email,
         'reviewedBy': (x.reviewed_by.get_full_name() or x.reviewed_by.email) if x.reviewed_by_id else None, 'reviewedAt': x.reviewed_at,
         'corrections': len(x.corrections)}
    if full: d.update(header=x.header, lines=x.lines, warnings=x.warnings, final=x.final, correctionList=x.corrections, text=x.text)
    return d
