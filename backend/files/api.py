"""Private, scope-checked evidence: upload, checksum completion, list and download."""
from django.core.exceptions import ValidationError as DjangoValidationError
import hashlib
import uuid
import warnings
from pathlib import Path
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse, Http404
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from core.models import LegalEntity
from core.services import DomainError, audit, emit, check_version
from iam.authz import Authz
from .models import FileObject


class _Open:
    """Supporting documents may be added at any stage except a cancelled / voided record (files stay versioned and audited)."""
    def __contains__(self, status): return status not in ('cancelled', 'void', 'voided', 'withdrawn')


OPEN = _Open()


def _owner_models():
    """Explicit owner registry: owner_type -> (model, statuses in which attachments may change)."""
    from procurement.models import PurchaseOrder, GoodsReceipt, MaterialBill, MaterialGatePass, MaterialTransfer, TransferReceipt, TransferDiscrepancy, MaterialRequest, GateEntry, QualityInspection, PurchaseReturn, PurchaseReturnPass, PurchaseReturnCredit
    from projects.models import Tender,ClientAgreement,ContractSecurity,SecurityAction,WorkItem,ScheduleOfRates,BillOfQuantities,Dpr,DrawingRevision
    from vendors.models import Vendor
    from vendors.integration import OWNERS as VENDOR_OWNERS
    from quality.integration import OWNERS as QC_OWNERS
    from snags.integration import OWNERS as SNAG_OWNERS
    from bridge_quality.integration import OWNERS as BRIDGE_QA_OWNERS
    from sales.integration import OWNERS as SALES_OWNERS
    from labour.integration import OWNERS as LABOUR_OWNERS
    from assets.integration import OWNERS as ASSET_OWNERS
    from plant.integration import OWNERS as PLANT_OWNERS
    from hr.integration import OWNERS as HR_OWNERS
    from helpdesk.integration import OWNERS as HELPDESK_OWNERS
    from security.integration import OWNERS as SECURITY_OWNERS
    from contracts.models import WorkOrder, WorkOrderVariation, Measurement, LabourReport, CompletionCertificate, SnagWaiver, ContractDocument, ContractorBill, ContractorSettlement
    return {
        **VENDOR_OWNERS, **QC_OWNERS, **SNAG_OWNERS, **BRIDGE_QA_OWNERS, **SALES_OWNERS, **LABOUR_OWNERS, **ASSET_OWNERS, **PLANT_OWNERS, **HR_OWNERS, **HELPDESK_OWNERS, **SECURITY_OWNERS,
        'contracts.contractorbill': (ContractorBill, {'draft','returned','rejected'}),
        'contracts.contractorsettlement': (ContractorSettlement, {'draft','returned','rejected'}),
        'contracts.contractdocument': (ContractDocument, {'draft'}),
        'contracts.completioncertificate': (CompletionCertificate, {'draft','returned','rejected'}),
        'contracts.snagwaiver': (SnagWaiver, {'draft','returned','rejected'}),
        'contracts.measurement': (Measurement, {'draft', 'returned', 'rejected'}),
        'contracts.labourreport': (LabourReport, {'draft', 'returned', 'rejected'}),
        'contracts.workorder': (WorkOrder, {'draft', 'returned', 'rejected', 'approved'}),
        'contracts.workordervariation': (WorkOrderVariation, {'draft', 'returned', 'rejected'}),
        'projects.dpr': (Dpr, {'draft','returned'}),  # PL-06 site photos
        'projects.drawingrevision': (DrawingRevision, {'draft','returned','rejected'}),  # PL-05 drawing file
        'projects.workitem': (WorkItem, {'draft','returned','rejected'}),
        'projects.scheduleofrates': (ScheduleOfRates, {'draft','returned','rejected'}),
        'projects.billofquantities': (BillOfQuantities, {'draft','returned','rejected'}),
        'projects.contractsecurity': (ContractSecurity, {'draft','returned','rejected'}),
        'projects.securityaction': (SecurityAction, {'draft','returned','rejected'}),
        'projects.tender': (Tender, {'draft','returned','rejected','approved','bid_submitted'}),
        'projects.clientagreement': (ClientAgreement, {'draft','returned','rejected'}),
        # PR-15: signed PO copies / acknowledgements stay attachable after release (each tagged with the PO revision).
        'procurement.purchaseorder': (PurchaseOrder, {'draft','returned','released','amending','closed'}),
        'procurement.goodsreceipt': (GoodsReceipt, {'draft','returned'}),
        'procurement.materialbill': (MaterialBill, {'draft','returned','on_hold','rejected'}),
        'procurement.materialgatepass': (MaterialGatePass, {'draft','returned','active'}),
        'procurement.materialtransfer': (MaterialTransfer, {'draft','returned','approved'}),
        'procurement.transferreceipt': (TransferReceipt, {'draft','returned'}),
        'procurement.transferdiscrepancy': (TransferDiscrepancy, {'draft','returned'}),
        "procurement.purchasereturn": (PurchaseReturn, {"draft", "returned"}),
        "procurement.purchasereturnpass": (PurchaseReturnPass, {"active"}),
        "procurement.purchasereturncredit": (PurchaseReturnCredit, {"awaiting_credit", "returned", "rejected"}),
        "procurement.gateentry": (GateEntry, {"draft"}),
        "procurement.qualityinspection": (QualityInspection, {"draft", "returned"}),
        "procurement.thirdpartyinspection": (__import__('procurement.models',fromlist=['ThirdPartyInspection']).ThirdPartyInspection, {"draft", "sent"}),
        "procurement.materialrequest": (MaterialRequest, {"draft", "returned"}),
        # VN-01 evidence (PAN, GST certificate, cancelled cheque, MSME) — editable unless under review/rejected
        "vendors.vendor": (Vendor, {"draft", "returned", "active", "blocked"}),
        **_more_owners(),
        # WT-2: proof of work (site photo, submitted letter, bill copy) on a task — assignee / assigner while it is live
        'worktasks.worktask': (__import__('worktasks.models',fromlist=['WorkTask']).WorkTask, {'open','in_progress','done'}),
        # HR-20b: site photos / DPR copy on an end-of-day report — the employee while it is not yet rated
        'hr.workreport': (__import__('hr.workreport_models',fromlist=['WorkReport']).WorkReport, {'submitted','returned'}),
    }


def _more_owners():
    """Supporting documents on the remaining registers (payments, journals, indents, RFQs, claims, estimates, budgets …)."""
    from accounting.models import Voucher, VendorPayment
    from procurement.models import Indent, Rfq, MaterialIssue, StockAdjustment
    from projects.models import EotClaim, PriceVariationClaim, ContractAdvance, ProjectEstimate, Budget, InspectionVisit
    return {m._meta.label_lower: (m, OPEN) for m in (Voucher, VendorPayment, Indent, Rfq, MaterialIssue, StockAdjustment, EotClaim, PriceVariationClaim,
                                                      ContractAdvance, ProjectEstimate, Budget, InspectionVisit)}


def owner(user, owner_type, owner_id, write=False):
    # An explicit owner registry prevents arbitrary model lookup or cross-scope linking.
    reg = _owner_models()
    if owner_type not in reg:raise DomainError('This record type does not support attachments.')
    model, writable = reg[owner_type]
    try: doc=model.objects.filter(pk=owner_id,org=user.org).first()
    except (ValueError,TypeError,DjangoValidationError):raise Http404
    if owner_type=='hr.workreport':  # HR-20b: the employee, their managers up the chain and HR / management (same as the report)
        from hr.workreport_api import team_ids,view_entities
        mine=bool(doc) and doc.employee.user_id==user.pk
        seen=bool(doc) and (mine or doc.employee_id in team_ids(user) or doc.entity_id in view_entities(Authz(user)))
        allowed=lambda act:seen and (act=='view' or mine)
    elif owner_type.startswith('hr.'):  # HR-14: role + employee scope (incl. self) on every open / download
        from hr.access import can as hr_can
        allowed=lambda act:hr_can(Authz(user),doc.RESOURCE,act,doc)
    elif owner_type=='worktasks.worktask':  # WT-2: whoever sees the task reads proof; assignee / assigner / admin add it
        from worktasks.services import visible_q,is_admin
        seen=bool(doc) and model.objects.filter(visible_q(user)).filter(pk=doc.pk).exists()
        allowed=lambda act:seen and (act=='view' or user.pk in (doc.assignee_id,doc.created_by_id) or is_admin(user))
    elif owner_type=='helpdesk.ticket':  # IT-01: requester, watchers and IT support (no role grant needed to report an issue)
        from helpdesk.services import can_see
        allowed=lambda act:bool(doc) and can_see(user,Authz(user),doc)
    else:allowed=lambda act:Authz(user).can(doc.RESOURCE,act,doc).allowed
    if not doc or not allowed('view'):raise Http404
    if write and (doc.status not in writable or not allowed('edit_draft')):raise Http404
    if write and doc._meta.label_lower=='snags.snag':
        from snags.services import can_write_evidence
        if not can_write_evidence(user,doc):raise Http404
    return doc


# PR-15 classification catalogue (stable codes; labels are display only).
DOC_TYPES={'signed_copy':'Signed copy','invoice':'Supplier invoice','challan':'Delivery challan / e-way bill','test_certificate':'Test certificate / MTC',
    'inspection_report':'Inspection / third-party report','photo':'Photo evidence','material_photo':'Material photo','vehicle_photo':'Vehicle photo','weight_slip':'Weighbridge / kata parchi slip','bank_proof':'Cancelled cheque / passbook','correspondence':'Correspondence','approval_note':'Approval note',
    'credit_note':'Credit / debit note','contract':'Contract / agreement',
    'quotation':'Quotation / estimate','work_order':'Work order / LOA','measurement':'Measurement sheet / MB','drawing':'Drawing / design',
    'payment_proof':'Payment proof / UTR / bank advice','bill':'RA bill / client bill','tax_document':'GST / TDS / tax document','govt_letter':'Govt / client letter',
    'permit':'Permit / NOC / licence','insurance':'Insurance policy','warranty':'Warranty / guarantee / BG','lab_report':'Lab / material test report',
    'mom':'Minutes of meeting','hindrance':'Hindrance / delay record','site_video':'Site video','calculation':'Calculation / BOQ working',
    'kyc':'KYC (PAN / GST / Aadhaar)','manual':'Manual / catalogue','other':'Other'}
SCAN_ENGINE='structural-v1'
# Active content that has no place in procurement evidence (PDF actions/scripts/embedded payloads) and the EICAR test marker.
# Long tokens only, so random compressed bytes cannot plausibly false-positive. Not a substitute for AV (see plan §11).
_UNSAFE=(b'/JavaScript',b'/Launch',b'/EmbeddedFile',b'/RichMedia',b'EICAR-STANDARD-ANTIVIRUS-TEST-FILE')


def scan(up):
    """Upload scan (PR-15): signature/structure already validated; reject active content before anything is stored."""
    data=b''.join(up.chunks());up.seek(0)
    hit=next((m for m in _UNSAFE if m in data),None)
    if hit:raise DomainError('The file contains active or embedded content and was rejected by the upload scan.',code='FILE_UNSAFE',field_errors={'file':['Upload scan rejected this file']})
    return SCAN_ENGINE


def owner_revision(doc):
    """Revision of the owning record at upload: PO release revision when present, otherwise the record version."""
    return getattr(doc,'revision',None) if hasattr(doc,'revision') else getattr(doc,'version',None)


def _owner_allows(user,f,action='view'):
    if f.org_id!=user.org_id:return False
    if not f.owner_type:return f.uploaded_by_id==user.pk
    try:
        doc=owner(user,f.owner_type,f.owner_id,action!='view')
        if user.party_id and doc._meta.label_lower in ('contracts.workorder','contracts.contractdocument'):
            from iam.contract_parties import file_ids
            return action=='view' and str(f.pk) in file_ids(doc)
        return True
    except (Http404,DomainError):return False


def _tender_proof_retained(f):
    if f.owner_type!='projects.tender':return False
    from projects.models import Tender
    from django.db.models import Q
    return Tender.objects.filter(pk=f.owner_id).filter(Q(evidence_snapshot__bid__fileId=str(f.pk))|Q(evidence_snapshot__result__fileId=str(f.pk))).exists()


def _quality_proof_retained(f):
    if not f.owner_type.startswith(('quality.','snags.','bridge_quality.')):return False
    from quality.services import evidence_locked as inspection_evidence
    from snags.services import evidence_locked as snag_evidence
    from bridge_quality.services import evidence_locked as bridge_evidence
    return any(check(f.pk) for check in (inspection_evidence,snag_evidence,bridge_evidence))


def _contract_proof_retained(f):
    if f.owner_type=='contracts.workorder':
        from contracts.models import WorkOrder
        return WorkOrder.objects.filter(pk=f.owner_id,signed_files__contains=[{'id':str(f.pk)}]).exists()
    if f.owner_type=='contracts.contractdocument':
        from contracts.models import ContractDocument
        from django.db.models import Q
        return ContractDocument.objects.filter(pk=f.owner_id).filter(Q(published_files__contains=[{'fileId':str(f.pk)}])|Q(history__contains=[{'files':[{'fileId':str(f.pk)}]}])).exists()
    return False


def _out(f):return {'id':str(f.pk),'filename':f.filename,'contentType':f.content_type,'size':f.size,'checksum':f.checksum_sha256,'status':f.status,'revision':f.revision,'version':f.version,'createdAt':f.created_at.isoformat(),
    'docType':f.doc_type or 'other','docTypeLabel':DOC_TYPES.get(f.doc_type or 'other',f.doc_type),'isCurrent':f.is_current,'ownerRevision':f.owner_revision,
    'supersedesId':str(f.supersedes_id) if f.supersedes_id else None,'uploadedBy':f.uploaded_by.get_full_name() or f.uploaded_by.username,'scanStatus':f.scan_status,
    'approvalLinked':f.approval_links.exists(),'retainedFor':'quality_signoff' if _quality_proof_retained(f) else 'tender_bid_result' if _tender_proof_retained(f) else 'contract_published_or_signed' if _contract_proof_retained(f) else None}


def event(f,actor,action,reason=''):
    audit('file.'+action,f,actor=actor,reason=reason)
    emit('file.changed',f'file:{f.pk}:{f.version}',{'id':str(f.pk),'version':f.version,'status':f.status})


OOXML={'.xlsx':('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','xl/'),'.docx':('application/vnd.openxmlformats-officedocument.wordprocessingml.document','word/'),
       '.pptx':('application/vnd.openxmlformats-officedocument.presentationml.presentation','ppt/')}


def _office(up,ext):
    """Macro-free Office Open XML only (no vbaProject / ActiveX / embedded OLE)."""
    import zipfile
    try:
        with zipfile.ZipFile(up) as z:
            names=z.namelist()
            if '[Content_Types].xml' not in names or not any(n.startswith(OOXML[ext][1]) for n in names):raise ValueError
            if any(n.lower().endswith('vbaproject.bin') or '/activex/' in n.lower() or '/embeddings/' in n.lower() for n in names):
                raise DomainError('Office files with macros or embedded objects are not allowed — save as a normal .xlsx / .docx / .pptx.',code='FILE_TYPE')
            if sum(i.file_size for i in z.infolist())>200*1024*1024:raise ValueError
    except (zipfile.BadZipFile,ValueError,KeyError):raise DomainError('This Office file could not be read.',code='FILE_TYPE')
    finally:up.seek(0)
    return OOXML[ext][0],ext


def validate_file(up):
    if not up or not up.size or up.size>settings.FILE_MAX_BYTES:raise DomainError('Choose a non-empty file up to 25 MB.',field_errors={'file':['File is missing or too large']})
    header=up.read(16);up.seek(0)
    ext=Path(getattr(up,'name','') or '').suffix.lower()
    if header.startswith(b'%PDF-'):return 'application/pdf','.pdf'
    if header.startswith(b'PK\x03\x04') and ext in OOXML:return _office(up,ext)
    if ext=='.dwg' and header[:2]==b'AC':return 'image/vnd.dwg','.dwg'
    if ext in ('.mp4','.mov') and header[4:8]==b'ftyp':return ('video/mp4' if ext=='.mp4' else 'video/quicktime'),ext
    if ext in ('.csv','.txt'):
        try:up.read(65536).decode('utf-8');up.seek(0);return ('text/csv' if ext=='.csv' else 'text/plain'),ext
        except UnicodeDecodeError:up.seek(0);raise DomainError('CSV / text file must be UTF-8.',code='FILE_TYPE')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(up,formats=['JPEG','PNG','WEBP']) as image:
                if image.width*image.height>32_000_000:raise ValueError
                mime=Image.MIME[image.format];ext={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp'}[image.format];image.verify()
        up.seek(0);return mime,ext
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombWarning,Image.DecompressionBombError):raise DomainError('Choose a PDF, photo (JPG / PNG / WebP), Excel / Word / PowerPoint (.xlsx .docx .pptx), AutoCAD .dwg, video (.mp4 .mov) or CSV file.',code='FILE_TYPE')


@api_view(['POST'])
@parser_classes([MultiPartParser,FormParser])
def upload(request):
    up=request.FILES.get('file');mime,ext=validate_file(up);engine=scan(up)
    doc_type=str(request.data.get('docType') or '')
    if doc_type and doc_type not in DOC_TYPES:raise DomainError('Choose a valid document type.',field_errors={'docType':['Unknown document type']})
    try:operation=uuid.UUID(str(request.data.get('operationId','')))
    except ValueError:raise DomainError('A valid upload operationId is required.')
    entity=LegalEntity.objects.filter(pk=request.data.get('entityId'),org=request.user.org,is_active=True).first()
    task_proof=request.data.get('ownerType') in ('worktasks.worktask','hr.workreport')  # WT-2: the task (not a role grant) decides who may attach
    if not entity or not (task_proof or any(g.entity_id==entity.pk for g in Authz(request.user).grantables)):raise Http404
    doc=None
    if request.data.get('ownerType'):
        doc=owner(request.user,request.data['ownerType'],request.data.get('ownerId'),True)
        if doc.entity_id!=entity.pk:raise DomainError('Attachment entity must match its record.')
    prior=None
    if request.data.get('supersedesId'):
        # A new revision replaces the current file of the same record; the prior file stays readable as history.
        if not doc:raise DomainError('A revision must name its owning record.')
        prior=FileObject.objects.filter(pk=request.data['supersedesId'],org=request.user.org,owner_type=doc._meta.label_lower,owner_id=doc.pk,status='complete',is_removed=False).first()
        if not prior:raise Http404
        if not prior.is_current:raise DomainError('Only the current revision can be superseded.',code='REVISION_CONFLICT',status=409)
        check_version(prior,request.data.get('supersedesVersion'))
    digest=hashlib.sha256()
    for chunk in up.chunks():digest.update(chunk)
    up.seek(0);checksum=digest.hexdigest()
    old=FileObject.objects.filter(operation_id=operation).first()
    if old:
        if old.uploaded_by_id!=request.user.pk or old.checksum_sha256!=checksum or old.entity_id!=entity.pk or old.owner_id!=(doc.pk if doc else None):raise DomainError('Upload operation already used.',code='IDEMPOTENCY_CONFLICT',status=409)
        return Response(_out(old),status=201)
    stored=None
    try:
        with transaction.atomic():
            stored=default_storage.save(f'evidence/{request.user.org_id}/{uuid.uuid4()}{ext}',up)
            f=FileObject.objects.create(org=request.user.org,entity=entity,filename=Path(up.name).name[:255],content_type=mime,size=up.size,checksum_sha256=checksum,storage_key=stored,uploaded_by=request.user,operation_id=operation,owner_type=doc._meta.label_lower if doc else '',owner_id=doc.pk if doc else None,
                doc_type=doc_type or (prior.doc_type if prior else 'other'),supersedes=prior,revision=prior.revision+1 if prior else 1,
                owner_revision=owner_revision(doc) if doc else None,scan_status='clean',scan_engine=engine)
            event(f,request.user,'upload')
        return Response(_out(f),status=201)
    except Exception:
        if stored:default_storage.delete(stored)
        raise


class CompleteIn(serializers.Serializer):
    checksum=serializers.CharField(max_length=64)
    expectedVersion=serializers.IntegerField(min_value=1)
    ownerType=serializers.CharField(required=False,allow_blank=True)
    ownerId=serializers.UUIDField(required=False)


@api_view(['POST'])
@transaction.atomic
def complete(request,pk):
    f=FileObject.objects.select_for_update().filter(pk=pk,uploaded_by=request.user,org=request.user.org,is_removed=False).first()
    if not f:raise Http404
    s=CompleteIn(data=request.data);s.is_valid(raise_exception=True);d=s.validated_data
    if f.status=='complete' and d['checksum']==f.checksum_sha256 and (not d.get('ownerId') or d['ownerId']==f.owner_id):return Response(_out(f))
    check_version(f,d['expectedVersion'])
    if d['checksum']!=f.checksum_sha256:raise DomainError('Checksum mismatch. Upload the file again.',code='CHECKSUM_MISMATCH')
    if d.get('ownerType'):
        doc=owner(request.user,d['ownerType'],d.get('ownerId'),True)
        if doc.entity_id!=f.entity_id or f.owner_id and f.owner_id!=doc.pk:raise DomainError('An attachment cannot be moved to another record.')
        f.owner_type=d['ownerType'];f.owner_id=doc.pk;f.owner_revision=owner_revision(doc)
    elif f.owner_type:owner(request.user,f.owner_type,f.owner_id,True)
    if f.supersedes_id:
        prior=FileObject.objects.select_for_update().get(pk=f.supersedes_id)
        if not prior.is_current or prior.is_removed:raise DomainError('Another revision was published first; reload and upload again.',code='REVISION_CONFLICT',status=409)
        prior.is_current=False;prior.version+=1;prior.save(update_fields=['is_current','version']);event(prior,request.user,'superseded')
    f.status='complete';f.is_current=True;f.version+=1;f.save();event(f,request.user,'complete')
    return Response(_out(f))


@api_view(['GET'])
def listing(request):
    doc=owner(request.user,request.query_params.get('ownerType'),request.query_params.get('ownerId'))
    files=FileObject.objects.filter(org=request.user.org,owner_type=doc._meta.label_lower,owner_id=doc.pk,status='complete',is_removed=False).select_related('uploaded_by').order_by('-created_at')
    shared=bool(request.user.party_id and doc._meta.label_lower in ('contracts.workorder','contracts.contractdocument'))
    if shared:
        from iam.contract_parties import file_ids
        files=files.filter(pk__in=file_ids(doc))
    elif request.query_params.get('history')!='1':files=files.filter(is_current=True)
    rows=[]
    for f in files:
        row=_out(f)
        if shared:
            # A private newer draft must not reveal its existence or owner through shared-file metadata.
            row.update({'isCurrent':True,'supersedesId':None,'uploadedBy':'Apicon','approvalLinked':False,'retainedFor':'released_contract_document'})
        rows.append(row)
    return Response({'items':rows,'nextCursor':None})


@api_view(['DELETE','PATCH'])
@transaction.atomic
def remove(request,pk):
    f=FileObject.objects.select_for_update().filter(pk=pk,org=request.user.org,is_removed=False).first()
    if not f or not _owner_allows(request.user,f,'edit'):raise Http404
    check_version(f,request.data.get('expectedVersion'))
    if request.method=='PATCH':
        # Reclassification only; content and revision chain are immutable.
        doc_type=str(request.data.get('docType',''))
        if doc_type not in DOC_TYPES:raise DomainError('Choose a valid document type.',field_errors={'docType':['Unknown document type']})
        f.doc_type=doc_type;f.version+=1;f.save(update_fields=['doc_type','version']);event(f,request.user,'classified')
        return Response(_out(f))
    reason=str(request.data.get('reason','')).strip()
    if not reason:raise DomainError('A reason is required.')
    if _quality_proof_retained(f):raise DomainError('This file revision is retained by a QC response, snag resolution or bridge QA sign-off; create a new revision instead.',code='EVIDENCE_LOCKED',status=409)
    if _contract_proof_retained(f):raise DomainError('This revision supports a published or signed contract document and cannot be withdrawn.',code='EVIDENCE_LOCKED',status=409)
    if _tender_proof_retained(f):raise DomainError('This file revision supports a recorded tender bid/result and cannot be withdrawn; publish a new revision instead.',code='EVIDENCE_LOCKED',status=409)
    if f.approval_links.exists():raise DomainError('This revision is evidence on an approval and cannot be removed; publish a new revision instead.',code='EVIDENCE_LOCKED',status=409)
    f.is_removed=True;f.version+=1
    if f.is_current and f.supersedes_id:
        # Removing a mistaken latest revision restores the previous one as current.
        prior=FileObject.objects.select_for_update().get(pk=f.supersedes_id)
        if not prior.is_removed:prior.is_current=True;prior.version+=1;prior.save(update_fields=['is_current','version'])
    f.is_current=False;f.save();event(f,request.user,'remove',reason)
    return Response(_out(f))


@api_view(['GET'])
def download(request,pk):
    f=FileObject.objects.filter(pk=pk,status='complete',is_removed=False).first()
    if not f or not _owner_allows(request.user,f):raise Http404
    try:handle=default_storage.open(f.storage_key,'rb')
    except FileNotFoundError:raise Http404
    audit('file.download',f,actor=request.user)
    response=FileResponse(handle,as_attachment=True,content_type=f.content_type,filename=f.filename)
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff'
    return response
