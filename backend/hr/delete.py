"""⭐ HR deletes an employee record completely (wrong entry, duplicate, test / imported data).
Blocked once salary has been paid through a posted payroll — statutory wage records (PF / ESI / TDS) must stay; use Offboard instead."""
from django.db import transaction
from django.db.models import ProtectedError, Q

from core.services import DomainError, audit
from . import access as acc
from .models import Employee

# children first; each is deleted for the employee chain before the employee rows
ORDER = ['LoanRevision', 'EmployeeLoan', 'PayrollAdjustment', 'PayrollLine', 'Punch', 'Regularization', 'AttendanceDay', 'LeaveRequest', 'LeaveLedger',
         'OvertimeClaim', 'ExpenseClaim', 'InsuranceEnrollment', 'Evaluation', 'ParkingAllocation', 'EmployeeDocument', 'Transfer', 'Separation',
         'EmployeeChange', 'EmployeeShift', 'EmployeeAssignment', 'TaxDeclaration']


def _chain(e):
    """All revisions of this person (older ones it supersedes and newer ones superseding it)."""
    ids, todo = set(), [e.pk]
    while todo:
        x = todo.pop()
        if x in ids: continue
        ids.add(x)
        up = Employee.objects.filter(pk=x).values_list('supersedes_id', flat=True).first()
        if up: todo.append(up)
        todo += list(Employee.objects.filter(supersedes_id=x).values_list('pk', flat=True))
    return ids


def blockers(e):
    from django.apps import apps
    ids = _chain(e)
    PL = apps.get_model('hr', 'PayrollLine')
    if PL.objects.filter(employee_id__in=ids, run__status__in=['approved', 'posted', 'published']).exists():
        return 'Salary already paid through a posted payroll — statutory records must stay. Use Offboard instead.'
    return ''


@transaction.atomic
def delete(user, authz, e, reason):
    from django.apps import apps
    acc.need(authz, e, 'delete')
    if not (reason or '').strip(): raise DomainError('Give a reason for deleting', field_errors={'reason': ['Required']})
    if e.user_id and e.user_id == user.pk: raise DomainError('You cannot delete your own employee record')
    b = blockers(e)
    if b: raise DomainError(b, code='HAS_PAYROLL', status=409)
    ids = _chain(e)
    label = f'{e.code} · {e.first_name} {e.last_name}'.strip()
    # others pointing at this person as supervisor lose the link, not their record
    Employee.objects.filter(supervisor_id__in=ids).exclude(pk__in=ids).update(supervisor=None)
    for m, fs in [('EmployeeAssignment', ['supervisor']), ('Transfer', ['from_supervisor', 'to_supervisor'])]:
        M = apps.get_model('hr', m)
        for f in fs:
            if M._meta.get_field(f).null: M.objects.filter(**{f'{f}_id__in': ids}).exclude(employee_id__in=ids).update(**{f: None})
    for name in ORDER:
        try: M = apps.get_model('hr', name)
        except LookupError: continue
        try: M.objects.filter(employee_id__in=ids).delete()
        except ProtectedError as x:
            raise DomainError(f'Cannot delete — linked {next(iter(x.protected_objects))._meta.verbose_name} records exist. Use Offboard instead.', code='LINKED', status=409)
    login = e.user
    Employee.objects.filter(pk__in=ids).update(supersedes=None, supervisor=None)
    try: Employee.objects.filter(pk__in=ids).delete()
    except ProtectedError as x:
        raise DomainError(f'Cannot delete — linked {next(iter(x.protected_objects))._meta.verbose_name} records exist. Use Offboard instead.', code='LINKED', status=409)
    if login and not login.is_superuser and not login.assignments.filter(role_id__in=['SUPER_ADMIN', 'ORG_ADMIN'], is_revoked=False).exists():
        login.is_active = False; login.security_version += 1; login.save(update_fields=['is_active', 'security_version'])
    audit('hr.employee_deleted', actor=user, org_id=e.org_id, object_type='hr.employee', object_id=str(e.pk), reason=reason.strip(), data={'employee': label})
    return label
