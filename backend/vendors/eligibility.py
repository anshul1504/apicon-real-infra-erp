"""Live, centrally evaluated award eligibility. Prior vendor records remain readable."""
from django.db.models import Q
from core.services import DomainError, business_date
from .models import VendorDocumentPolicy, VendorComplianceDocument, VendorDebarment

DOCUMENT_TYPES={'gst':'GST registration','pan':'PAN','msme':'MSME / Udyam','insurance':'Insurance','labour_license':'Labour licence (CLRA Form VI)','bocw':'BOCW compliance','quality':'Quality certification','other':'Other qualification'}


def blockers(vendor,on=None):
    on=on or business_date();out=[]
    if vendor.status!='active':out.append({'code':'VENDOR_NOT_ACTIVE','type':'status','message':'Vendor is not approved / is blocked'})
    for d in VendorDebarment.objects.filter(vendor=vendor,status='approved',revoked_at__isnull=True,starts_on__lte=on).filter(Q(ends_on__isnull=True)|Q(ends_on__gte=on)):
        out.append({'code':'VENDOR_DEBARRED','type':'debarment','message':f'Debarred by {d.authority}: {d.reference}','id':str(d.pk)})
    policy=VendorDocumentPolicy.objects.filter(entity_id=vendor.entity_id,status='approved').order_by('-approved_at').first()
    if policy:
        for rule in policy.rules:
            if vendor.vendor_type not in rule['vendorTypes']:continue
            kind=rule['documentType']
            doc=VendorComplianceDocument.objects.filter(vendor=vendor,document_type=kind,status='approved',valid_from__lte=on).filter(Q(expires_on__isnull=True)|Q(expires_on__gte=on)).first()
            if doc and (not rule.get('expiryRequired') or doc.expires_on):continue
            out.append({'code':'VENDOR_DOCUMENT_INVALID','type':kind,'message':f'{DOCUMENT_TYPES.get(kind,kind)}: mandatory evidence missing, not yet effective or expired'})
    return out


def require_award_eligible(vendor,on=None):
    bad=blockers(vendor,on)
    if bad:raise DomainError('; '.join(b['message'] for b in bad),code=bad[0]['code'],field_errors={'vendorId':[b['message'] for b in bad]},status=409)
    return vendor
