"""VN-01 vendor onboarding: validation, dedupe, approval, block/unblock and checked bank changes."""
import re

from django.db import transaction
from django.db.models import Q

from core.services import DomainError, Forbidden, audit, bump, check_version, emit, next_document_no
from workflow import engine

from .models import Vendor, VendorContact

S = Vendor.Status
EDITABLE = (S.DRAFT, S.RETURNED)
BANK_FIELDS = ("bank_account_name", "bank_account_no", "bank_ifsc", "bank_name")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCT_RE = re.compile(r"^[0-9]{9,18}$")


def _norm(data):
    for f in ("pan", "gstin", "bank_ifsc"):
        if f in data and data[f] is not None:
            data[f] = data[f].strip().upper()
    if data.get("bank_account_no") is not None:
        data["bank_account_no"] = re.sub(r"\s+", "", data["bank_account_no"])
    return data


def validate(data, *, final=False):
    """Field rules. `final=True` adds the completeness checks required before review."""
    errs = {}
    pan, gstin = data.get("pan") or "", data.get("gstin") or ""
    if pan and not PAN_RE.match(pan):
        errs["pan"] = ["PAN must look like ABCDE1234F"]
    if gstin and not GSTIN_RE.match(gstin):
        errs["gstin"] = ["GSTIN must be 15 characters, e.g. 27ABCDE1234F1Z5"]
    if pan and gstin and GSTIN_RE.match(gstin) and gstin[2:12] != pan:
        errs["gstin"] = ["GSTIN does not contain this PAN (characters 3–12)"]
    if data.get("pincode") and not re.match(r"^[1-9][0-9]{5}$", data["pincode"]):
        errs["pincode"] = ["Enter a 6-digit PIN code"]
    if data.get("bank_ifsc") and not IFSC_RE.match(data["bank_ifsc"]):
        errs["bankIfsc"] = ["IFSC must look like SBIN0001234"]
    if data.get("bank_account_no") and not ACCT_RE.match(data["bank_account_no"]):
        errs["bankAccountNo"] = ["Account number must be 9–18 digits"]
    if final:
        if not pan and not gstin:
            errs["pan"] = ["PAN or GSTIN is required before review"]
        if not data.get("contacts_count"):
            errs["contacts"] = ["Add at least one contact before review"]
    if errs:
        raise DomainError("Please correct the highlighted fields", field_errors=errs)


def duplicates(org_id, *, pan="", gstin="", name="", exclude=None):
    """Hard duplicates share PAN/GSTIN (blocked); soft duplicates share a normalised legal name (warning)."""
    qs = Vendor.objects.filter(org_id=org_id).exclude(status=S.REJECTED)
    if exclude:
        qs = qs.exclude(pk=exclude)
    hard = Q(pk__in=[])
    if pan:
        hard |= Q(pan=pan)
    if gstin:
        hard |= Q(gstin=gstin)
    key = re.sub(r"[^a-z0-9]", "", re.sub(r"\b(pvt|private|ltd|limited|llp|co|company|and|the)\b", "", (name or "").lower()))
    soft = [v for v in qs.only("id", "legal_name", "document_no", "status")
            if key and re.sub(r"[^a-z0-9]", "", re.sub(r"\b(pvt|private|ltd|limited|llp|co|company|and|the)\b", "", v.legal_name.lower())) == key]
    return list(qs.filter(hard)), soft


def _guard_duplicates(org_id, data, exclude=None):
    hard, _ = duplicates(org_id, pan=data.get("pan") or "", gstin=data.get("gstin") or "", exclude=exclude)
    if hard:
        v = hard[0]
        raise DomainError(f"A vendor with this PAN/GSTIN already exists: {v.legal_name} ({v.document_no or 'draft'})",
                          code="DUPLICATE_VENDOR", status=409, field_errors={"pan": ["duplicate"], "gstin": ["duplicate"]})


def _contacts(vendor, contacts):
    if contacts is None:
        return
    vendor.contacts.all().delete()
    primary_seen = False
    for c in contacts:
        is_primary = bool(c.get("is_primary")) and not primary_seen
        primary_seen |= is_primary
        VendorContact.objects.create(vendor=vendor, is_primary=is_primary, **{k: v for k, v in c.items() if k != "is_primary"})
    if contacts and not primary_seen:
        first = vendor.contacts.order_by("name").first()
        first.is_primary = True
        first.save(update_fields=["is_primary"])


@transaction.atomic
def create(user, *, entity, data):
    data = _norm(dict(data))
    contacts, categories = data.pop("contacts", []), data.pop("categories", None)
    validate(data)
    _guard_duplicates(entity.org_id, data)
    v = Vendor.objects.create(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, **data)
    if categories is not None:
        v.categories.set(categories)
    _contacts(v, contacts)
    audit("vendor.create", v, actor=user)
    return v


@transaction.atomic
def update(user, vendor, expected_version, data):
    v = Vendor.objects.select_for_update().get(pk=vendor.pk)
    check_version(v, expected_version)
    data = _norm(dict(data))
    contacts, categories = data.pop("contacts", None), data.pop("categories", None)
    bank = {f: data.pop(f) for f in BANK_FIELDS if f in data}
    if v.status in (S.IN_REVIEW, S.REJECTED):
        raise DomainError("This vendor cannot be edited in its current status", code="NOT_EDITABLE", status=409)
    if v.status in (S.ACTIVE, S.BLOCKED):
        # identity is frozen once approved; contacts/address/categories may change; bank goes to checker
        frozen = {"legal_name", "vendor_type", "pan", "gstin"} & {k for k, val in data.items() if getattr(v, k) != val}
        if frozen:
            raise DomainError("Legal identity of an approved vendor cannot be changed", code="IDENTITY_LOCKED",
                              field_errors={k: ["locked after approval"] for k in frozen})
    validate({**data, **bank})
    _guard_duplicates(v.org_id, {"pan": data.get("pan", v.pan), "gstin": data.get("gstin", v.gstin)}, exclude=v.pk)
    for k, val in data.items():
        setattr(v, k, val)
    changed_bank = {k: val for k, val in bank.items() if getattr(v, k) != val}
    if changed_bank and v.status in (S.ACTIVE, S.BLOCKED):
        v.pending_bank = {f: bank.get(f, getattr(v, f)) for f in BANK_FIELDS}
        v.pending_bank_by = user
        audit("vendor.bank_change_requested", v, actor=user)
    else:
        for k, val in bank.items():
            setattr(v, k, val)
    v.save()
    if categories is not None:
        v.categories.set(categories)
    _contacts(v, contacts)
    bump(v, user)
    audit("vendor.update", v, actor=user)
    return v


@transaction.atomic
def transition(user, vendor, action, expected_version, note="", authz=None):
    v = Vendor.objects.select_for_update().get(pk=vendor.pk)
    check_version(v, expected_version)
    note = (note or "").strip()
    if action == "submit":
        if v.status not in EDITABLE:
            raise DomainError("Cannot submit from this status", code="INVALID_TRANSITION", status=409)
        validate({"pan": v.pan, "gstin": v.gstin, "contacts_count": v.contacts.count()}, final=True)
        _guard_duplicates(v.org_id, {"pan": v.pan, "gstin": v.gstin}, exclude=v.pk)
        if not v.document_no:
            v.document_no = next_document_no(v.entity, v.DOC_TYPE)
        engine.submit(v, user)
        v.status = S.IN_REVIEW
    elif action in ("approve", "return", "reject"):
        if v.status != S.IN_REVIEW:
            raise DomainError("Vendor is not in review", code="INVALID_TRANSITION", status=409)
        outcome = engine.decide(v, user, action, note, authz=authz)
        if outcome == "approved":
            v.status = S.ACTIVE
            emit("vendor.activated", f"vendor:{v.pk}:active:{v.version}", {"id": str(v.pk)})
        elif outcome in ("returned", "rejected"):
            v.status = outcome
    elif action == "block":
        if v.status != S.ACTIVE:
            raise DomainError("Only active vendors can be blocked", code="INVALID_TRANSITION", status=409)
        if not note:
            raise DomainError("A reason is required", field_errors={"note": ["required"]})
        v.status, v.block_reason = S.BLOCKED, note[:300]
    elif action == "unblock":
        if v.status != S.BLOCKED:
            raise DomainError("Vendor is not blocked", code="INVALID_TRANSITION", status=409)
        if not note:
            raise DomainError("A reason is required", field_errors={"note": ["required"]})
        v.status, v.block_reason = S.ACTIVE, ""
    elif action in ("approve_bank", "reject_bank"):
        if not v.pending_bank:
            raise DomainError("No bank change is pending", code="INVALID_TRANSITION", status=409)
        if v.pending_bank_by_id == user.pk:
            raise Forbidden("You cannot review your own bank change", code="SELF_APPROVAL")
        if action == "reject_bank" and not note:
            raise DomainError("A reason is required", field_errors={"note": ["required"]})
        if action == "approve_bank":
            for f in BANK_FIELDS:
                setattr(v, f, v.pending_bank.get(f, ""))
        v.pending_bank, v.pending_bank_by = None, None
    else:
        raise DomainError(f"Unknown action {action}", code="INVALID_TRANSITION")
    v.save()
    bump(v, user)
    if action not in ("approve", "return", "reject"):
        audit(f"vendor.{action}", v, actor=user, reason=note)
    return v


def permitted_transitions(user, v, authz):
    out = []
    if v.status in EDITABLE and authz.can(v.RESOURCE, "submit", v).allowed:
        out.append("submit")
    if v.status == S.IN_REVIEW and engine.eligible_task(v, user, authz)[0]:
        out += ["approve", "return", "reject"]
    if v.status == S.ACTIVE and authz.can(v.RESOURCE, "block", v).allowed:
        out.append("block")
    if v.status == S.BLOCKED and authz.can(v.RESOURCE, "block", v).allowed:
        out.append("unblock")
    if v.pending_bank and v.pending_bank_by_id != user.pk and authz.can(v.RESOURCE, "approve_bank", v).allowed:
        out += ["approve_bank", "reject_bank"]
    return out


@transaction.atomic
def quick_add(user, *, entity, name, vendor_type=Vendor.Type.SUPPLIER, city="", phone="", email="", gstin="",
              contact="", categories=None):
    """Buyer adds a vendor while making an RFQ / PO: active at once so it can be invited; KYC (PAN, bank) is
    completed later by the vendor team, who get a notice. Same name or GSTIN returns / blocks the existing one."""
    name = (name or "").strip()
    if not name:
        raise DomainError("Vendor name is required", field_errors={"name": ["required"]})
    gstin = (gstin or "").strip().upper()
    data = {"legal_name": name[:200], "vendor_type": vendor_type, "city": (city or "").strip()[:80], "gstin": gstin}
    if gstin and GSTIN_RE.match(gstin):
        data["pan"] = gstin[2:12]
    validate(data)
    hard, soft = duplicates(entity.org_id, pan=data.get("pan", ""), gstin=gstin, name=name)
    for v in hard + soft:
        if v.status == S.ACTIVE:
            return v
        raise DomainError(f"{v.legal_name} already exists ({v.get_status_display()}) — approve it in Vendors",
                          code="DUPLICATE_VENDOR", status=409)
    v = Vendor.objects.create(org_id=entity.org_id, entity=entity, created_by=user, updated_by=user, status=S.ACTIVE,
                              document_no=next_document_no(entity, Vendor.DOC_TYPE), **data)
    if categories:
        v.categories.set(categories)
    if contact or phone or email:
        VendorContact.objects.create(vendor=v, is_primary=True, name=(contact or name)[:120], phone=(phone or "")[:15],
                                     email=(email or "")[:254])
    audit("vendor.quick_add", v, actor=user, reason="Added from RFQ / PO — KYC pending")
    try:
        from iam.models import RoleAssignment, User
        from notify.services import _add
        ids = set(RoleAssignment.objects.filter(RoleAssignment.active_q(), role_id__in=["VENDOR_ADMIN", "PROCUREMENT_APPROVER"])
                  .values_list("user_id", flat=True)) - {user.pk}
        for u in User.objects.filter(pk__in=ids, is_active=True, party_id__isnull=True):
            _add(u, f"vendorquick:{v.pk}:{u.pk}", "task", f"New vendor {v.legal_name} added by {user.get_full_name() or user.username}"[:200],
                 "Added while sourcing — complete PAN, GST and bank details", f"/vendors/list/{v.pk}")
    except Exception:  # notice is best effort
        pass
    return v
