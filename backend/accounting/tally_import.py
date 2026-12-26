"""⭐ TL-02 Tally import: Tally Prime XML (Data Interchange) → BridgeLink books.

1. Masters (Gateway → Display More Reports → List of Accounts → Export, XML, All Masters): Tally groups and ledgers. Every ledger
   is placed in the BridgeLink Schedule III group of its Tally primary group (user groups are walked up to the reserved group),
   matched to an existing account by mapping or name, else created. Opening balances become one posted opening voucher dated the
   day before "books beginning from"; a difference (if Tally's opening does not tally) goes to a visible difference account.
2. Day Book (Gateway → Day Book → period → Export, XML): every accounting voucher becomes a posted system voucher (source
   'tally', key = Tally GUID, so a voucher is never imported twice). Ledger lines come from ledger entries and from the
   accounting allocations of invoice-mode inventory entries. Cancelled / optional / inventory-only vouchers are skipped.

Tally XML: amounts are signed (negative = debit); files are usually UTF-16 and may carry control-character references (&#4;).
Files are transcoded and parsed in a stream so a large day book does not need the whole file in memory. Imported vouchers are
not exported back to Tally (TL-01 excludes source 'tally').
"""
import codecs
import hashlib
import re
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from core.services import DomainError, audit, next_document_no
from .models import AccountGroup, GlAccount, Voucher, VoucherLine, TallyImport, TallyLedgerMap, Z
from . import services as svc

# Tally reserved group → (BridgeLink group code, account kind)
PRIMARY = {
    'capital account': ('EQ-SC', 'ledger'), 'reserves & surplus': ('EQ-RS', 'ledger'), 'retained earnings': ('EQ-RS', 'ledger'),
    'loans (liability)': ('LI-LTB', 'ledger'), 'secured loans': ('LI-LTB', 'ledger'), 'unsecured loans': ('LI-LTB', 'ledger'),
    'bank od a/c': ('LI-STB', 'bank'), 'bank occ a/c': ('LI-STB', 'bank'), 'bank od accounts': ('LI-STB', 'bank'),
    'current liabilities': ('LI-OCL', 'ledger'), 'duties & taxes': ('LI-DT', 'tax'), 'provisions': ('LI-PRV', 'ledger'),
    'sundry creditors': ('LI-TP', 'payable'), 'suspense a/c': ('LI-OCL', 'ledger'), 'branch / divisions': ('LI-OCL', 'ledger'),
    'fixed assets': ('AS-PPE', 'ledger'), 'investments': ('AS-LA', 'ledger'), 'current assets': ('AS-OCA', 'ledger'),
    'bank accounts': ('AS-CB', 'bank'), 'cash-in-hand': ('AS-CB', 'cash'), 'cash-in-hand ': ('AS-CB', 'cash'), 'deposits (asset)': ('AS-OCA', 'ledger'),
    'loans & advances (asset)': ('AS-LA', 'ledger'), 'stock-in-hand': ('AS-INV', 'ledger'), 'sundry debtors': ('AS-TR', 'receivable'),
    'misc. expenses (asset)': ('AS-OCA', 'ledger'),
    'sales accounts': ('IN-OPS', 'ledger'), 'direct incomes': ('IN-OPS', 'ledger'), 'income (direct)': ('IN-OPS', 'ledger'),
    'indirect incomes': ('IN-OTH', 'ledger'), 'income (indirect)': ('IN-OTH', 'ledger'),
    'purchase accounts': ('EX-MAT', 'ledger'), 'direct expenses': ('EX-SUB', 'ledger'), 'expenses (direct)': ('EX-SUB', 'ledger'),
    'indirect expenses': ('EX-OTH', 'ledger'), 'expenses (indirect)': ('EX-OTH', 'ledger'),
}
PL_LEDGER = 'profit & loss a/c'
DIFF_CODE, DIFF_NAME = 'T-DIFF', 'Difference in opening balances (Tally)'
MAX_BYTES = 200 * 1024 * 1024
INLINE_LIMIT = 300  # bigger day books are posted by the worker
SKIP_TYPES_NO_ACCOUNTS = 'no accounting entries'


def bad(msg, code='BAD_FILE'): return DomainError(msg, code=code, status=422, field_errors={'file': [msg]})


# ---- reading -----------------------------------------------------------------------------------------------------------
_CTRL_REF = re.compile(r'&#(x[0-9a-fA-F]+|\d+);')
_CTRL_CHR = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def _keep_ref(m):
    v = m.group(1)
    n = int(v[1:], 16) if v[0] in 'xX' else int(v)
    return m.group(0) if n in (9, 10, 13) or n >= 32 else ''


def _clean_stream(up):
    """Uploaded file → temp UTF-8 file without control characters / references and without the XML declaration."""
    head = up.read(4)
    if head[:2] in (b'\xff\xfe', b'\xfe\xff'): enc, rest = 'utf-16', head
    elif head[:3] == b'\xef\xbb\xbf': enc, rest = 'utf-8', head[3:]
    elif len(head) > 1 and head[1:2] == b'\x00': enc, rest = 'utf-16-le', head
    elif len(head) > 1 and head[0:1] == b'\x00': enc, rest = 'utf-16-be', head
    else: enc, rest = 'utf-8', head
    dec = codecs.getincrementaldecoder(enc)(errors='replace')
    out = tempfile.TemporaryFile(mode='w+b')
    carry, first, size = '', True, len(head)
    while True:
        chunk = up.read(1 << 20)
        size += len(chunk or b'')
        if size > MAX_BYTES: raise bad('File is larger than 200 MB — export the Day Book in parts (for example quarter-wise)')
        text = carry + dec.decode((rest + chunk) if rest else (chunk or b''), final=not chunk)
        rest = b''
        cut = text.rfind('&')
        if chunk and cut != -1 and ';' not in text[cut:]: text, carry = text[:cut], text[cut:]
        else: carry = ''
        if first:
            if re.search(r'<!(DOCTYPE|ENTITY)', text[:4096], re.I): raise bad('This XML has a DOCTYPE / ENTITY section — export again from Tally as XML (Data Interchange)')
            text = re.sub(r'^\s*<\?xml[^>]*\?>', '', text, count=1)
            first = False
        out.write(_CTRL_CHR.sub('', _CTRL_REF.sub(_keep_ref, text)).encode('utf-8'))
        if not chunk: break
    out.seek(0)
    return out


def _iter(up, tags):
    """Yield (tag, element) for complete top-level Tally objects (GROUP / LEDGER / VOUCHER), clearing them afterwards."""
    f = _clean_stream(up)
    try:
        depth = 0
        for ev, el in ET.iterparse(f, events=('start', 'end')):
            if ev == 'start':
                if el.tag in tags: depth += 1
                continue
            if el.tag in tags:
                depth -= 1
                if depth == 0:
                    yield el.tag, el
                    el.clear()
    except ET.ParseError as x:
        raise bad(f'Could not read this file as Tally XML ({x}). In Tally choose Export → File format: XML (Data Interchange).')
    finally:
        f.close()


def _text(el, *paths):
    for p in paths:
        v = el.findtext(p)
        if v and v.strip(): return v.strip()
    return ''


def _name(el):
    return (el.get('NAME') or _text(el, 'NAME', 'NAME.LIST/NAME', 'LANGUAGENAME.LIST/NAME.LIST/NAME')).strip()


_NUM = re.compile(r'-?\d[\d,]*(?:\.\d+)?|-?\.\d+')


def amount(s):
    """Tally amount text → Decimal, debit-negative (Tally's own sign). '1,000.00 Dr' style text is honoured too."""
    s = (s or '').strip()
    if not s: return Z
    m = _NUM.search(s)
    if not m: return Z
    try: v = Decimal(m.group(0).replace(',', ''))
    except InvalidOperation: return Z
    if re.search(r'\bDr\b', s) and v > 0: v = -v
    return v.quantize(Decimal('0.01'))


def _yes(el, tag): return _text(el, tag).lower() == 'yes'


# ---- masters -----------------------------------------------------------------------------------------------------------
def parse_masters(up):
    groups, ledgers = {}, []
    for tag, el in _iter(up, {'GROUP', 'LEDGER'}):
        n = _name(el)
        if not n: continue
        if tag == 'GROUP':
            groups[n.lower()] = {'name': n, 'parent': _text(el, 'PARENT')}
        else:
            ledgers.append({'name': n[:200], 'parent': _text(el, 'PARENT'), 'opening': str(amount(_text(el, 'OPENINGBALANCE'))),
                            'gstin': _text(el, 'PARTYGSTIN', 'LEDGSTREGDETAILS.LIST/GSTIN', 'GSTIN').upper()[:15],
                            'pan': _text(el, 'INCOMETAXNUMBER').upper()[:10]})
    if not ledgers: raise bad('No ledgers found. In Tally: List of Accounts → Export → XML (Data Interchange), type of masters: All Masters')
    return groups, ledgers


def primary_of(parent, groups):
    """Walk a ledger's group chain up to a Tally reserved group; returns (reserved group name, chain) or (None, chain)."""
    seen, g, chain = set(), (parent or '').strip(), []
    while g and g.lower() not in seen:
        k = g.lower().replace('\u0004', '').strip()
        if k in ('primary', ''): break
        chain.append(g)
        if k in PRIMARY: return g, chain
        seen.add(k)
        g = (groups.get(k) or {}).get('parent', '')
    return None, chain


def _existing(entity):
    by_map = {m.tally_name.strip().lower(): m.account for m in TallyLedgerMap.objects.filter(entity=entity).select_related('account', 'account__group')}
    by_name = {a.name.strip().lower(): a for a in GlAccount.objects.filter(entity=entity).exclude(status='cancelled').select_related('group')}
    return by_map, by_name


def preview_masters(entity, up):
    groups, ledgers = parse_masters(up)
    by_map, by_name = _existing(entity)
    gname = dict(AccountGroup.objects.filter(entity=entity).values_list('code', 'name'))
    rows, unknown, dr, cr, pl_open = [], Counter(), Z, Z, Z
    for L in ledgers:
        k, op = L['name'].lower(), Decimal(L['opening'])
        tg, chain = primary_of(L['parent'], groups)
        code, kind = PRIMARY.get((tg or '').lower(), (None, None))
        acct = by_map.get(k) or by_name.get(k)
        if k == PL_LEDGER: action, note = 'retained', 'Carried in retained earnings'
        elif acct: action, note = 'match', f'{acct.code} {acct.name}'
        elif not code: action, note = 'unknown', f'Tally group “{L["parent"] or "—"}” not recognised'; unknown[L['parent'] or '—'] += 1
        else: action, note = 'create', ''
        nature = acct.group.nature if acct else ('income' if (code or '').startswith('IN') else 'expense' if (code or '').startswith('EX') else 'bs')
        if op and nature in ('income', 'expense') and action != 'retained': pl_open += op
        if op < 0: dr -= op
        else: cr += op
        rows.append({**L, 'tallyGroup': tg or L['parent'], 'chain': chain, 'group': code or '', 'groupName': gname.get(code, code or ''), 'kind': kind or '',
                     'action': action, 'note': note})
    summary = {'ledgers': len(rows), 'groups': len(groups), 'create': sum(r['action'] == 'create' for r in rows), 'match': sum(r['action'] == 'match' for r in rows),
               'unknown': sum(r['action'] == 'unknown' for r in rows), 'unknownGroups': [{'group': g, 'ledgers': n} for g, n in unknown.most_common()],
               'openingDr': str(dr), 'openingCr': str(cr), 'difference': str(dr - cr), 'plOpening': str(pl_open),
               'withOpening': sum(Decimal(r['opening']) != 0 for r in rows), 'booksReady': svc.books_ready(entity)}
    return summary, rows


def _next_code(entity, used):
    n = len(used) + 1
    while True:
        c = f'T{n:04d}'
        if c not in used: used.add(c); return c
        n += 1


def apply_masters(user, authz, imp, books_from):
    """Create / map ledgers and post the opening balances (one posted opening voucher per company)."""
    entity = imp.entity
    if not svc.books_ready(entity): svc.install_chart(user, authz, entity)
    groups = {g.code: g for g in AccountGroup.objects.filter(entity=entity)}
    by_map, by_name = _existing(entity)
    used = set(GlAccount.objects.filter(entity=entity).values_list('code', flat=True))
    retained = GlAccount.objects.get(entity=entity, code=svc.RETAINED)
    now, made, mapped, skipped, lines = timezone.now(), 0, 0, [], []
    for r in imp.data:
        k, op = r['name'].lower(), Decimal(r['opening'])
        if r['action'] == 'retained': a = retained
        else:
            a = by_map.get(k) or by_name.get(k)
            if not a:
                g = groups.get(r['group'])
                if not g: skipped.append({'ledger': r['name'], 'reason': r['note'] or 'Group not recognised'}); continue
                kind = r['kind'] or 'ledger'
                a = GlAccount(org_id=entity.org_id, entity=entity, code=_next_code(entity, used), name=r['name'][:160], group=g, kind=kind, posting_allowed=True,
                              bank_name=r['name'][:120] if kind == 'bank' else '', status='approved', approved_at=now, created_by=user, updated_by=user,
                              description=(f"Imported from Tally — group: {' › '.join(reversed(r['chain'])) or r['tallyGroup']}"
                                           + (f" · GSTIN {r['gstin']}" if r.get('gstin') else '') + (f" · PAN {r['pan']}" if r.get('pan') else ''))[:300])
                a.document_no = f'GL-{entity.code}-{a.code}'
                a.save()
                made += 1
                by_name[k] = a
        if not TallyLedgerMap.objects.filter(account=a).exists() and r['action'] != 'retained':
            TallyLedgerMap.objects.create(entity=entity, account=a, tally_name=r['name'][:200], tally_group=(r['tallyGroup'] or '')[:120], updated_by=user)
            mapped += 1
        if op:
            if a.group.nature in ('income', 'expense') and r['action'] != 'retained': skipped.append({'ledger': r['name'], 'reason': 'Opening on an income / expense ledger ignored'}); continue
            lines.append((a, -op if op < 0 else Z, op if op > 0 else Z))
    opening = None
    if lines:
        if Voucher.objects.filter(entity=entity, kind='opening', status='posted').exists():
            skipped.append({'ledger': '—', 'reason': 'Opening balances were already posted for this company — not changed (correct them with a journal)'})
        else:
            opening = _post_opening(user, entity, books_from, lines)
    res = {'created': made, 'mapped': mapped, 'skipped': skipped[:500], 'opening': opening}
    audit('tally.import_masters', entity, actor=user, object_type='core.legalentity', object_id=entity.pk, org_id=entity.org_id,
          data={'import': str(imp.pk), 'created': made, 'mapped': mapped, 'opening': opening})
    return res


def _post_opening(user, entity, books_from, lines):
    on = books_from - timedelta(days=1)
    dr = sum((d for _a, d, _c in lines), Z); cr = sum((c for _a, _d, c in lines), Z)
    if dr != cr:
        g = AccountGroup.objects.get(entity=entity, code='LI-OCL')
        diff, _ = GlAccount.objects.get_or_create(entity=entity, code=DIFF_CODE, defaults={
            'org_id': entity.org_id, 'name': DIFF_NAME, 'group': g, 'kind': 'ledger', 'posting_allowed': True, 'status': 'approved', 'approved_at': timezone.now(),
            'created_by': user, 'updated_by': user, 'document_no': f'GL-{entity.code}-{DIFF_CODE}', 'description': 'Tally opening balances did not tally — clear with a journal'})
        lines.append((diff, cr - dr if cr > dr else Z, dr - cr if dr > cr else Z))
        dr = cr = max(dr, cr)
    v = Voucher(org_id=entity.org_id, entity=entity, kind='opening', voucher_date=on, narrative='Opening balances imported from Tally', status='posted',
                source_type='tally', source_key=f'tally-opening:{entity.pk}', source_ref='Tally opening', period=svc.open_period(entity.pk, on, 'booksFrom'),
                debit_total=dr, credit_total=cr, posted_at=timezone.now(), posted_by=user, approved_at=timezone.now(), created_by=user, updated_by=user)
    v.document_no = next_document_no(entity, Voucher.DOC_TYPE, on)
    v.save()
    VoucherLine.objects.bulk_create([VoucherLine(voucher=v, seq=i + 1, account=a, debit=d, credit=c, entity_id=entity.pk, on=on, posted=True)
                                     for i, (a, d, c) in enumerate(lines)])
    return {'voucher': v.document_no, 'id': str(v.pk), 'date': str(on), 'total': str(dr), 'difference': any(a.code == DIFF_CODE for a, _d, _c in lines)}


# ---- day book ----------------------------------------------------------------------------------------------------------
def _vdate(s):
    s = (s or '').strip()
    for fmt in ('%Y%m%d', '%d-%b-%Y', '%d-%m-%Y', '%Y-%m-%d'):
        try: return datetime.strptime(s, fmt).date()
        except ValueError: pass
    return None


_ENTRY_TAGS = ('ALLLEDGERENTRIES.LIST', 'LEDGERENTRIES.LIST')
_INV_TAGS = ('ALLINVENTORYENTRIES.LIST', 'INVENTORYENTRIES.LIST', 'INVENTORYENTRIESIN.LIST', 'INVENTORYENTRIESOUT.LIST')


def _entries(v):
    out = []
    for t in _ENTRY_TAGS:
        for e in v.findall(t): out.append(e)
    for t in _INV_TAGS:
        for inv in v.findall(t): out.extend(inv.findall('ACCOUNTINGALLOCATIONS.LIST'))
    lines = defaultdict(lambda: Z)
    for e in out:
        n = _text(e, 'LEDGERNAME')
        if n: lines[n[:200]] += amount(_text(e, 'AMOUNT'))
    return [[n, str(-a) if a < 0 else '0', str(a) if a > 0 else '0'] for n, a in lines.items() if a]


def parse_vouchers(up):
    rows, skipped = [], Counter()
    for _tag, v in _iter(up, {'VOUCHER'}):
        vtype = (_text(v, 'VOUCHERTYPENAME') or v.get('VCHTYPE') or '').strip()
        if _yes(v, 'ISCANCELLED'): skipped['cancelled'] += 1; continue
        if _yes(v, 'ISOPTIONAL'): skipped['optional'] += 1; continue
        if _yes(v, 'ISDELETED'): skipped['deleted'] += 1; continue
        d = _vdate(_text(v, 'DATE'))
        lines = _entries(v)
        if not lines: skipped[SKIP_TYPES_NO_ACCOUNTS] += 1; continue
        no = _text(v, 'VOUCHERNUMBER')
        guid = _text(v, 'GUID') or v.get('REMOTEID') or ''
        if not guid: guid = hashlib.sha1(f'{d}|{vtype}|{no}|{lines}'.encode()).hexdigest()
        rows.append({'guid': guid[:120], 'date': str(d) if d else '', 'type': vtype[:40], 'no': no[:40], 'party': _text(v, 'PARTYLEDGERNAME')[:200],
                     'narration': _text(v, 'NARRATION')[:500], 'ref': _text(v, 'REFERENCE')[:80], 'lines': lines})
    if not rows and not skipped: raise bad('No vouchers found. In Tally: Day Book → set the period (F2) → Export → XML (Data Interchange)')
    return rows, dict(skipped)


def _key(entity, guid): return f'tally:{entity.pk}:{guid}'[:200]


def _check(entity, rows):
    """Per voucher: problem text or ''. Shared by preview and posting."""
    by_map, by_name = _existing(entity)
    known = lambda n: by_map.get(n.strip().lower()) or by_name.get(n.strip().lower())
    done = set(Voucher.objects.filter(entity=entity, source_type='tally').values_list('source_key', flat=True))
    from .models import FiscalPeriod
    locked = list(FiscalPeriod.objects.filter(entity=entity, status='locked').values_list('start', 'end'))
    out, missing = [], Counter()
    for r in rows:
        if _key(entity, r['guid']) in done: out.append('already imported'); continue
        if not r['date']: out.append('date missing'); continue
        d = date.fromisoformat(r['date'])
        if any(s <= d <= e for s, e in locked): out.append(f'{d:%b %Y} is locked'); continue
        miss = [n for n, _d, _c in r['lines'] if not known(n)]
        if miss:
            for n in miss: missing[n] += 1
            out.append('ledger not in BridgeLink: ' + ', '.join(miss[:3])); continue
        dr = sum(Decimal(x[1]) for x in r['lines']); cr = sum(Decimal(x[2]) for x in r['lines'])
        if dr != cr: out.append(f'debit {dr} ≠ credit {cr}'); continue
        out.append('')
    return out, missing, known


def preview_vouchers(entity, up):
    rows, skipped = parse_vouchers(up)
    probs, missing, _k = _check(entity, rows)
    dates = sorted(r['date'] for r in rows if r['date'])
    ready = [r for r, p in zip(rows, probs) if not p]
    issues = [{'date': r['date'], 'type': r['type'], 'no': r['no'], 'problem': p} for r, p in zip(rows, probs) if p and p != 'already imported']
    summary = {'vouchers': len(rows), 'ready': len(ready), 'alreadyImported': sum(p == 'already imported' for p in probs), 'withIssues': len(issues),
               'skipped': skipped, 'from': dates[0] if dates else None, 'to': dates[-1] if dates else None,
               'byType': [{'type': t, 'count': n} for t, n in Counter(r['type'] for r in rows).most_common()],
               'amount': str(sum((sum(Decimal(x[1]) for x in r['lines']) for r in ready), Z)),
               'missingLedgers': [{'ledger': n, 'vouchers': c} for n, c in missing.most_common(200)], 'issues': issues[:500]}
    return summary, rows


def apply_vouchers(user, imp):
    entity = imp.entity
    probs, _missing, known = _check(entity, imp.data)
    posted, failed, dup = 0, [], 0
    todo = [r for r, p in zip(imp.data, probs) if not p]
    dup = sum(p == 'already imported' for p in probs)
    failed = [{'date': r['date'], 'type': r['type'], 'no': r['no'], 'problem': p} for r, p in zip(imp.data, probs) if p and p != 'already imported']
    for i in range(0, len(todo), 200):
        with transaction.atomic():
            for r in todo[i:i + 200]:
                d = date.fromisoformat(r['date'])
                lines = [(known(n), Decimal(dr), Decimal(cr)) for n, dr, cr in r['lines']]
                tot = sum((x[1] for x in lines), Z)
                label = f"{r['type']} {r['no']}".strip()
                v = Voucher(org_id=entity.org_id, entity=entity, kind='system', voucher_date=d, status='posted', source_type='tally', source_key=_key(entity, r['guid']),
                            source_ref=label[:80], narrative=(r['narration'] or f"{label} (Tally){' — ' + r['party'] if r['party'] else ''}")[:500],
                            period=svc.ensure_period(entity.pk, d), debit_total=tot, credit_total=tot, posted_at=timezone.now(), posted_by=user,
                            approved_at=timezone.now(), created_by=user, updated_by=user)
                v.document_no = next_document_no(entity, Voucher.DOC_TYPE, d)
                v.save()
                VoucherLine.objects.bulk_create([VoucherLine(voucher=v, seq=j + 1, account=a, debit=dr, credit=cr, entity_id=entity.pk, on=d, posted=True,
                                                             narration=(r['narration'] or '')[:300]) for j, (a, dr, cr) in enumerate(lines)])
                posted += 1
    res = {'posted': posted, 'alreadyImported': dup, 'failed': failed[:500], 'failedCount': len(failed)}
    audit('tally.import_vouchers', entity, actor=user, object_type='core.legalentity', object_id=entity.pk, org_id=entity.org_id,
          data={'import': str(imp.pk), 'posted': posted, 'failed': len(failed), 'alreadyImported': dup})
    return res


# ---- one entry point for the API / worker --------------------------------------------------------------------------------
def create(user, entity, kind, up):
    if kind not in TallyImport.KINDS: raise DomainError('Choose masters or day book', field_errors={'kind': ['Unknown']})
    summary, rows = (preview_masters if kind == 'masters' else preview_vouchers)(entity, up)
    return TallyImport.objects.create(org_id=entity.org_id, entity=entity, kind=kind, file_name=(getattr(up, 'name', '') or 'tally.xml')[:200],
                                      summary=summary, data=rows, created_by=user)


def run(imp_id, user_id, books_from=None):
    from iam.authz import Authz
    from iam.models import User
    imp = TallyImport.objects.select_related('entity', 'entity__org').get(pk=imp_id)
    user = User.objects.get(pk=user_id)
    try:
        with transaction.atomic():
            res = apply_masters(user, Authz(user), imp, books_from) if imp.kind == 'masters' else None
        if imp.kind == 'vouchers': res = apply_vouchers(user, imp)
        imp.status, imp.result = 'applied', res
    except DomainError as x:
        imp.status, imp.result = 'failed', {'error': str(x.message if hasattr(x, 'message') else x)}
    except Exception as x:  # noqa: BLE001 — keep the import record honest; the worker log has the trace
        import logging; logging.getLogger(__name__).exception('tally import failed')
        imp.status, imp.result = 'failed', {'error': f'{x.__class__.__name__}: {x}'[:300]}
    imp.applied_by, imp.applied_at = user, timezone.now()
    imp.save(update_fields=['status', 'result', 'applied_by', 'applied_at'])
    return imp
