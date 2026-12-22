"""Hiring flow after a resume arrives (client request 2026-12-22):

  website application → resume match % against the job → below the job's minimum: rejected + regret mail,
  at or above: shortlisted + mail → HR plans rounds (Screening, Technical, HR, Management if needed) and schedules
  each one (calendar entry; video rounds get a Jitsi link) → offer approval (existing HR-02 flow) → offer letter from
  the role's template, mailed as a personal link; the candidate accepts or declines within 7 days, else it lapses →
  HR fixes the joining date → joining letter + the same link asks for documents (BGV) until the joining date →
  HR verifies each document and records the checks → BGV cleared: joining confirmation mail (leave policy and
  holidays included) · BGV failed: offer withdrawn.

The candidate never logs in: the link is signed and carries a per-candidate nonce that changes on every new letter,
so an older link stops working."""
import hashlib
import logging
import re
import secrets
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from core.services import DomainError, Forbidden, audit, business_date

from . import access as acc
from .models import BgvItem, Candidate, InterviewRound, LetterTemplate

log = logging.getLogger(__name__)
SALT = 'bridgelink.candidate-portal'
OFFER_DAYS = 7
ROUND_PRESETS = ['Screening', 'Technical', 'HR', 'Management']
BGV_DEFAULT = [  # code, label, kind, required
    ('photo', 'Passport-size photo', 'document', True),
    ('aadhaar', 'Aadhaar card (masked copy)', 'document', True),
    ('pan', 'PAN card', 'document', True),
    ('address_proof', 'Current address proof', 'document', True),
    ('education', 'Education certificates and mark sheets', 'document', True),
    ('experience', 'Experience / relieving letters', 'document', False),
    ('payslips', 'Last 3 months payslips', 'document', False),
    ('bank_proof', 'Cancelled cheque or bank passbook', 'document', True),
    ('edu_check', 'Education verified with the institute', 'check', True),
    ('employer_check', 'Reference from previous employer', 'check', False),
    ('address_check', 'Address verified', 'check', False),
    ('police_check', 'Police verification', 'check', False),
]
PLACEHOLDERS = ['name', 'first_name', 'designation', 'grade', 'department', 'location', 'ctc', 'basic', 'joining_date', 'accept_by', 'company', 'date', 'ref']
DEPT_NAMES = {'qa_qc': 'Quality', 'hr_admin': 'HR and administration', 'it': 'IT', 'execution': 'Site execution', 'plant': 'Plant and machinery'}

DEFAULT_TEMPLATES = [
    ('offer', 'Site engineering staff', 'execution', '''Dear {name},

With reference to your application and the interviews held with us, we are pleased to offer you the position of {designation} ({grade}) in our {department} team. Your initial posting will be at {location}.

Compensation: your annual cost to company (CTC) will be Rs. {ctc}, with a monthly basic salary of Rs. {basic}. Provident fund, ESI and gratuity apply as per law. The detailed salary break-up is part of your appointment letter.

Site posting: our work is on bridge and highway projects for government clients. You may be posted or transferred to any project site, joint venture or office of the company in India as project needs require. Site accommodation and travel on transfer are provided as per company policy.

Joining: we propose {joining_date} as your date of joining. The joining date will be confirmed after your documents are verified.

This offer is subject to satisfactory background verification, medical fitness for site work (including work at height), and the original certificates matching what you have told us.

Please accept this offer by {accept_by}. After that date the offer lapses on its own.

We look forward to having you with us.

For {company}
Human Resources'''),
    ('offer', 'Plant and machinery staff', 'plant', '''Dear {name},

Following your interviews and trade test, we are pleased to offer you the position of {designation} ({grade}) in our Plant and Machinery team, posted at {location}.

Compensation: annual CTC Rs. {ctc}, monthly basic Rs. {basic}. Provident fund, ESI and gratuity apply as per law. Overtime is paid as per the company time policy.

Licences and safety: you must hold a valid licence / certificate for the machines you operate and keep it valid during service. You will attend the safety induction before working on site. Medical fitness is required before deployment.

You may be posted to any project site of the company as work requires; site accommodation is provided as per policy.

Proposed joining date: {joining_date}, to be confirmed after document verification.

Please accept this offer by {accept_by}. After that date the offer lapses on its own.

For {company}
Human Resources'''),
    ('offer', 'General offer letter', '', '''Dear {name},

We are pleased to offer you the position of {designation} ({grade}) in our {department} department at {location}.

Your annual cost to company (CTC) will be Rs. {ctc}, with a monthly basic salary of Rs. {basic}. Statutory benefits (provident fund, ESI, gratuity) apply as per law.

The proposed date of joining is {joining_date}; it will be confirmed after your documents are verified. Probation, notice period, leave and conduct are governed by the company HR policy, and a formal appointment letter will be issued on joining.

This offer is subject to satisfactory background verification and the original certificates matching your application.

Please accept this offer by {accept_by}. After that date the offer lapses on its own.

For {company}
Human Resources'''),
    ('joining', 'Joining letter', '', '''Dear {name},

Thank you for accepting our offer for the position of {designation}. We are happy to confirm your joining on {joining_date} at {location}.

Before joining, please upload the documents listed on this page. Our HR team checks them and verifies your education and previous employment. Your joining is confirmed once this background verification is complete; you will get a confirmation email with the reporting time.

Please bring the original documents on your joining day for sighting.

Welcome to {company}.

Human Resources'''),
]


# ---- link ------------------------------------------------------------------------------------------------------------
def _nonce(c, rotate=False):
    if rotate or not c.portal_nonce:
        c.portal_nonce = secrets.token_hex(16)
        Candidate.objects.filter(pk=c.pk).update(portal_nonce=c.portal_nonce)
    return c.portal_nonce


def link(c, rotate=False):
    token = signing.dumps({'c': str(c.pk), 'n': _nonce(c, rotate)}, salt=SALT, compress=True)
    return f"{settings.WEB_APP_URL.rstrip('/')}/join/{token}"


def resolve(token):
    try: data = signing.loads(token, salt=SALT)
    except signing.BadSignature: return None
    c = Candidate.objects.select_related('entity', 'vacancy', 'project', 'site').filter(pk=data.get('c')).first()
    if not c or not c.portal_nonce or not secrets.compare_digest(c.portal_nonce, str(data.get('n', ''))): return None
    return c


# ---- mail ------------------------------------------------------------------------------------------------------------
def company(c): return c.entity.name if c.entity_id else 'Apicon Real Infra'


def role(c): return c.offer_designation or (c.vacancy.designation if c.vacancy_id else c.applied_for) or 'the position you applied for'


def mail(c, subject, intro, rows=(), *, heading='', eyebrow='Careers', cta=None, footer=''):
    """Branded mail to the candidate. Never raises: returns True when handed to the mail server."""
    from notify.services import mailable_address, send_branded
    if not mailable_address(c.email): return False
    try:
        send_branded(c.email, c.name, f'{subject} · {company(c)}', intro, list(rows),
                     footer or f'This mail was sent by {company(c)} HR about your job application. Reply to this mail if you have a question.',
                     eyebrow=eyebrow, heading=heading or role(c), cta=cta or ('Visit our website', settings.WEB_APP_URL))
        return True
    except Exception as exc:  # SMTP down: HR still sees the stage; the link can be copied and shared
        log.warning('candidate mail failed for %s: %s', c.pk, exc)
        return False


def _tell_hr(c, title, body=''):
    from iam.authz import Authz
    from iam.models import User
    from notify.services import _add
    for u in User.objects.filter(org=c.org, is_active=True, party_id__isnull=True, assignments__entity=c.entity, assignments__role__code='HR_ADMIN').distinct():
        if Authz(u).can('candidate', 'manage', c).allowed:
            _add(u, f'hire:{c.pk}:{c.version}:{title[:20]}', 'alert', title, body or f'{role(c)} · {c.document_no}', f'/hr/candidates/{c.pk}')


def on_stage(c, stage, prev):
    """Mails that go with a stage change (shortlist / regret). Called by candidate_stage and the auto-screen."""
    if stage == 'screening':
        return mail(c, 'Your application is shortlisted', f'Dear {c.first_name}, thank you for applying for {role(c)}. Your profile is shortlisted. '
                    'Our HR team will contact you shortly to schedule the interviews.', heading='Application shortlisted')
    if stage == 'rejected' and prev in ('applied', 'screening', 'interview'):
        return mail(c, 'Update on your application', f'Dear {c.first_name}, thank you for your interest in {role(c)} and for the time you gave us. '
                    'After careful review we are not able to take your application forward at this time. We will keep your profile and contact you '
                    'if a suitable opening comes up. We wish you success.', heading='Application update')
    return False


# ---- resume match ----------------------------------------------------------------------------------------------------
def resume_file(c):
    from files.models import FileObject
    return FileObject.objects.filter(owner_type='hr.candidate', owner_id=c.pk, is_removed=False, status='complete',
                                     content_type__in=['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document']
                                     ).exclude(doc_type='bgv').order_by('-created_at').first()


def rematch(c):
    """Read the newest resume, score it against the vacancy and save. Returns the score (None when there is no job to compare)."""
    from .resume_match import extract_text, score
    f = resume_file(c)
    if f:
        try:
            with default_storage.open(f.storage_key, 'rb') as h: c.resume_text = extract_text(h.read(), f.filename)
        except Exception as exc:
            log.warning('resume read failed for %s: %s', c.pk, exc)
    from .resume_match import _years
    if not c.experience_years and _years(c.resume_text):  # the website form left experience blank: take it from the resume
        c.experience_years = _years(c.resume_text)
    c.match_score, c.match_detail = (score(c.vacancy, c) if c.vacancy_id else (None, {}))
    if c.experience_years and c.match_detail.get('experience') and _years(c.resume_text) == c.experience_years: c.match_detail['experienceFromResume'] = True
    Candidate.objects.filter(pk=c.pk).update(resume_text=c.resume_text, match_score=c.match_score, match_detail=c.match_detail, experience_years=c.experience_years)
    return c.match_score


def auto_screen(c, actor):
    """Website application on a job with a minimum match: decide at once. Unread (scanned) resumes are left for HR."""
    from .services import stamp
    v = c.vacancy
    if c.stage != 'applied' or not v or not v.match_min or c.match_score is None or not c.match_detail.get('resumeRead'): return None
    if c.match_score < v.match_min:
        c.stage, c.rejected_reason = 'rejected', f'Resume match {c.match_score}% is below the required {v.match_min}% (automatic)'
        stamp(c, actor, 'auto_rejected', c.rejected_reason, data={'match': c.match_score})
        on_stage(c, 'rejected', 'applied')
        return 'rejected'
    c.stage = 'screening'
    stamp(c, actor, 'auto_shortlisted', f'Resume match {c.match_score}% (minimum {v.match_min}%)', data={'match': c.match_score})
    on_stage(c, 'screening', 'applied')
    return 'screening'


# ---- interview rounds ------------------------------------------------------------------------------------------------
def _manage(authz, c):
    acc.need(authz, c, 'manage')


@transaction.atomic
def plan_rounds(user, authz, c, names):
    from .services import lock, stamp
    c = lock(c); _manage(authz, c)
    if c.stage not in ('screening', 'interview'): raise DomainError('Shortlist the candidate before planning interviews', code='INVALID_TRANSITION', status=409)
    names = [' '.join(str(n).split())[:80] for n in names if str(n).strip()][:8]
    if not names: raise DomainError('Choose at least one round', field_errors={'names': ['Required']})
    have = {r.name.lower() for r in c.rounds.all()}
    seq = c.rounds.order_by('-sequence').values_list('sequence', flat=True).first() or 0
    added = []
    for n in names:
        if n.lower() in have: continue
        seq += 1
        added.append(InterviewRound.objects.create(candidate=c, sequence=seq, name=n, created_by=user))
    if added: stamp(c, user, 'rounds_planned', ', '.join(r.name for r in added))
    return added


@transaction.atomic
def schedule_round(user, authz, c, round_id, d):
    """Fix time, interviewer and mode of a round. Puts it on the interviewer's calendar (video → Jitsi link) and mails the candidate."""
    from iam.models import User
    from meetings import services as meet
    from notify.services import ist
    from .models import ROUND_MODES
    from .services import lock, stamp
    c = lock(c); _manage(authz, c)
    if c.stage not in ('screening', 'interview'): raise DomainError('Schedule interviews after shortlisting', code='INVALID_TRANSITION', status=409)
    r = c.rounds.select_for_update().filter(pk=round_id).first()
    if not r: raise DomainError('Unknown round', field_errors={'roundId': ['Invalid']})
    if r.result != 'pending': raise DomainError('This round already has a result', code='INVALID_TRANSITION', status=409)
    iv = User.objects.filter(pk=d.get('interviewer_id'), org_id=c.org_id, is_active=True, party_id__isnull=True).first()
    if not iv: raise DomainError('Choose the interviewer', field_errors={'interviewerId': ['Required']})
    at = d.get('scheduled_at')
    if not at: raise DomainError('Enter the date and time', field_errors={'scheduledAt': ['Required']})
    if at < timezone.now() - timedelta(minutes=5): raise DomainError('Choose a time in the future', field_errors={'scheduledAt': ['Past']})
    mode = d.get('mode') or 'in_person'
    if mode not in ROUND_MODES: raise DomainError('Choose the mode', field_errors={'mode': ['Invalid']})
    minutes = int(d.get('minutes') or 45)
    place = ' '.join(str(d.get('location') or '').split())[:200] or ('' if mode in ('video', 'phone') else (c.project.name if c.project_id else 'Head office, Indore'))
    r.scheduled_at, r.interviewer, r.mode, r.location = at, iv, mode, place
    data = {'title': f'Interview: {c.name} · {r.name} round', 'start': at, 'end': at + timedelta(minutes=minutes), 'online': mode == 'video',
            'location': place if mode != 'video' else '', 'attendeeIds': [str(iv.pk)] if iv.pk != user.pk else [], 'reminder': 15,
            'description': f'{role(c)} · {c.document_no}\nCandidate: {c.name} · {c.mobile or c.email}\nOpen in BridgeLink: /hr/candidates/{c.pk}'}
    if r.event_id and r.event.organizer_id == user.pk and not r.event.cancelled_at:
        e = meet.update(user, r.event, {**data, 'expectedVersion': r.event.version})
    else:
        if r.event_id and not r.event.cancelled_at:
            try: meet.cancel(r.event.organizer, r.event)
            except Exception: pass
        e = meet.create(user, data)
    r.event = e
    r.save()
    if c.stage == 'screening': c.stage = 'interview'
    stamp(c, user, 'round_scheduled', data={'round': r.sequence, 'interviewer': str(iv.pk), 'mode': mode})
    when = ist(at).strftime('%A %d %b %Y, %I:%M %p IST')
    how = {'video': 'Online video call — open the button below a few minutes early. It works in the browser; on a phone install the free Jitsi Meet app.',
           'phone': f'Phone call — we will call you on {c.mobile or "your registered number"}.',
           'site_test': f'Site / trade test at {place}.', 'in_person': f'In person at {place}.'}[mode]
    url = meet.join_url(e) if mode == 'video' else ''
    rows = [('Round', r.name, '', 'system'), ('When', when, '', 'system'), ('How', how, '', 'system'), ('Duration', f'About {minutes} minutes', '', 'system')]
    r.mailed = mail(c, f'Interview scheduled: {r.name} round', f'Dear {c.first_name}, your {r.name} interview for {role(c)} is scheduled. Details are below. '
                    'If the time does not suit you, reply to this mail.', rows, heading='Interview invitation',
                    cta=('Join the video interview', url) if url else None)
    return r


def rounds_done(c):
    rs = list(c.rounds.all())
    return bool(rs) and all(r.result == 'selected' for r in rs)


# ---- letters ---------------------------------------------------------------------------------------------------------
def ensure_templates(org, user=None):
    if LetterTemplate.objects.filter(org=org).exists(): return
    LetterTemplate.objects.bulk_create([LetterTemplate(org=org, kind=k, name=n, department=dpt, body=b, updated_by=user) for k, n, dpt, b in DEFAULT_TEMPLATES])


def pick_template(c, kind):
    ensure_templates(c.org)
    dept = c.vacancy.department if c.vacancy_id else ''
    desig = (c.offer_designation or '').lower()
    best, rank = None, -1
    for t in LetterTemplate.objects.filter(org=c.org, kind=kind, is_active=True):
        if t.department and t.department != dept: continue
        if t.designation and t.designation.lower() not in desig: continue
        r = (2 if t.designation else 0) + (1 if t.department else 0)
        if r > rank: best, rank = t, r
    return best


def _money(v):
    if v is None: return '—'
    n = f'{int(round(v)):d}'
    if len(n) <= 3: return n
    head, tail = n[:-3], n[-3:]
    head = ','.join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
    return f'{head},{tail}'


def render(body, c, accept_by=None):
    from notify.services import ist
    loc = ' · '.join(x for x in [c.project.name if c.project_id else 'Head office, Indore', c.site.name if c.site_id else ''] if x)
    vals = {'name': c.name, 'first_name': c.first_name, 'designation': c.offer_designation or role(c), 'grade': c.offer_grade or '—',
            'department': DEPT_NAMES.get(c.vacancy.department if c.vacancy_id else '', 'company'), 'location': loc, 'ctc': _money(c.offer_ctc),
            'basic': _money(c.offer_basic), 'joining_date': c.joining_date.strftime('%d %b %Y') if c.joining_date else 'to be confirmed',
            'accept_by': ist(accept_by).strftime('%d %b %Y') if accept_by else '', 'company': company(c), 'date': business_date().strftime('%d %b %Y'),
            'ref': c.document_no}
    return re.sub(r'\{(' + '|'.join(PLACEHOLDERS) + r')\}', lambda m: str(vals[m.group(1)]), body)


def _template(c, kind, template_id):
    t = LetterTemplate.objects.filter(pk=template_id, org=c.org, kind=kind).first() if template_id else pick_template(c, kind)
    if not t: raise DomainError(f'Add a {kind} letter template first', field_errors={'templateId': ['Required']})
    return t


def preview(c, kind, template_id=None):
    t = _template(c, kind, template_id)
    return {'templateId': str(t.pk), 'templateName': t.name,
            'text': render(t.body, c, timezone.now() + timedelta(days=OFFER_DAYS) if kind == 'offer' else c.offer_expires_at)}


@transaction.atomic
def send_offer(user, authz, c, template_id=None, text=None):
    from .services import lock, stamp
    c = lock(c); _manage(authz, c)
    if c.stage != 'offer' or c.status != 'approved': raise DomainError('The offer must be approved before it is sent', code='OFFER_NOT_APPROVED', status=409)
    expires = timezone.now() + timedelta(days=OFFER_DAYS)
    body = (text or '').strip() or render(_template(c, 'offer', template_id).body, c, expires)
    if len(body) > 20000: raise DomainError('The letter is too long', field_errors={'text': ['Too long']})
    c.offer_letter, c.offer_sent_at, c.offer_expires_at, c.offer_answered_at, c.offer_signed_name = body, timezone.now(), expires, None, ''
    url = link(c, rotate=True)
    stamp(c, user, 'offer_sent', data={'expires': expires.isoformat()})
    from notify.services import ist
    sent = mail(c, 'Offer of employment', f'Dear {c.first_name}, we are pleased to offer you the position of {role(c)}. Open your offer letter with the button '
                f'below and accept or decline it there. The offer is open till {ist(expires).strftime("%d %b %Y, %I:%M %p")}.',
                [('Position', role(c), '', 'system'), ('Annual CTC', f'Rs. {_money(c.offer_ctc)}', '', 'system'),
                 ('Accept by', ist(expires).strftime('%d %b %Y'), '', 'system')],
                heading='Offer of employment', cta=('Open offer letter', url),
                footer='This link is personal to you. Do not forward it.')
    return {'sent': sent, 'link': url, 'expiresAt': expires}


def expire(c):
    """Offer past its 7 days without an answer: lapses (withdrawn) and HR is told. Safe to call often."""
    from .services import stamp
    if c.stage == 'offer' and c.offer_expires_at and not c.offer_answered_at and timezone.now() > c.offer_expires_at:
        c.stage, c.rejected_reason = 'withdrawn', f'Offer not accepted within {OFFER_DAYS} days'
        stamp(c, c.updated_by, 'offer_lapsed', c.rejected_reason)
        _tell_hr(c, f'Offer lapsed: {c.name}', f'{role(c)} · not accepted within {OFFER_DAYS} days')
        return True
    return False


def expire_offers():
    n = 0
    for c in Candidate.objects.filter(stage='offer', offer_answered_at__isnull=True, offer_expires_at__lt=timezone.now()):
        with transaction.atomic():
            from .services import lock
            n += expire(lock(c))
    return n


@transaction.atomic
def answer_offer(c, accept, name='', reason='', ip=''):
    from .services import lock, stamp
    c = lock(c)
    if expire(c): raise DomainError('This offer has lapsed. Please contact HR.', code='OFFER_LAPSED', status=410)
    if c.stage != 'offer' or not c.offer_sent_at: raise DomainError('This offer is no longer open', code='INVALID_TRANSITION', status=409)
    c.offer_answered_at = timezone.now()
    if accept:
        typed = ' '.join(str(name or '').split())
        if len(typed) < 3: raise DomainError('Type your full name to accept', field_errors={'name': ['Required']})
        c.offer_signed_name, c.stage = typed[:160], 'offer_accepted'
        stamp(c, c.updated_by, 'offer_accepted_online', f'Accepted by typing "{typed}"', data={'ip': ip})
        _tell_hr(c, f'Offer accepted: {c.name}', f'{role(c)} · joining {c.joining_date:%d %b %Y}' if c.joining_date else role(c))
    else:
        why = ' '.join(str(reason or '').split())[:400]
        c.stage, c.rejected_reason = 'withdrawn', f'Declined the offer{": " + why if why else ""}'
        stamp(c, c.updated_by, 'offer_declined_online', why, data={'ip': ip})
        _tell_hr(c, f'Offer declined: {c.name}', why or role(c))
    return c


# ---- joining + background verification -------------------------------------------------------------------------------
@transaction.atomic
def send_joining(user, authz, c, joining_date, template_id=None, codes=None, text=None):
    from notify.services import ist
    from .services import lock, stamp
    c = lock(c); _manage(authz, c)
    if c.stage != 'offer_accepted': raise DomainError('The candidate has not accepted the offer', code='INVALID_TRANSITION', status=409)
    if c.bgv_status in ('cleared', 'failed'): raise DomainError(f'Background verification is already {c.bgv_status}', code='INVALID_TRANSITION', status=409)
    if not joining_date: raise DomainError('Choose the joining date', field_errors={'joiningDate': ['Required']})
    if joining_date < business_date(): raise DomainError('The joining date cannot be in the past', field_errors={'joiningDate': ['Past']})
    known = {x[0]: x for x in BGV_DEFAULT}
    codes = [k for k in (codes if codes is not None else [x[0] for x in BGV_DEFAULT]) if k in known]
    if not any(known[k][2] == 'document' for k in codes): raise DomainError('Ask for at least one document', field_errors={'items': ['Required']})
    c.joining_date = joining_date
    have = set(c.bgv_items.values_list('code', flat=True))
    for i, (code, label, kind, req) in enumerate(BGV_DEFAULT):
        if code in codes and code not in have: BgvItem.objects.create(candidate=c, code=code, label=label, kind=kind, required=req, sort=i)
    c.bgv_items.filter(status='pending').exclude(code__in=codes).delete()
    c.joining_letter = (text or '').strip() or render(_template(c, 'joining', template_id).body, c)
    c.joining_sent_at = timezone.now()
    c.bgv_status = 'pending' if c.bgv_status != 'submitted' else 'submitted'
    c.bgv_until = datetime.combine(joining_date, time(23, 59), tzinfo=ZoneInfo('Asia/Kolkata'))  # end of the joining day, India time
    url = link(c, rotate=True)
    stamp(c, user, 'joining_letter_sent', data={'joining': joining_date.isoformat()})
    docs = [i for i in c.bgv_items.filter(kind='document')]
    sent = mail(c, 'Joining letter and documents', f'Dear {c.first_name}, thank you for accepting our offer. Your joining date is '
                f'{joining_date:%d %b %Y}. Open the button below to read your joining letter and upload the documents listed. The upload link works till '
                f'{ist(c.bgv_until).strftime("%d %b %Y")}.', [(d.label, 'Required' if d.required else 'If you have it', '', 'system') for d in docs],
                heading='Joining letter', cta=('Open joining letter and upload documents', url), footer='This link is personal to you. Do not forward it.')
    return {'sent': sent, 'link': url}


def bgv_open(c):
    return c.stage == 'offer_accepted' and c.bgv_status in ('pending', 'submitted') and c.bgv_until and timezone.now() <= c.bgv_until


@transaction.atomic
def upload_document(c, code, up, ip=''):
    from files.api import event, scan, validate_file
    from files.models import FileObject
    from .services import lock, stamp
    c = lock(c)
    if not bgv_open(c): raise DomainError('Document upload is closed. Please contact HR.', code='LINK_CLOSED', status=410)
    item = c.bgv_items.select_for_update().filter(code=code, kind='document').first()
    if not item: raise DomainError('Unknown document', field_errors={'code': ['Invalid']})
    if item.status == 'verified': raise DomainError('This document is already verified', code='INVALID_TRANSITION', status=409)
    if not up: raise DomainError('Choose a file', field_errors={'file': ['Required']})
    if up.size > 10 * 1024 * 1024: raise DomainError('Upload a file up to 10 MB', field_errors={'file': ['Too large']})
    try: mime, ext = validate_file(up)
    except DomainError: raise DomainError('Upload a photo (JPG / PNG) or a PDF', field_errors={'file': ['Type not allowed']})
    engine = scan(up)
    h = hashlib.sha256()
    for chunk in up.chunks(): h.update(chunk)
    up.seek(0)
    key = default_storage.save(f'evidence/{c.org_id}/{uuid.uuid4()}{ext}', up)
    f = FileObject.objects.create(org=c.org, entity=c.entity, filename=f'{item.label[:80]} - {Path(up.name).name}'[:255], content_type=mime, size=up.size,
                                  checksum_sha256=h.hexdigest(), storage_key=key, uploaded_by=c.updated_by, operation_id=uuid.uuid4(), owner_type='hr.candidate',
                                  owner_id=c.pk, doc_type='bgv', owner_revision=c.version, scan_engine=engine, status='complete')
    event(f, c.updated_by, 'upload')
    item.file, item.status, item.uploaded_at, item.note = f, 'submitted', timezone.now(), ''
    item.save()
    audit('candidate.bgv_upload', c, actor=c.updated_by, data={'item': code, 'ip': ip})
    need = c.bgv_items.filter(kind='document', required=True)
    if c.bgv_status == 'pending' and not need.exclude(status__in=['submitted', 'verified']).exists():
        c.bgv_status = 'submitted'
        stamp(c, c.updated_by, 'bgv_submitted')
        _tell_hr(c, f'Documents uploaded: {c.name}', f'{role(c)} · review the background verification')
    return item


@transaction.atomic
def review_item(user, authz, c, item_id, status, note=''):
    from .services import lock, stamp
    c = lock(c); _manage(authz, c)
    if c.stage != 'offer_accepted' or c.bgv_status not in ('pending', 'submitted'): raise DomainError('Background verification is not open', code='INVALID_TRANSITION', status=409)
    item = c.bgv_items.select_for_update().filter(pk=item_id).first()
    if not item: raise DomainError('Unknown item', field_errors={'itemId': ['Invalid']})
    if status not in ('verified', 'rejected'): raise DomainError('Choose verified or rejected', field_errors={'status': ['Invalid']})
    note = ' '.join(str(note or '').split())[:500]
    if status == 'rejected' and not note: raise DomainError('Say what is wrong so the candidate can fix it', field_errors={'note': ['Required']})
    if item.kind == 'document' and status == 'verified' and not item.file_id: raise DomainError('Nothing uploaded yet', code='INVALID_TRANSITION', status=409)
    item.status, item.note, item.reviewed_by, item.reviewed_at = status, note, user, timezone.now()
    item.save()
    stamp(c, user, f'bgv_{status}', f'{item.label}{": " + note if note else ""}')
    if status == 'rejected' and item.kind == 'document':
        if c.bgv_status == 'submitted': c.bgv_status = 'pending'; c.save(update_fields=['bgv_status'])
        mail(c, 'Please upload a document again', f'Dear {c.first_name}, we could not accept one of your documents. Please upload it again with the button below.',
             [(item.label, note, '', 'system', 'danger')], heading='Document needs attention', cta=('Upload again', link(c)),
             footer='This link is personal to you. Do not forward it.')
    return item


def leave_and_holidays(c):
    from .models import Holiday, LeaveType
    today = business_date()
    leaves = [(t.name, f'{t.annual_quota.normalize():f} days a year' + ('' if t.paid else ' (unpaid)'), '', 'system')
              for t in LeaveType.objects.filter(entity=c.entity, is_active=True, tracks_balance=True, annual_quota__gt=0)[:8]]
    from django.db.models import Q
    hol = [(h.name, h.date.strftime('%a %d %b %Y'), '', 'system')
           for h in Holiday.objects.filter(Q(project__isnull=True) | Q(project_id=c.project_id), entity=c.entity, date__gte=today,
                                           date__lte=today + timedelta(days=365))[:12]]
    return leaves, hol


@transaction.atomic
def decide_bgv(user, authz, c, result, note=''):
    from .services import lock, stamp
    c = lock(c); _manage(authz, c)
    if c.stage != 'offer_accepted' or c.bgv_status not in ('pending', 'submitted'): raise DomainError('Background verification is not open', code='INVALID_TRANSITION', status=409)
    note = ' '.join(str(note or '').split())[:500]
    if result == 'cleared':
        left = list(c.bgv_items.filter(required=True).exclude(status='verified').values_list('label', flat=True))
        if left: raise DomainError(f'Verify these first: {", ".join(left)}', code='BGV_INCOMPLETE', status=409)
        if not c.joining_date or c.joining_date < business_date(): raise DomainError('Set a joining date that is today or later', field_errors={'joiningDate': ['Required']})
        c.bgv_status, c.confirmed_at = 'cleared', timezone.now()
        stamp(c, user, 'bgv_cleared', note)
        leaves, hol = leave_and_holidays(c)
        place = ' · '.join(x for x in [c.project.name if c.project_id else 'Head office, Indore', c.site.name if c.site_id else ''] if x)
        rows = [('Joining date', c.joining_date.strftime('%A %d %b %Y'), '', 'system'), ('Report at', f'{place}, 9:30 AM', '', 'system'),
                ('Bring', 'Original documents you uploaded, 2 passport-size photos', '', 'system')]
        rows += [(f'Leave: {a}', b, '', 'system') for a, b, *_ in leaves] + [(f'Holiday: {a}', b, '', 'system') for a, b, *_ in hol]
        mail(c, 'Joining confirmed', f'Dear {c.first_name}, your background verification is complete and your joining as {role(c)} is confirmed. '
             'Please report on the date below. Your leave entitlement and the company holidays are listed for your information.' + (f' {note}' if note else ''),
             rows, heading='Welcome aboard', eyebrow='Joining confirmation')
        return c
    if result == 'failed':
        if not note: raise DomainError('Record why the verification failed', field_errors={'note': ['Required']})
        c.bgv_status, c.stage, c.rejected_reason = 'failed', 'rejected', f'Background verification failed: {note}'
        stamp(c, user, 'bgv_failed', note)
        mail(c, 'Update on your offer', f'Dear {c.first_name}, we were not able to complete your background verification satisfactorily, so we are unable '
             f'to proceed with your joining as {role(c)}. Please reply to this mail if you believe this is a mistake.', heading='Offer update')
        return c
    raise DomainError('Choose cleared or failed', field_errors={'result': ['Invalid']})
