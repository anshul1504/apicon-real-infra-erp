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


def _owner_models():
    """Explicit owner registry: owner_type -> (model, statuses in which attachments may change)."""
    from procurement.models import MaterialBill, MaterialGatePass, MaterialTransfer, TransferReceipt, TransferDiscrepancy, MaterialRequest, GateEntry, QualityInspection, PurchaseReturn, PurchaseReturnPass, PurchaseReturnCredit
    from vendors.models import Vendor
    return {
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
        "procurement.materialrequest": (MaterialRequest, {"draft", "returned"}),
        # VN-01 evidence (PAN, GST certificate, cancelled cheque, MSME) — editable unless under review/rejected
        "vendors.vendor": (Vendor, {"draft", "returned", "active", "blocked"}),
    }


def owner(user, owner_type, owner_id, write=False):
    # An explicit owner registry prevents arbitrary model lookup or cross-scope linking.
    reg = _owner_models()
    if owner_type not in reg:raise DomainError('This record type does not support attachments.')
    model, writable = reg[owner_type]
    try: doc=model.objects.filter(pk=owner_id,org=user.org).first()
    except (ValueError,TypeError,DjangoValidationError):raise Http404
    if not doc or not Authz(user).can(doc.RESOURCE,'view',doc).allowed:raise Http404
    if write and (doc.status not in writable or not Authz(user).can(doc.RESOURCE,'edit_draft',doc).allowed):raise Http404
    return doc


def _owner_allows(user,f,action='view'):
    if f.org_id!=user.org_id:return False
    if not f.owner_type:return f.uploaded_by_id==user.pk
    try:owner(user,f.owner_type,f.owner_id,action!='view');return True
    except (Http404,DomainError):return False


def _out(f):return {'id':str(f.pk),'filename':f.filename,'contentType':f.content_type,'size':f.size,'checksum':f.checksum_sha256,'status':f.status,'revision':f.revision,'version':f.version,'createdAt':f.created_at.isoformat()}


def event(f,actor,action,reason=''):
    audit('file.'+action,f,actor=actor,reason=reason)
    emit('file.changed',f'file:{f.pk}:{f.version}',{'id':str(f.pk),'version':f.version,'status':f.status})


def validate_file(up):
    if not up or not up.size or up.size>settings.FILE_MAX_BYTES:raise DomainError('Choose a non-empty file up to 25 MB.',field_errors={'file':['File is missing or too large']})
    header=up.read(16);up.seek(0)
    if header.startswith(b'%PDF-'):return 'application/pdf','.pdf'
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(up,formats=['JPEG','PNG','WEBP']) as image:
                if image.width*image.height>32_000_000:raise ValueError
                mime=Image.MIME[image.format];ext={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp'}[image.format];image.verify()
        up.seek(0);return mime,ext
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombWarning,Image.DecompressionBombError):raise DomainError('Choose a PDF, JPG, PNG or WebP file.',code='FILE_TYPE')


@api_view(['POST'])
@parser_classes([MultiPartParser,FormParser])
def upload(request):
    up=request.FILES.get('file');mime,ext=validate_file(up)
    try:operation=uuid.UUID(str(request.data.get('operationId','')))
    except ValueError:raise DomainError('A valid upload operationId is required.')
    entity=LegalEntity.objects.filter(pk=request.data.get('entityId'),org=request.user.org,is_active=True).first()
    if not entity or not any(g.entity_id==entity.pk for g in Authz(request.user).grantables):raise Http404
    doc=None
    if request.data.get('ownerType'):
        doc=owner(request.user,request.data['ownerType'],request.data.get('ownerId'),True)
        if doc.entity_id!=entity.pk:raise DomainError('Attachment entity must match its record.')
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
            f=FileObject.objects.create(org=request.user.org,entity=entity,filename=Path(up.name).name[:255],content_type=mime,size=up.size,checksum_sha256=checksum,storage_key=stored,uploaded_by=request.user,operation_id=operation,owner_type=doc._meta.label_lower if doc else '',owner_id=doc.pk if doc else None)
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
        f.owner_type=d['ownerType'];f.owner_id=doc.pk
    elif f.owner_type:owner(request.user,f.owner_type,f.owner_id,True)
    f.status='complete';f.version+=1;f.save();event(f,request.user,'complete')
    return Response(_out(f))


@api_view(['GET'])
def listing(request):
    doc=owner(request.user,request.query_params.get('ownerType'),request.query_params.get('ownerId'))
    files=FileObject.objects.filter(org=request.user.org,owner_type=doc._meta.label_lower,owner_id=doc.pk,status='complete',is_removed=False).order_by('-created_at')
    return Response({'items':[_out(f) for f in files],'nextCursor':None})


@api_view(['DELETE'])
@transaction.atomic
def remove(request,pk):
    f=FileObject.objects.select_for_update().filter(pk=pk,org=request.user.org,is_removed=False).first()
    if not f or not _owner_allows(request.user,f,'edit'):raise Http404
    check_version(f,request.data.get('expectedVersion'))
    reason=str(request.data.get('reason','')).strip()
    if not reason:raise DomainError('A reason is required.')
    f.is_removed=True;f.version+=1;f.save();event(f,request.user,'remove',reason)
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
