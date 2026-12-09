"""Record sharing for external contractors, shared by can() and queryset scope.

The WO/vendor relationship is the assignment. Only released work and explicitly published/released document
revisions are shared. Internal drafts, approval notes and unpublished attachments are never implied by that share.
"""
from django.db.models import Q

RESOURCES={'work_order','contract_document'}
READ={'view','list'}


def party_q(user,resource):
    if not user.party_id or user.party_type not in ('vendor','contractor'):
        return Q(pk__in=[])
    if resource=='work_order':return Q(vendor_id=user.party_id,status__in=['released','closed'])
    if resource=='contract_document':return Q(wo__vendor_id=user.party_id,wo__status__in=['released','closed'],status='published',release_to_contractor=True)
    return Q(pk__in=[])


def file_ids(doc):
    """The exact file revisions shared with the contractor, never all files attached to the owning record."""
    if doc._meta.label_lower=='contracts.workorder':return {f['id'] for f in doc.signed_files}
    if doc._meta.label_lower=='contracts.contractdocument':return {f['fileId'] for f in doc.published_files}
    return set()
