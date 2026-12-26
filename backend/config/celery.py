import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
app = Celery("bridgelink")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
app.conf.beat_schedule = {
    "activity-qc-escalations": {"task":"quality.tasks.escalate_inspections","schedule":60.0},
    "snag-overdue-escalations": {"task":"snags.tasks.escalate_overdue_snags","schedule":60.0},
    "helpdesk-sla-sweep": {"task":"helpdesk.tasks.helpdesk_sla_sweep","schedule":300.0},
    "vendor-document-expiry": {"task":"vendors.tasks.document_expiry_alerts","schedule":3600.0},
    "security-expiry-alerts": {"task":"projects.tasks.security_expiry_alerts","schedule":3600.0},
    "approval-reminders": {"task": "workflow.tasks.remind_overdue", "schedule": 60.0},
    "hr-dated-changes": {"task": "hr.tasks.apply_dated_hr_changes", "schedule": 3600.0},
    "hr-attendance-exceptions": {"task": "hr.tasks.close_attendance_exceptions", "schedule": 3600.0},
    "hr-insurance-expiry": {"task": "hr.tasks.flag_expired_insurance", "schedule": 21600.0},
    "hr-parking-expiry": {"task": "hr.tasks.expire_parking_allocations", "schedule": 21600.0},
    "policy-renewal-reminders": {"task": "assets.tasks.policy_renewal_reminders", "schedule": 21600.0},
    "work-task-automation": {"task": "worktasks.tasks.task_automation", "schedule": 1800.0},
    "iam-first-login-reminders": {"task": "iam.tasks.first_login_reminders", "schedule": 3600.0},
    "hr-work-report-reminders": {"task": "hr.tasks.work_report_reminders", "schedule": 3600.0},
    "hr-greetings": {"task": "hr.tasks.send_greetings", "schedule": 3600.0},
    "hr-offer-lapse": {"task": "hr.tasks.lapse_unanswered_offers", "schedule": 3600.0},
    "accounting-ledger-sync": {"task": "accounting.tasks.sync_ledger", "schedule": 900.0},
    "dispatch-outbox": {"task": "core.tasks.dispatch_outbox", "schedule": 10.0},
    "meeting-reminders": {"task": "meetings.tasks.meeting_reminders", "schedule": 60.0},
    "notify-sweep": {"task": "notify.tasks.notify_sweep", "schedule": 300.0},
    "compliance-reminders": {"task": "accounting.tasks.compliance_reminders", "schedule": 21600.0},
    "dlp-alerts": {"task": "projects.tasks.dlp_alerts", "schedule": 21600.0},
}
