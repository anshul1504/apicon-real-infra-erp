"""Idempotent synthetic seed (D-07 default). Run: python manage.py seed_demo"""
import os
import secrets
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import LegalEntity, Organisation, Project, Site
from iam.catalogue import ROLES
from iam.models import Role, RoleAssignment, RoleGrant, User
from masters.models import Bin, Item, ItemCategory, Uom, Warehouse
from projects.models import WbsNode
from qr.models import QrActionRoute, QrAlias
from workflow.models import ApprovalStage, ApprovalTemplate

# Local demo default only — production seeding requires DEMO_PASSWORD (see handle()).
PASSWORD = os.environ.get("DEMO_PASSWORD") or "Demo@123"
SUPERADMIN_EMAIL = "noreply@apicon.in"
SUPERADMIN_PASSWORD = os.environ.get("SUPERADMIN_PASSWORD", "")  # never committed; random if unset

QR_ROUTES = [
    # key, label, label_hi, icon, web, android, resource, action, sort
    ("mr_new", "Material Request", "सामग्री मांग", "cart", "/procurement/material-requests/new", "mr/new",
     "material_request", "create_draft", 10),
    ("mr_list", "My Requests", "मेरी मांगें", "list", "/procurement/material-requests", "mr/list",
     "material_request", "create_draft", 20),
    ("approvals", "Approvals Inbox", "अनुमोदन", "check", "/inbox", "approvals", "material_request", "approve", 5),
    ("stock_mr", "Requests to Fulfil", "पूर्ति हेतु मांगें", "box", "/procurement/material-requests?status=approved",
     "mr/fulfil", "material_request", "reserve", 30),
    ("admin_qr", "QR & Users Admin", "प्रशासन", "settings", "/settings/qr", "", "qr_alias", "administer", 90),
]


class Command(BaseCommand):
    help = "Seed demo organisation, roles, users, masters and QR"

    def add_arguments(self, parser):
        parser.add_argument("--no-demo-transactions", action="store_true",
                            help="Skip demo material requests (used by the test suite)")

    @transaction.atomic
    def handle(self, *args, **opts):
        from procurement.models import ReservationHistoryEpoch
        ReservationHistoryEpoch.objects.get_or_create(pk=1)
        from django.conf import settings
        from django.core.management.base import CommandError
        if not settings.DEBUG and not os.environ.get("DEMO_PASSWORD"):
            raise CommandError("Set DEMO_PASSWORD (and SUPERADMIN_PASSWORD) before seeding a non-debug environment.")
        org, _ = Organisation.objects.get_or_create(code="APICON", defaults={"name": "Apicon Real Infra", "website": "https://apicon.in", "company_profile_url": "https://apicon.in/media/company_profiles/apicon-final.pdf"})
        e1, _ = LegalEntity.objects.get_or_create(org=org, code="APC", defaults={"name": "Apicon Constructions Pvt Ltd"})
        e2, _ = LegalEntity.objects.get_or_create(org=org, code="APR", defaults={"name": "Apicon Realty LLP"})
        for e in (e1, e2):  # PO bill-to / GST place of supply need an address (demo values; editable in Settings)
            if not e.state:
                e.city, e.state, e.pincode = "Mumbai", "Maharashtra", "400051"
                e.address = e.address or "Apicon House, Bandra-Kurla Complex"
                e.save(update_fields=["city", "state", "pincode", "address"])

        def proj(entity, code, name, client):
            # Lifecycle status is owned by PL-01 (activate / close); never reopen a closed project on re-seed.
            p, _ = Project.objects.update_or_create(entity=entity, code=code, defaults={
                "org": org, "name": name, "client_name": client}, create_defaults={
                "org": org, "name": name, "client_name": client, "status": "active"})
            return p

        # Apicon is primarily a bridge-construction company: demo projects are bridges / viaducts / ROBs
        pa = proj(e1, "SKY", "Skyway Cable-Stayed Bridge", "State Public Works Department")
        pb = proj(e1, "MET", "Metro Viaduct Package 4", "City Metro Rail Corp")
        pc = proj(e2, "GRN", "Ghat Road Rail Over Bridge", "National Highways Authority")
        sites = {}
        for p, codes in [(pa, [("S1", "Foundations & piers"), ("S2", "Superstructure & deck")]),
                         (pb, [("DEPOT", "Casting yard")]), (pc, [("PH1", "Approaches & RE wall")])]:
            for c, n in codes:
                sites[(p.code, c)], _ = Site.objects.update_or_create(project=p, code=c, defaults={"name": n})

        # Roles & grants
        for code, (name, priv, ext, desc, grants) in ROLES.items():
            role, _ = Role.objects.update_or_create(code=code, defaults={
                "name": name, "is_privileged": priv, "is_external": ext, "description": desc})
            for resource, (scope, actions) in grants.items():
                for a in actions:
                    RoleGrant.objects.update_or_create(role=role, resource=resource, action=a, defaults={"scope": scope})

        # SUPER_ADMIN = union of every grant + every QR action (rebuilt each run so new modules are covered)
        pairs = set(RoleGrant.objects.exclude(role_id="SUPER_ADMIN").values_list("resource", "action"))
        pairs |= {(r[6], r[7]) for r in QR_ROUTES}
        for resource, a in pairs:
            RoleGrant.objects.update_or_create(role_id="SUPER_ADMIN", resource=resource, action=a,
                                               defaults={"scope": "entity"})

        # Masters
        uoms = {}
        for c, n in [("NOS", "Numbers"), ("BAG", "Bag (50 kg)"), ("KG", "Kilogram"), ("MT", "Metric tonne"),
                     ("CUM", "Cubic metre"), ("SQM", "Square metre"), ("LTR", "Litre"), ("RMT", "Running metre")]:
            uoms[c], _ = Uom.objects.get_or_create(org=org, code=c, defaults={"name": n})
        cats = {}
        for c, n in [("CEM", "Cement & Binders"), ("STL", "Steel"), ("AGG", "Aggregates"), ("ELE", "Electrical"),
                     ("FUEL", "Fuel & Lubricants"), ("BRG", "Bearings & Expansion Joints"), ("CHM", "Admixtures & Chemicals")]:
            cats[c], _ = ItemCategory.objects.get_or_create(org=org, code=c, defaults={"name": n})
        for code, name, cat, uom in [
            ("CEM-OPC53", "Cement OPC 53 Grade", "CEM", "BAG"), ("CEM-PPC", "Cement PPC", "CEM", "BAG"),
            ("STL-TMT12", "TMT Bar Fe500D 12mm", "STL", "MT"), ("STL-TMT16", "TMT Bar Fe500D 16mm", "STL", "MT"),
            ("AGG-20", "Coarse Aggregate 20mm", "AGG", "CUM"), ("AGG-SAND", "River Sand", "AGG", "CUM"),
            ("ELE-WIRE25", "FR Wire 2.5 sqmm", "ELE", "RMT"), ("FUEL-HSD", "High Speed Diesel", "FUEL", "LTR"),
            # bridge-specific
            ("STL-TMT25", "TMT Bar Fe500D 25mm", "STL", "MT"), ("STL-HTS127", "HT Strand 12.7mm (PSC)", "STL", "MT"),
            ("BRG-ELASTO", "Elastomeric Bearing 500x400", "BRG", "NOS"), ("BRG-POT", "POT-PTFE Bearing", "BRG", "NOS"),
            ("BRG-EJ-SS", "Strip Seal Expansion Joint", "BRG", "RMT"), ("CHM-SP", "Superplasticiser Admixture", "CHM", "LTR")]:
            Item.objects.get_or_create(org=org, code=code, defaults={"name": name, "category": cats[cat], "base_uom": uoms[uom]})
        for p in (pa, pb, pc):
            # Bridge WBS skeleton (project teams extend it per span / pier)
            root, _ = WbsNode.objects.update_or_create(project=p, code="1", defaults={"name": "Bridge Works"})
            for c, n in [("1.1", "Foundations — piles & pile caps"), ("1.2", "Substructure — piers & abutments"),
                         ("1.3", "Superstructure — girders & deck slab"), ("1.4", "Bearings & expansion joints"),
                         ("1.5", "Approaches, RE wall & finishing")]:
                WbsNode.objects.update_or_create(project=p, code=c, defaults={"name": n, "parent": root})
            Warehouse.objects.get_or_create(entity=p.entity, code=f"WH-{p.code}", defaults={
                "org": org, "project": p, "name": f"{p.name} Store"})

        # Approval template: MR → Project manager
        tpl, created = ApprovalTemplate.objects.get_or_create(org=org, doc_type="MR", version=1,
                                                              defaults={"name": "Material request approval"})
        if created:
            ApprovalStage.objects.create(template=tpl, sequence=1, name="Project manager approval",
                                         roles=["PROJECT_MANAGER"], sla_hours=24)

        # Indent (PR-02): buyer → procurement approver
        itpl, created = ApprovalTemplate.objects.get_or_create(org=org, doc_type="IND", version=1,
                                                               defaults={"name": "Indent approval"})
        if created:
            ApprovalStage.objects.create(template=itpl, sequence=1, name="Procurement approval",
                                         roles=["PROCUREMENT_APPROVER"], sla_hours=24)

        # Vendor onboarding (VN-01): compliance review by the procurement approver
        vtpl, created = ApprovalTemplate.objects.get_or_create(org=org, doc_type="VND", version=1,
                                                               defaults={"name": "Vendor onboarding review"})
        if created:
            ApprovalStage.objects.create(template=vtpl, sequence=1, name="Compliance review",
                                         roles=["PROCUREMENT_APPROVER"], sla_hours=48)

        # Award (PR-04): buyer → award approver (procurement approver)
        atpl, created = ApprovalTemplate.objects.get_or_create(org=org, doc_type="AWD", version=1,
                                                               defaults={"name": "Award approval"})
        if created:
            ApprovalStage.objects.create(template=atpl, sequence=1, name="Award approval",
                                         roles=["PROCUREMENT_APPROVER"], sla_hours=24)

        # Purchase order (PR-05): buyer → authorised signatory (procurement approver)
        ptpl, created = ApprovalTemplate.objects.get_or_create(org=org, doc_type="PO", version=1,
                                                               defaults={"name": "Purchase order signature"})
        if created:
            ApprovalStage.objects.create(template=ptpl, sequence=1, name="Authorised signatory",
                                         roles=["PROCUREMENT_APPROVER"], sla_hours=24)

        for dtype, name, role in [('WORK','Work library review','PROJECT_MANAGER'), ('SOR','Published rate schedule review','PROJECT_MANAGER'), ('BOQ','Client BOQ approval','PROJECT_MANAGER'), ('SEC','Security instrument verification','FINANCE_CHECKER'), ('SECCH','Security change confirmation','FINANCE_CHECKER'), ('TND','Tender bid authority','PROJECT_MANAGER'), ('LOA','Client agreement approval','PROJECT_MANAGER'), ('MBIL','Supplier invoice approval','FINANCE_CHECKER'), ('MBREV','Supplier invoice reversal','FINANCE_CHECKER'), ('GTP','Gate movement authority','STORE_CHECKER'), ('MTR','Origin transfer release','STORE_CHECKER'), ('TRC','Destination receipt check','STORE_CHECKER'), ('GRN','Receipt checker','STORE_CHECKER'), ('RQC','Raw material disposition','QA_LEAD'), ('SADJ','Stock opening / count','STORE_CHECKER'), ('SRET','Return inspection','STORE_CHECKER'), ('PRT','Supplier return approval','PROCUREMENT_APPROVER'), ('PCR','Vendor credit reconciliation','FINANCE_CHECKER'), ('MEST','Material estimate baseline approval','PROJECT_MANAGER'), ('FIS','Free-issue material schedule approval','PROJECT_MANAGER'), ('FIRC','Free-issue reconciliation approval','PROJECT_MANAGER'), ('PCW','Closed-project correction window','ORG_ADMIN'), ('WBSC','WBS structure revision','PROJECT_MANAGER'), ('SCH','Schedule baseline / revision approval','PROJECT_MANAGER'), ('DPR','Daily progress report review','PROJECT_MANAGER'), ('DRG','Drawing technical review','PROJECT_MANAGER'), ('EST','Estimate / budget baseline review','PROJECT_MANAGER'), ('BUD','Project budget approval','FINANCE_CHECKER'), ('CTR','Contract terms approval','PROJECT_MANAGER'), ('EOT','EOT claim approval','PROJECT_MANAGER'), ('ADV','Contract advance confirmation','FINANCE_CHECKER'), ('PVC','Price variation claim approval','PROJECT_MANAGER'), ('BBS','Bar bending schedule approval','PROJECT_MANAGER'), ('DLR','Daily labour deployment review','PROJECT_MANAGER'), ('MB','Measurement verification','MEASUREMENT_CHECKER'), ('WCC','Work completion certification','PROJECT_MANAGER'), ('WSW','Snag waiver approval','PROJECT_MANAGER')]:
            tpl, made = ApprovalTemplate.objects.get_or_create(org=org, doc_type=dtype, version=1, defaults={'name':name})
            if made:
                ApprovalStage.objects.create(template=tpl, sequence=1, name=name, roles=[role], sla_hours=24)
        tpl, made = ApprovalTemplate.objects.get_or_create(org=org, doc_type='CATT', version=1, defaults={'name':'Individual contractor attendance review'})
        if made:
            ApprovalStage.objects.create(template=tpl, sequence=1, name='Independent attendance review', action='approve_attendance', roles=['PROJECT_MANAGER','MEASUREMENT_CHECKER'], sla_hours=24)
        tpl,made=ApprovalTemplate.objects.get_or_create(org=org,doc_type='CB',version=1,defaults={'name':'Contractor bill approval'})
        if made:
            for seq,role in [(1,'BILLING_ENGINEER'),(2,'FINANCE_CHECKER')]:
                ApprovalStage.objects.create(template=tpl,sequence=seq,name='Engineer verification' if seq==1 else 'Finance approval',roles=[role],sla_hours=24)
        tpl,made=ApprovalTemplate.objects.get_or_create(org=org,doc_type='CBS',version=1,defaults={'name':'Settlement confirmation'})
        if made:ApprovalStage.objects.create(template=tpl,sequence=1,name='Independent finance confirmation',roles=['FINANCE_CHECKER'],sla_hours=24)
        for dtype in ['WO', 'WOV']:
            tpl, made = ApprovalTemplate.objects.get_or_create(org=org, doc_type=dtype, version=1, defaults={'name': 'Work order approval' if dtype == 'WO' else 'Scope / rate variation approval'})
            if made:
                for seq, role in [(1, 'PROJECT_MANAGER'), (2, 'FINANCE_CHECKER')]:
                    ApprovalStage.objects.create(template=tpl, sequence=seq, name='Technical review' if seq == 1 else 'Financial approval', roles=[role], sla_hours=24)
        tpl, made = ApprovalTemplate.objects.get_or_create(org=org, doc_type='TDC', version=1, defaults={'name':'Two-party transit reconciliation'})
        if made:
            for sequence, action, name in [(1,'approve_origin','Origin investigation'),(2,'approve_destination','Destination reconciliation')]:
                ApprovalStage.objects.create(template=tpl, sequence=sequence, name=name, action=action, roles=['STORE_CHECKER'], sla_hours=24)
        for wh in Warehouse.objects.filter(org=org):
            Bin.objects.get_or_create(warehouse=wh, code='RECEIVING')

        from vendors.integration import sync as sync_vendor_governance
        sync_vendor_governance()
        from django.core.management import call_command
        call_command("sync_quality_access",verbosity=0)
        call_command("sync_sales_access",verbosity=0)
        call_command("sync_labour_access",verbosity=0)
        call_command("sync_asset_access",verbosity=0)
        call_command("sync_plant_access",verbosity=0)
        call_command("sync_hr_access",verbosity=0)
        call_command("sync_accounting_access",verbosity=0)
        call_command("sync_helpdesk_access",verbosity=0)
        call_command("sync_autofill_access",verbosity=0)
        call_command("sync_reports_access",verbosity=0)

        # QR
        qr, _ = QrAlias.objects.get_or_create(org=org, label="Apicon company QR", defaults={"code": "APICON-MAIN"})
        for key, label, hi, icon, web, android, res, act, sort in QR_ROUTES:
            QrActionRoute.objects.update_or_create(key=key, defaults=dict(
                label=label, label_hi=hi, icon=icon, web_route=web, android_route=android, resource=res,
                action=act, sort=sort))

        # Users
        def user(username, first, last, *, superuser=False):
            u, made = User.objects.get_or_create(username=username, defaults={
                "first_name": first, "last_name": last, "org": org, "email": f"{username}@apicon.demo",
                "is_staff": superuser, "is_superuser": superuser})
            if made:
                u.set_password(PASSWORD)
                u.save()
            elif not u.email or u.email.endswith("@demo.local") and username != "superadmin":
                u.email = f"{username}@apicon.demo"
                u.save(update_fields=["email"])
            return u

        def assign(u, role, entity, projects=(), all_projects=False, ceiling=None):
            a, made = RoleAssignment.objects.get_or_create(user=u, role_id=role, entity=entity, defaults={
                "org": org, "all_projects": all_projects, "amount_ceiling": ceiling})
            if made and projects:
                a.projects.set(projects)

        sa = user("superadmin", "Super", "Admin", superuser=True)
        if sa.email != SUPERADMIN_EMAIL:
            User.objects.filter(email__iexact=SUPERADMIN_EMAIL).exclude(pk=sa.pk).update(email="")
            sa.email = SUPERADMIN_EMAIL
            sa.save(update_fields=["email"])
        if not sa.has_usable_password() or (SUPERADMIN_PASSWORD and not sa.last_login and not sa.check_password(SUPERADMIN_PASSWORD)):
            pw = SUPERADMIN_PASSWORD or secrets.token_urlsafe(12)
            sa.set_password(pw)
            sa.save(update_fields=["password"])
            if not SUPERADMIN_PASSWORD:
                self.stdout.write(self.style.WARNING(f"Generated superadmin password (shown once): {pw}"))
        assign(sa, "SUPER_ADMIN", e1, all_projects=True)
        assign(sa, "SUPER_ADMIN", e2, all_projects=True)

        admin = user("admin", "Org", "Admin", superuser=True)
        assign(admin, "ORG_ADMIN", e1, all_projects=True)
        assign(admin, "ORG_ADMIN", e2, all_projects=True)
        assign(user("pm.sky", "Rahul", "Sharma"), "PROJECT_MANAGER", e1, [pa], ceiling=Decimal("5000000"))
        assign(user("pm.met", "Neha", "Verma"), "PROJECT_MANAGER", e1, [pb])
        assign(user("eng.sky", "Amit", "Patil"), "SITE_ENGINEER", e1, [pa])
        assign(user("planner.sky", "Deepa", "Joshi"), "PMO_PLANNER", e1, [pa])
        assign(user("billing.sky", "Billing", "Engineer"), "BILLING_ENGINEER", e1, [pa])
        assign(user("measurement.sky", "Measurement", "Checker"), "MEASUREMENT_CHECKER", e1, [pa])
        assign(user("labour.sky", "Labour", "Supervisor"), "LABOUR_SUPERVISOR", e1, [pa])
        assign(user("contracts.sky", "Contracts", "Skyway"), "CONTRACTS_MAKER", e1, [pa])
        assign(user("eng.met", "Sunil", "Yadav"), "SITE_ENGINEER", e1, [pb])
        for username, role in [('gate.sky','GATE_OPERATOR'),('checker.sky','STORE_CHECKER'),('qa.sky','QA_INSPECTOR'),('qa.lead','QA_LEAD')]:
            assign(user(username, username.split('.')[0].title(), 'Skyway'),role,e1,[pa])
        assign(user("gate.met", "Metro", "Security"), "GATE_OPERATOR", e1, [pb])
        assign(user("store.met", "Metro", "Store"), "STORE_KEEPER", e1, [pb])
        assign(user("checker.met", "Metro", "Checker"), "STORE_CHECKER", e1, [pb])
        assign(user("store.sky", "Vikas", "Kumar"), "STORE_KEEPER", e1, [pa])
        assign(user("buyer", "Pooja", "Mehta"), "PROCUREMENT_BUYER", e1, all_projects=True)
        assign(user("vendor.admin", "Ritu", "Desai"), "VENDOR_ADMIN", e1, all_projects=True)
        assign(user("proc.approver", "Manoj", "Iyer"), "PROCUREMENT_APPROVER", e1, all_projects=True)
        assign(user("finance.checker", "Finance", "Checker"), "FINANCE_CHECKER", e1, all_projects=True)
        assign(user("accounts", "Sneha", "Kulkarni"), "AP_AR_MAKER", e1, all_projects=True)
        assign(user("accountant", "Rajesh", "Iyer"), "ACCOUNTANT", e1, all_projects=True)
        assign(user("payroll", "Payroll", "Maker"), "PAYROLL_MAKER", e1, all_projects=True)
        assign(user("rate.checker", "Labour", "Rate Checker"), "LABOUR_RATE_CHECKER", e1, all_projects=True)
        assign(user("hr.admin", "HR", "Admin"), "HR_ADMIN", e1, all_projects=True)
        assign(user("asset.sky", "Asset", "Custodian"), "ASSET_CUSTODIAN", e1, [pa])
        assign(user("maint.checker", "Maintenance", "Checker"), "MAINTENANCE_CHECKER", e1, all_projects=True)
        assign(user("plant.sky", "Plant", "Dispatcher"), "PLANT_DISPATCHER", e1, [pa])
        assign(user("operator.sky", "Machine", "Operator"), "MACHINE_OPERATOR", e1, [pa])
        assign(user("hr.head", "Kavita", "Menon"), "HR_ADMIN", e1, all_projects=True)
        assign(user("line.sky", "Suresh", "Nair"), "LINE_MANAGER", e1, [pa])
        assign(user("line.met", "Farhan", "Ali"), "LINE_MANAGER", e1, [pb])
        assign(user("payroll.checker", "Payroll", "Checker"), "PAYROLL_CHECKER", e1, all_projects=True)
        assign(user("benefits", "Benefits", "Admin"), "BENEFITS_ADMIN", e1, all_projects=True)
        assign(user("redev.sky", "Rehab", "Officer"), "REDEVELOPMENT_OFFICER", e1, [pa])
        assign(user("parking", "Parking", "Operator"), "PARKING_OPERATOR", e1, all_projects=True)
        user("emp.sky", "Ravi", "Kumar")  # login only — HR activation grants employee self-service
        assign(user("mgmt", "Anil", "Kapoor"), "MANAGEMENT_VIEWER", e1, all_projects=True)
        assign(user("auditor", "Kiran", "Rao"), "AUDITOR", e1, all_projects=True)
        assign(user("it.support", "Imran", "Shaikh"), "IT_SUPPORT", e1, all_projects=True)  # ⭐ IT helpdesk desk
        assign(user("it.lead", "Leena", "Thomas"), "IT_SUPPORT", e1, all_projects=True)

        self._demo_vendors(e1)
        # External vendor principals (VN-01 binding): each portal login is tied to one approved legal vendor
        from vendors.models import Vendor
        for uname, first, last, vname in [("vendor.ganesh", "Prakash", "Jain", "Shree Ganesh Steel Traders"),
                                          ("vendor.western", "Hitesh", "Patel", "Western Crane & Launcher Hire")]:
            ven = Vendor.objects.filter(org=org, legal_name=vname).first()
            if ven:
                vu = user(uname, first, last)
                if vu.party_type != "vendor" or vu.party_id != ven.pk:
                    vu.party_type, vu.party_id = "vendor", ven.pk
                    vu.save(update_fields=["party_type", "party_id"])
                assign(vu, "VENDOR_EXTERNAL", e1)
        if not opts.get("no_demo_transactions"):
            self._demo_requests()
        self.stdout.write(self.style.SUCCESS(f"Seeded. Company QR: {qr.url()}"))

    def _demo_vendors(self, entity):
        """A few bridge-industry vendors in different lifecycle states (only on an empty vendor book)."""
        from masters.models import ItemCategory
        from vendors import services as vs
        from vendors.models import Vendor
        if Vendor.objects.filter(org_id=entity.org_id).exists():
            return
        admin = User.objects.get(username="vendor.admin")
        approver = User.objects.get(username="proc.approver")
        cat = {c.code: c for c in ItemCategory.objects.filter(org_id=entity.org_id)}
        rows = [
            ("Shree Ganesh Steel Traders", "supplier", "AAKFS1234K", "27AAKFS1234K1Z3", ["STL"], "TMT bars, HT strands", "Pune", "Maharashtra", "411019", "Prakash Jain", "9822012345", "approve"),
            ("Konkan Piling Works Pvt Ltd", "contractor", "AACCK5678L", "27AACCK5678L1ZQ", [], "Bored cast-in-situ piling, pile load tests", "Ratnagiri", "Maharashtra", "415612", "Sameer Kadam", "9890154321", "approve"),
            ("Western Crane & Launcher Hire", "equipment", "AAEFW2468M", "24AAEFW2468M1Z9", [], "Crawler cranes, launching gantry hire", "Vadodara", "Gujarat", "390010", "Hitesh Patel", "9825098250", "approve"),
            ("Deccan Bearings & Joints", "supplier", "AAGFD1357N", "36AAGFD1357N1ZB", ["BRG"], "POT-PTFE bearings, strip seal joints", "Hyderabad", "Telangana", "500037", "Ravi Teja", "9849011122", "block"),
            ("Sahyadri Roadlines", "transporter", "ABHPS9876P", "", [], "Trailer transport for girders", "Satara", "Maharashtra", "415001", "Dattatray More", "9765012345", "submit"),
            ("Mahalaxmi Ready Mix Concrete", "supplier", "AAJFM4321Q", "27AAJFM4321Q1ZK", ["CEM", "AGG", "CHM"], "RMC M40/M50, admixtures", "Nashik", "Maharashtra", "422007", "Vaibhav Shinde", "9922033344", "draft"),
        ]
        for name, vtype, pan, gstin, cats, services_, city, state, pin, cname, phone, end in rows:
            v = vs.create(admin, entity=entity, data={
                "legal_name": name, "vendor_type": vtype, "pan": pan, "gstin": gstin, "services": services_,
                "city": city, "state": state, "pincode": pin, "address": f"{city} industrial area",
                "bank_account_name": name, "bank_account_no": f"50100{pin}{len(name):04d}", "bank_ifsc": "HDFC0001234",
                "bank_name": "HDFC Bank", "categories": [cat[c] for c in cats if c in cat],
                "contacts": [{"name": cname, "designation": "Proprietor", "phone": phone,
                              "email": f"{cname.split()[0].lower()}@example.com", "is_primary": True}]})
            if end == "draft":
                continue
            v = vs.transition(admin, v, "submit", v.version)
            if end in ("approve", "block"):
                v = vs.transition(approver, v, "approve", v.version)
            if end == "block":
                vs.transition(approver, v, "block", v.version, note="Repeated late delivery of bearings on SKY pier P2")

    def _demo_requests(self):
        """Approved bridge material requests on SKY so the buyer queue (PR-02) is not empty (only on a fresh book)."""
        from datetime import timedelta
        from decimal import Decimal
        from django.utils import timezone
        from core.models import Project
        from masters.models import Item
        from procurement import services as ps
        from procurement.models import MaterialRequest
        from projects.models import WbsNode
        sky = Project.objects.get(code="SKY")
        if MaterialRequest.objects.filter(project=sky).exists():
            return
        eng, pm = User.objects.get(username="eng.sky"), User.objects.get(username="pm.sky")
        sites = list(sky.sites.order_by("code"))
        wbs = {w.code: w for w in WbsNode.objects.filter(project=sky)}
        item = {i.code: i for i in Item.objects.filter(org_id=sky.org_id)}
        plans = [
            (sites[0], 5, "Pier P3 pile cap pour", [("STL-TMT25", "18", "1.1"), ("CEM-OPC53", "600", "1.1"), ("AGG-20", "90", "1.1")]),
            (sites[0], 9, "Pier P4 shaft lift 2", [("STL-TMT25", "12", "1.2"), ("CEM-OPC53", "350", "1.2")]),
            (sites[-1], 14, "Span 2 deck slab", [("STL-HTS127", "6", "1.3"), ("CHM-SP", "400", "1.3")]),
        ]
        for site, days, purpose, lines in plans:
            mr = ps.create(eng, project=sky, site=site, need_by=timezone.localdate() + timedelta(days=days), purpose=purpose,
                           lines=[{"item": item[c], "uom": item[c].base_uom, "wbs": wbs[w], "qty": Decimal(q)} for c, q, w in lines])
            mr = ps.transition(eng, mr, "submit", mr.version)
            ps.transition(pm, mr, "approve", mr.version)
