"""WBS skeleton (Phase A). PL-08 revisions/ownership extended in Phase C."""
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import Project, TimeStamped
from masters.models import Uom


class WbsNode(TimeStamped):
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="wbs")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    uom = models.ForeignKey(Uom, on_delete=models.PROTECT, null=True, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = [("project", "code")]
        ordering = ["code"]

    def clean(self):
        # PL-08: cycles and cross-project parents are rejected
        if self.parent_id:
            if self.parent.project_id != self.project_id:
                raise ValidationError({"parent": "Parent must be in the same project"})
            node = self.parent
            while node:
                if node.pk == self.pk:
                    raise ValidationError({"parent": "Cycle in WBS hierarchy"})
                node = node.parent

    @property
    def entity_id(self):
        return self.project.entity_id

    def __str__(self):
        return f"{self.code} {self.name}"
