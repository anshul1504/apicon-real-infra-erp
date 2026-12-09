"""Shared quality authority for completion; called inside the parent transaction.

Project-first locks are shared by quality writes, progress and certification so a
new blocking finding cannot race the completion check. Source snapshots use the
same scope as the gate and are retained with the WCC sign-off evidence.
"""
from django.db import transaction
from core.models import Project


@transaction.atomic
def require_completion(project, wbs=None, wo=None):
    from quality.gates import require_completion as inspection_gate
    from snags.gates import require_completion as snag_gate
    from bridge_quality.gates import require_completion as bridge_gate
    project = Project.objects.select_for_update().get(pk=project.pk)
    for gate in (inspection_gate, snag_gate, bridge_gate):
        gate(project, wbs=wbs, wo=wo)


def evidence_snapshot(project, wbs=None, wo=None):
    from quality.gates import evidence_snapshot as inspections
    from snags.gates import evidence_snapshot as snags
    from bridge_quality.gates import evidence_snapshot as bridge
    return [{'type': 'quality_gate', 'source': source, 'records': fn(project, wbs=wbs, wo=wo)}
            for source, fn in [('inspections', inspections), ('snags', snags), ('bridge_quality', bridge)]]


def completion_issues(project, wbs=None, wo=None):
    from core.services import DomainError
    from quality.gates import require_completion as inspection_gate
    from snags.gates import require_completion as snag_gate
    from bridge_quality.gates import require_completion as bridge_gate
    issues=[]
    for gate in (inspection_gate, snag_gate, bridge_gate):
        try:
            gate(project,wbs=wbs,wo=wo)
        except DomainError as exc:
            issues.append({'code':exc.code,'message':str(exc)})
    return issues
