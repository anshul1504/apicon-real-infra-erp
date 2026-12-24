"""Explicit AUTO-01..05 integration points (routes, the one new read grant)."""
RESOURCES = {'data_entry_metrics'}


def extend_roles(roles):
    # AUTO-05 completion-time / prefill / correction report: company admin and management (entity read-only).
    for code in ('ORG_ADMIN', 'MANAGEMENT_VIEWER'):
        cur = roles[code][4].get('data_entry_metrics')
        roles[code][4]['data_entry_metrics'] = ('entity', sorted(set((cur[1] if cur else []) + ['list', 'view'])))


def register(router):
    from .api import ExtractionViewSet, ImportViewSet, MetricViewSet, OnboardingViewSet, ProvenanceViewSet, RecentViewSet, TemplateViewSet, VoiceViewSet
    router.register('field-provenance', ProvenanceViewSet, basename='field-provenance')
    router.register('recent-selections', RecentViewSet, basename='recent-selection')
    router.register('form-templates', TemplateViewSet, basename='form-template')
    router.register('import-jobs', ImportViewSet, basename='import-job')
    router.register('go-live-data', OnboardingViewSet, basename='go-live-data')
    router.register('document-extractions', ExtractionViewSet, basename='document-extraction')
    router.register('voice-drafts', VoiceViewSet, basename='voice-draft')
    router.register('form-metrics', MetricViewSet, basename='form-metric')


def sync():
    """Idempotent grant sync for existing databases; never touches data."""
    from django.db import transaction
    from iam.catalogue import ROLES
    from iam.models import RoleGrant
    with transaction.atomic():
        for code, (_, _, _, _, grants) in ROLES.items():
            for resource, (scope, actions) in grants.items():
                if resource not in RESOURCES: continue
                for act in actions: RoleGrant.objects.update_or_create(role_id=code, resource=resource, action=act, defaults={'scope': scope})
        for r, a in RoleGrant.objects.filter(resource__in=RESOURCES).values_list('resource', 'action').distinct():
            RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN', resource=r, action=a, defaults={'scope': 'entity'})
