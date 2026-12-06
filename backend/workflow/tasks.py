"""Overdue approvals create idempotent reminders, never automatic decisions."""
from celery import shared_task
from django.db import transaction
from django.utils import timezone
from core.services import emit
from .models import WorkflowTask

@shared_task
@transaction.atomic
def remind_overdue():
    count=0
    for task in WorkflowTask.objects.filter(status='pending',instance__status='in_review',due_at__lt=timezone.now()).select_related('instance'):
        source=f'workflow-overdue:{task.pk}:{task.due_at.isoformat()}'
        from core.models import OutboxEvent
        existed=OutboxEvent.objects.filter(source_event_id=source).exists()
        emit('workflow.overdue',source,{'taskId':str(task.pk),'instanceId':str(task.instance_id),'entityId':str(task.instance.entity_id),'stage':task.stage_name,'dueAt':task.due_at.isoformat(),'roles':task.roles})
        count+=not existed
    return count
