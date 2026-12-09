"""Sync delivered contracts grants/templates without resetting accounts or demo transactions."""
from django.core.management.base import BaseCommand
from django.db import transaction
from core.models import Organisation
from iam.catalogue import ROLES
from iam.models import RoleGrant
from workflow.models import ApprovalTemplate, ApprovalStage

RESOURCES={'work_order','wo_variation','labour_report','measurement','contract_attendance','completion_certificate','wo_snag','wo_snag_waiver','contract_document','contractor_bill','contractor_settlement','contract_finance','cash_flow','cost_to_complete','contract_schedule','contracts_mis'}


class Command(BaseCommand):
    help='Sync Work & Contractors permissions and missing workflow templates only; existing users and configured routes are retained.'

    @transaction.atomic
    def handle(self,*args,**options):
        for code,(_,_,_,_,grants) in ROLES.items():
            for resource,(scope,actions) in grants.items():
                if resource not in RESOURCES:continue
                for action in actions:
                    RoleGrant.objects.update_or_create(role_id=code,resource=resource,action=action,defaults={'scope':scope})
        for res,act in RoleGrant.objects.filter(resource__in=RESOURCES).exclude(role_id='SUPER_ADMIN').values_list('resource','action').distinct():
            RoleGrant.objects.update_or_create(role_id='SUPER_ADMIN',resource=res,action=act,defaults={'scope':'entity'})
        templates={'CB':[(1,'Engineer bill verification',['BILLING_ENGINEER'],'approve'),(2,'Finance bill approval',['FINANCE_CHECKER'],'approve')],
                   'CBS':[(1,'Settlement confirmation',['FINANCE_CHECKER'],'approve')],
                   'WCC':[(1,'Work completion certification',['PROJECT_MANAGER'],'approve')],
                   'WSW':[(1,'Snag waiver approval',['PROJECT_MANAGER'],'approve')],
                   'WO':[(1,'Technical review',['PROJECT_MANAGER'],'approve'),(2,'Financial approval',['FINANCE_CHECKER'],'approve')],
                   'WOV':[(1,'Technical review',['PROJECT_MANAGER'],'approve'),(2,'Financial approval',['FINANCE_CHECKER'],'approve')],
                   'DLR':[(1,'Daily labour deployment review',['PROJECT_MANAGER'],'approve')],
                   'MB':[(1,'Measurement verification',['MEASUREMENT_CHECKER'],'approve')],
                   'CATT':[(1,'Independent attendance review',['PROJECT_MANAGER','MEASUREMENT_CHECKER'],'approve_attendance')]}
        for org in Organisation.objects.all():
            for dtype,stages in templates.items():
                # Never replace a versioned, locally configured approval route.
                if ApprovalTemplate.objects.filter(org=org,doc_type=dtype).exists():continue
                tpl=ApprovalTemplate.objects.create(org=org,doc_type=dtype,version=1,name=stages[0][1])
                for seq,name,roles,action in stages:
                    ApprovalStage.objects.create(template=tpl,sequence=seq,name=name,roles=roles,action=action,sla_hours=24)
        self.stdout.write(self.style.SUCCESS('Contracts grants and missing templates synced; users, passwords and transactions unchanged.'))
