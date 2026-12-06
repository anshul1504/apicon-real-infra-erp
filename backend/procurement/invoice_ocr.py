"""Bounded local invoice extraction; proposals are never allocations or approval decisions."""
import re
import subprocess
import tempfile
from pathlib import Path
from django.core.files.storage import default_storage
from core.services import DomainError
from .receipts import evidence


def command(args):
    try:return subprocess.run(args,capture_output=True,text=True,timeout=30,check=True).stdout
    except FileNotFoundError:raise DomainError('Rebuild backend image for local invoice extraction',code='OCR_UNAVAILABLE',status=503)
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError):raise DomainError('Invoice extraction failed; upload a clearer scan or enter and review manually',code='OCR_FAILED')


def propose(obj):
    return propose_files(list(evidence(obj).order_by('created_at')[:3]))


def propose_files(files):
    if not files:raise DomainError('Attach a supplier invoice before extraction',code='INVOICE_REQUIRED')
    texts=[]
    for f in files:
        with tempfile.TemporaryDirectory(prefix='invoice-ocr-') as directory:
            path=Path(directory)/'invoice'
            with default_storage.open(f.storage_key,'rb') as src,path.open('wb') as dest:
                for chunk in src.chunks():dest.write(chunk)
            if f.content_type=='application/pdf':
                content=command(['pdftotext','-f','1','-l','10','-layout',str(path),'-'])
                if len(content.strip())<20:
                    command(['pdftoppm','-f','1','-l','3','-scale-to','2000','-png',str(path),str(Path(directory)/'page')])
                    content='\n'.join(command(['tesseract',str(p),'stdout','--psm','6']) for p in sorted(Path(directory).glob('page-*.png')))
            else:content=command(['tesseract',str(path),'stdout','--psm','6'])
            texts.append(content[:20000])
    text='\n'.join(texts)[:40000]
    number=re.search(r'(?:invoice\s*(?:no\.?|number|#))\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{1,99})',text,re.I)
    return {'text':text,'proposedInvoiceNo':number.group(1) if number else None,'requiresHumanReview':True,
        'files':[{'id':str(f.pk),'checksum':f.checksum_sha256} for f in files],
        'notice':'Verify invoice number/date, each PO and accepted GRN allocation, rates, tax, charges and deductions against the original document.'}
