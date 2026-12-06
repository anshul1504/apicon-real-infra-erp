"""Private organisation documents with immutable file revisions and audited removal."""
import hashlib
import uuid
from pathlib import Path
import warnings

from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse, Http404
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from core.services import DomainError, Forbidden, audit, check_version, emit
from iam.settings_api import SettingsViewSet
from .models import OrganisationDocument

CATEGORIES = ["company_profile", "registration", "tax", "certificate", "other"]


def scope(request, write=False):
    view = SettingsViewSet()
    view.request = request
    view.setup_access("organisation")
    if write and not view.super_admin: raise Forbidden("Corporate administrator permission is required to manage company documents.")
    return view


def output(doc, can_write=False):
    editable = can_write and doc.is_current and not doc.is_removed
    return {"id": str(doc.pk), "title": doc.title, "category": doc.category, "filename": doc.filename,
            "contentType": doc.content_type, "size": doc.size, "checksum": doc.checksum,
            "revision": doc.revision, "version": doc.version, "is_current": doc.is_current,
            "is_removed": doc.is_removed, "supersedes": str(doc.supersedes_id) if doc.supersedes_id else None,
            "uploadedBy": doc.uploaded_by.get_full_name() or doc.uploaded_by.username, "createdAt": doc.created_at,
            "permissions": {"edit": editable, "delete": editable, "replace": editable, "download": not doc.is_removed}}


class DocumentIn(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    category = serializers.ChoiceField(choices=CATEGORIES)
    operationId = serializers.UUIDField()
    expectedVersion = serializers.IntegerField(min_value=1, required=False)


def write_event(doc, actor, action, reason=""):
    audit(action, doc, actor=actor, reason=reason, data={"revision": doc.revision, "checksum": doc.checksum})
    emit("company_document.changed", f"company-document:{doc.pk}:{doc.version}", {"id": str(doc.pk), "version": doc.version, "revision": doc.revision})


def upload_document(request, previous=None):
    scope(request, True)
    s = DocumentIn(data=request.data)
    s.is_valid(raise_exception=True)
    data = s.validated_data
    upload = request.FILES.get("file")
    if not upload or not upload.size or upload.size > 50 * 1024 * 1024:
        raise DomainError("Choose a PDF or image up to 50 MB.", field_errors={"file": ["A non-empty file up to 50 MB is required"]})
    header = upload.read(16)
    upload.seek(0)
    if header.startswith(b"%PDF-"):
        content_type, extension = "application/pdf", ".pdf"
    else:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as im:
                    if im.width * im.height > 32_000_000: raise ValueError
                    content_type = Image.MIME[im.format]
                    extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[im.format]
                    im.verify()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError):
            raise DomainError("Use a PDF, JPG, PNG or WebP document.", field_errors={"file": ["Unsupported or invalid file"]})
        upload.seek(0)
    digest = hashlib.sha256()
    for chunk in upload.chunks(): digest.update(chunk)
    upload.seek(0)
    checksum = digest.hexdigest()
    replay = OrganisationDocument.objects.filter(operation_id=data["operationId"], org=request.user.org).first()
    if replay:
        if replay.checksum != checksum or replay.title != data["title"] or replay.category != data["category"] or replay.supersedes_id != previous:
            raise DomainError("This upload operation was already used for another file.", code="IDEMPOTENCY_CONFLICT", status=409)
        return Response(output(replay, True), status=201)
    stored = None
    try:
        with transaction.atomic():
            old = None
            if previous:
                old = OrganisationDocument.objects.select_for_update().filter(pk=previous, org=request.user.org).first()
                if not old: raise Http404
                check_version(old, data.get("expectedVersion"))
                if not old.is_current or old.is_removed: raise DomainError("This revision can no longer be replaced.", code="NOT_EDITABLE", status=409)
            stored = default_storage.save(f"company-documents/{request.user.org_id}/{uuid.uuid4()}{extension}", upload)
            doc = OrganisationDocument.objects.create(org=request.user.org, title=data["title"], category=data["category"],
                filename=Path(upload.name).name[:255], file=stored, content_type=content_type, size=upload.size, checksum=checksum,
                uploaded_by=request.user, operation_id=data["operationId"], supersedes=old, revision=old.revision+1 if old else 1)
            if old:
                old.is_current = False
                old.version += 1
                old.save(update_fields=["is_current", "version", "updated_at"])
            write_event(doc, request.user, "company_document.upload")
        return Response(output(doc, True), status=201)
    except Exception:
        if stored: default_storage.delete(stored)
        raise


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def documents(request):
    view = scope(request)
    if request.method == "POST": return upload_document(request)
    docs = OrganisationDocument.objects.filter(org=request.user.org, is_removed=False).select_related("uploaded_by").order_by("-created_at")
    return Response({"items": [output(doc, view.super_admin) for doc in docs], "permissions": {"create": view.super_admin}})


@api_view(["GET", "PATCH", "DELETE"])
def document(request, pk):
    view = scope(request, request.method != "GET")
    with transaction.atomic():
        doc = OrganisationDocument.objects.select_for_update().filter(pk=pk, org=request.user.org).first()
        if not doc: raise Http404
        if request.method == "GET": return Response(output(doc, view.super_admin))
        check_version(doc, request.data.get("expectedVersion"))
        if not doc.is_current or doc.is_removed: raise DomainError("Historical revisions are read-only.", code="NOT_EDITABLE", status=409)
        if request.method == "DELETE":
            reason = str(request.data.get("reason", "")).strip()
            if not reason: raise DomainError("A removal reason is required.", field_errors={"reason": ["Required"]})
            doc.is_removed = True
        else:
            unknown = set(request.data) - {"title", "category", "expectedVersion"}
            if unknown: raise DomainError("Only title and category can be changed.")
            s = DocumentIn(data={"title": request.data.get("title", doc.title), "category": request.data.get("category", doc.category), "operationId": doc.operation_id})
            s.is_valid(raise_exception=True)
            doc.title, doc.category = s.validated_data["title"], s.validated_data["category"]
        doc.version += 1
        doc.save()
        write_event(doc, request.user, "company_document.remove" if request.method == "DELETE" else "company_document.update", reason if request.method == "DELETE" else "")
    return Response(output(doc, view.super_admin))


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def revisions(request, pk): return upload_document(request, pk)


@api_view(["GET"])
def download(request, pk):
    scope(request)
    doc = OrganisationDocument.objects.filter(pk=pk, org=request.user.org, is_removed=False).first()
    if not doc: raise Http404
    try: handle = doc.file.open("rb")
    except FileNotFoundError: raise Http404
    response = FileResponse(handle, as_attachment=True, filename=doc.filename, content_type=doc.content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    audit("company_document.download", doc, actor=request.user)
    return response
