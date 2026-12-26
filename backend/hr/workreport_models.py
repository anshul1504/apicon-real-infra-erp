"""⭐ HR-20 End-of-day work report: an employee writes what they did today; the reporting manager (Employee.supervisor, up the chain)
rates and remarks it; HR sees the year's record when appraising (review cycle evaluations show the period summary)."""
import uuid

from django.conf import settings
from django.db import models


class WorkReport(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey('core.Organisation', on_delete=models.PROTECT, related_name='+')
    entity = models.ForeignKey('core.LegalEntity', on_delete=models.PROTECT, related_name='+')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='work_reports')
    date = models.DateField()
    project = models.ForeignKey('core.Project', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    work_done = models.TextField(max_length=4000)
    hours = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True)
    blockers = models.CharField(max_length=1000, blank=True)
    plan_next = models.CharField(max_length=1000, blank=True)
    status = models.CharField(max_length=12, default='submitted')  # submitted | returned | reviewed
    # HR-20b: line-wise work — [{activity, projectId, siteId, hours, qty, unit, taskId}] (several sites in one day)
    lines = models.JSONField(default=list, blank=True)
    return_note = models.CharField(max_length=1000, blank=True)  # manager sent it back for correction
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    submitted_at = models.DateTimeField(auto_now_add=True)
    late = models.BooleanField(default=False)  # written after the report day
    rating = models.PositiveSmallIntegerField(null=True, blank=True)  # 1–5 by the reporting manager
    manager_remark = models.CharField(max_length=1000, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', 'employee__code']
        constraints = [models.UniqueConstraint(fields=['employee', 'date'], name='one_work_report_per_day'),
                       models.CheckConstraint(condition=models.Q(rating__isnull=True) | models.Q(rating__gte=1, rating__lte=5), name='work_report_rating_1_5')]
        indexes = [models.Index(fields=['entity', 'date'])]
