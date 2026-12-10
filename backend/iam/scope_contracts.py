"""Shared scope anchors for documents whose two authorised parties occupy different sites.

Used by Authz.can and Authz.scope_q, including workflow, evidence, assistant and APIs.
An anchor is (project field, site field); omitted model fields never imply entity-wide access.
"""
ORIGIN = ('project_id', 'site_id')
DESTINATION = ('destination_project_id', 'destination_site_id')
RECEIPT_ORIGIN = ('origin_project_id', 'origin_site_id')
TRANSFER_TO = ('to_project_id', 'to_site_id')


def record_anchors(resource, action):
    if resource == 'material_transfer':
        if action in ('view', 'list'):
            return (ORIGIN, DESTINATION)
        return (DESTINATION,) if action == 'receive' else (ORIGIN,)
    if resource == 'transfer_receipt':
        return (RECEIPT_ORIGIN, ORIGIN) if action in ('view', 'list') else (ORIGIN,)
    if resource == 'transfer_discrepancy':
        if action in ('view', 'list'):
            return (ORIGIN, DESTINATION)
        if action in ('create_draft', 'edit_draft', 'submit', 'approve_destination'):
            return (DESTINATION,)
        return (ORIGIN,)
    if resource == 'employee_transfer':  # HR-04 releasing (origin) and receiving (to_project) managers
        if action in ('view', 'list'):
            return (ORIGIN, TRANSFER_TO)
        return (TRANSFER_TO,) if action == 'receive' else (ORIGIN,)
    return (ORIGIN,)
