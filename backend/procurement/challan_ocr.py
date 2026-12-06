"""Local-only OCR proposals: never a stock write or an automatic count."""
import re
import subprocess
import tempfile
from pathlib import Path
from django.core.files.storage import default_storage
from core.services import DomainError
from .receipts import evidence


def propose(gate):
    files=evidence(gate).filter(content_type__startswith='image/')
    text=[]
    for f in files[:5]:
        with tempfile.TemporaryDirectory(prefix='challan-ocr-') as directory:
            path=Path(directory)/'source'
            with default_storage.open(f.storage_key,'rb') as src, path.open('wb') as dest:
                for chunk in src.chunks():dest.write(chunk)
            try:
                result=subprocess.run(['tesseract',str(path),'stdout','--psm','6'],capture_output=True,text=True,timeout=30,check=True)
            except FileNotFoundError:
                raise DomainError('Local OCR is not installed; rebuild the backend Docker image',code='OCR_UNAVAILABLE',status=503)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError):
                raise DomainError('Could not read this photo; upload a clearer challan image',code='OCR_FAILED')
            text.append(result.stdout)
    joined='\n'.join(text)[:20000]
    proposals=[]
    for s in gate.po.lines.select_related('item').all():
        for line in joined.splitlines():
            if s.item.code.upper() in line.upper() or s.item.name.upper() in line.upper():
                tail=line.upper().split(s.item.code.upper(),1)[-1] if s.item.code.upper() in line.upper() else line.upper().split(s.item.name.upper(),1)[-1]
                quantities=re.findall(r'(?<![A-Z0-9])\d+(?:\.\d{1,3})?(?![A-Z0-9])',tail)
                proposals.append({'itemId':str(s.item_id),'item':s.item.name,'poLineId':str(s.pk),'proposedQty':quantities[0] if quantities else None,'sourceText':line[:500]})
    return {'text':joined,'proposals':proposals,'requiresHumanReview':True}
