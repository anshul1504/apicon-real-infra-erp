"""AUTO-03 Hindi / English voice-to-draft for material requests, DPR and snags.

The browser turns speech into text (hi-IN / en-IN); this module turns that text into *suggested* form values and lists
only the required fields that are still missing. Nothing is saved — the user reviews the filled form and saves it.
Typing the same sentence works identically, so capture never depends on the speech service.
"""
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.http import Http404
from django.utils import timezone

from core.services import DomainError
from iam.authz import Authz

DEVANAGARI_DIGITS = str.maketrans('०१२३४५६७८९', '0123456789')
NUMBER_WORDS = {
    'ek': 1, 'one': 1, 'एक': 1, 'do': 2, 'two': 2, 'दो': 2, 'teen': 3, 'three': 3, 'तीन': 3, 'char': 4, 'chaar': 4, 'four': 4, 'चार': 4,
    'paanch': 5, 'panch': 5, 'five': 5, 'पांच': 5, 'पाँच': 5, 'chhe': 6, 'six': 6, 'छह': 6, 'छः': 6, 'saat': 7, 'seven': 7, 'सात': 7,
    'aath': 8, 'eight': 8, 'आठ': 8, 'nau': 9, 'nine': 9, 'नौ': 9, 'das': 10, 'ten': 10, 'दस': 10, 'barah': 12, 'twelve': 12, 'बारह': 12,
    'pandrah': 15, 'fifteen': 15, 'पंद्रह': 15, 'bees': 20, 'twenty': 20, 'बीस': 20, 'pachchis': 25, 'पच्चीस': 25, 'tees': 30, 'thirty': 30, 'तीस': 30,
    'chalis': 40, 'forty': 40, 'चालीस': 40, 'pachas': 50, 'pachaas': 50, 'fifty': 50, 'पचास': 50, 'sau': 100, 'hundred': 100, 'सौ': 100,
}
# spoken Hindi / Hinglish → catalogue English
TERMS = {
    'सीमेंट': 'cement', 'सिमेंट': 'cement', 'siment': 'cement', 'सरिया': 'tmt', 'sariya': 'tmt', 'saria': 'tmt', 'सरिये': 'tmt', 'स्टील': 'steel',
    'रेत': 'sand', 'बालू': 'sand', 'ret': 'sand', 'balu': 'sand', 'गिट्टी': 'aggregate', 'gitti': 'aggregate', 'रोड़ी': 'aggregate', 'rodi': 'aggregate',
    'ईंट': 'brick', 'eent': 'brick', 'डीजल': 'diesel', 'पानी': 'water', 'बाइंडिंग': 'binding', 'तार': 'wire', 'शटरिंग': 'shuttering',
    'प्लाई': 'plywood', 'कंक्रीट': 'concrete', 'सरियों': 'tmt', 'बैग': 'bag', 'बोरी': 'bag', 'bori': 'bag', 'टन': 'mt', 'ton': 'mt', 'tonne': 'mt',
    'किलो': 'kg', 'kilo': 'kg', 'घन': 'cum', 'क्यूबिक': 'cum', 'मीटर': 'm', 'नग': 'nos', 'nag': 'nos', 'piece': 'nos', 'pieces': 'nos',
    'मिस्त्री': 'mason', 'mistri': 'mason', 'राजमिस्त्री': 'mason', 'मजदूर': 'helper', 'majdoor': 'helper', 'mazdoor': 'helper', 'labour': 'helper',
    'बढ़ई': 'carpenter', 'badhai': 'carpenter', 'फिटर': 'fitter', 'वेल्डर': 'welder', 'घंटे': 'hours', 'ghante': 'hours', 'ghanta': 'hours',
    'बारिश': 'rain', 'barish': 'rain', 'baarish': 'rain', 'पाइल': 'pile', 'पियर': 'pier', 'खंभा': 'pier', 'स्लैब': 'slab', 'गर्डर': 'girder',
    'दरार': 'crack', 'darar': 'crack', 'रिसाव': 'leak', 'खतरनाक': 'dangerous', 'जरूरी': 'urgent', 'jaruri': 'urgent', 'zaruri': 'urgent',
}
UNIT_WORDS = {'bag': 'BAG', 'bags': 'BAG', 'mt': 'MT', 'kg': 'KG', 'cum': 'CUM', 'm3': 'CUM', 'nos': 'NOS', 'litre': 'LTR', 'ltr': 'LTR', 'rmt': 'RMT', 'sqm': 'SQM'}


def normalise(text):
    t = (text or '').translate(DEVANAGARI_DIGITS)
    for k in sorted(TERMS, key=len, reverse=True): t = re.sub(rf'(?<!\w){re.escape(k)}(?!\w)', TERMS[k], t, flags=re.I)
    t = re.sub(r'(?<!\w)(' + '|'.join(sorted(map(re.escape, NUMBER_WORDS), key=len, reverse=True)) + r')(?!\w)', lambda m: str(NUMBER_WORDS.get(m.group(1).lower(), NUMBER_WORDS.get(m.group(1), m.group(1)))), t, flags=re.I)
    return re.sub(r'\s+', ' ', t).strip()


def _when(t):
    low, today = t.lower(), timezone.localdate()
    if re.search(r'\b(parso|parson|परसों|day after tomorrow)\b', low): return today + timedelta(days=2), 'day after tomorrow'
    if re.search(r'\b(kal|कल|tomorrow)\b', low): return today + timedelta(days=1), 'tomorrow'
    if re.search(r'\b(aaj|आज|today)\b', low): return today, 'today'
    m = re.search(r'\b(\d{1,2})\s*(?:din|days?)\b', low)
    if m: return today + timedelta(days=int(m.group(1))), f'in {m.group(1)} days'
    m = re.search(r'\b(\d{4}-\d{2}-\d{2})\b', low)
    if m:
        from datetime import date
        try: return date.fromisoformat(m.group(1)), m.group(1)
        except ValueError: pass
    return None, None


def _dec(s):
    try: return Decimal(s)
    except (InvalidOperation, TypeError): return None


def _miss(missing, field, question, **kw): missing.append({'field': field, 'question': question, **kw})


def _project(user, project_id, resource):
    from core.models import Project
    p = Project.objects.filter(pk=project_id, org_id=user.org_id).first() if project_id else None
    if not p: raise DomainError('Pick the project first', field_errors={'projectId': ['Required']})
    if not Authz(user).check(resource, 'create_draft', entity_id=p.entity_id, project_id=p.pk).allowed: raise Http404
    return p


def material_request(user, text, project):
    """"Kal 20 bag cement aur 2 ton sariya P1 pile cap ke liye" → needBy, lines[item, qty, wbs], purpose."""
    from masters.models import Item
    from projects.models import WbsNode
    t = normalise(text)
    fields, prov, missing = {}, {}, []
    need, said = _when(t)
    if need: fields['needBy'], prov['needBy'] = need.isoformat(), f'you said "{said}"'
    items = list(Item.objects.filter(org_id=user.org_id, is_active=True).select_related('base_uom'))
    lines = []
    # "<qty> [unit] <material words>" chunks separated by aur / and / , / +
    for chunk in re.split(r'\b(?:aur|and|tatha|evam|और)\b|[,+;]', t, flags=re.I):
        m = re.search(r'(\d+(?:\.\d+)?)\s*([a-z0-9]+)?\s+(.*)', chunk.strip(), re.I)
        if not m: continue
        qty, unit, rest = m.group(1), (m.group(2) or '').lower(), m.group(3)
        words = rest
        if unit not in UNIT_WORDS: words, unit = f'{unit} {rest}'.strip(), ''
        tokens = [w for w in re.findall(r'[a-z0-9]+', words.lower()) if len(w) >= 3 and w not in ('for', 'chahiye', 'ke', 'liye', 'site', 'lana', 'bhejo')]
        if not tokens: continue
        scored = []
        for it in items:
            name = f'{it.code} {it.name}'.lower()
            s = sum(1 for w in tokens if w in name)
            if s: scored.append((s, it))
        if not scored: _miss(missing, f'lines[{len(lines)}].item', f'Which catalogue item is "{" ".join(tokens[:3])}"?'); lines.append({'qty': qty, 'spoken': chunk.strip()}); continue
        best = max(s for s, _ in scored)
        top = [it for s, it in scored if s == best]
        row = {'qty': qty, 'spoken': chunk.strip()}
        if len(top) == 1:
            it = top[0]
            row.update(itemId=str(it.pk), item=f'{it.code} — {it.name}', uom=it.base_uom.code)
            if unit and UNIT_WORDS[unit] != it.base_uom.code.upper():
                _miss(missing, f'lines[{len(lines)}].qty', f'{it.name} is requested in {it.base_uom.code}; you said {UNIT_WORDS[unit]} — convert the quantity.')
        else:
            _miss(missing, f'lines[{len(lines)}].item', f'"{" ".join(tokens[:3])}" matches several items — which one?', choices=[{'id': str(i.pk), 'label': f'{i.code} — {i.name}'} for i in top[:6]])
        lines.append(row)
    nodes = list(WbsNode.objects.filter(project=project, is_active=True, children__isnull=True))
    low = t.lower()
    wbs = [n for n in nodes if n.code.lower() in low] or [n for n in nodes if len(n.name) > 3 and n.name.lower() in low]
    for i, row in enumerate(lines):
        if len(wbs) == 1: row.update(wbsId=str(wbs[0].pk), wbs=f'{wbs[0].code} {wbs[0].name}')
        elif 'itemId' in row: _miss(missing, f'lines[{i}].wbsId', 'Which WBS activity is this for?')
    if not lines: _miss(missing, 'lines', 'Which material and how much?')
    if wbs: fields['purpose'] = f'For {wbs[0].code} {wbs[0].name}'[:200]
    fields['lines'] = lines
    return fields, prov, missing


DELAY_WORDS = [('weather', r'rain|storm|flood|weather|toofan'), ('material', r'material|cement nahi|supply|sand nahi|steel nahi'), ('drawing', r'drawing|design'),
               ('equipment', r'breakdown|crane|machine|rig|jcb|equipment'), ('labour', r'helper shortage|shortage of helper|helper nahi|mason nahi|strike'),
               ('client_decision', r'client|nhai|engineer|consultant|ie approval'), ('traffic_block', r'traffic|block'), ('utility_shifting', r'utility|pipeline|cable shifting')]
RESOURCE_WORDS = [('manpower', 'Skilled — mason', r'mason'), ('manpower', 'Unskilled — helper', r'helper'), ('manpower', 'Skilled — carpenter', r'carpenter'),
                  ('manpower', 'Skilled — bar bender', r'bar ?bender|fitter'), ('manpower', 'Skilled — welder', r'welder'),
                  ('equipment', 'Crane', r'crane'), ('equipment', 'Piling rig', r'rig'), ('equipment', 'Transit mixer', r'transit mixer|tm'), ('equipment', 'JCB / excavator', r'jcb|excavator')]


def dpr(user, text, project, site_id, on):
    """"Aaj P3 pier cap mein 12 cum concrete hua, 8 mistri 20 majdoor, barish se 2 ghante kaam ruka" → lines, resources, delays, weather."""
    from core.models import Site
    from projects import dpr as dsvc
    site = Site.objects.filter(pk=site_id, project=project).first()
    if not site: raise DomainError('Pick the site first', field_errors={'siteId': ['Required']})
    pre = dsvc.prefill(project, site, on, 'day', Authz(user))
    t = normalise(text)
    low = t.lower()
    fields, prov, missing = {'lines': [], 'resources': [], 'delays': []}, {}, []
    for a in pre['activities']:
        words = [w for w in re.findall(r'[a-z0-9]+', a['name'].lower()) if len(w) >= 3]
        named = re.search(rf"\b{re.escape(a['activityKey'].lower())}\b", low) or (words and sum(1 for w in words if w in low) >= max(1, (len(words) + 1) // 2))
        if not named: continue
        uom = (a.get('uom') or '').lower()
        m = re.search(rf'(\d+(?:\.\d+)?)\s*{re.escape(uom)}\b', low) if uom else None
        m = m or re.search(r'(\d+(?:\.\d+)?)\s*(?:cum|m3|mt|rmt|sqm|nos|%)', low)
        row = {'activityKey': a['activityKey'], 'name': a['name']}
        if m: row['qty'] = m.group(1)
        else: _miss(missing, f"lines.{a['activityKey']}.qty", f"How much {a['name']} was done today ({a.get('uom') or 'qty'})?")
        if re.search(r'complete|pura|poora|finish|ho gaya complete', low): row['completed'] = True
        fields['lines'].append(row)
    if not fields['lines']: _miss(missing, 'lines', 'Which planned activity did you work on?', choices=[{'id': a['activityKey'], 'label': f"{a['activityKey']} {a['name']}"} for a in pre['activities'][:10]])
    for kind, cat, pat in RESOURCE_WORDS:
        m = re.search(rf'(\d+)\s*(?:{pat})', low)
        if m: fields['resources'].append({'kind': kind, 'category': cat, 'count': int(m.group(1))})
    for cat, pat in DELAY_WORDS:
        if re.search(pat, low):
            h = re.search(r'(\d+(?:\.\d+)?)\s*hours', low)
            fields['delays'].append({'category': cat, 'hoursLost': h.group(1) if h else None, 'description': text.strip()[:300]})
            if not h: _miss(missing, 'delays.hoursLost', 'How many hours were lost?')
            break
    if re.search(r'\brain\b', low): fields['weather'] = 'Rain'
    elif re.search(r'clear|dhoop|sunny|saaf', low): fields['weather'] = 'Clear'
    return fields, prov, missing


def snag(user, text, project):
    """"P3 pier cap par honeycombing hai, urgent, safety railing bhi missing" → summary, location, category, severity."""
    t = normalise(text)
    low = t.lower()
    fields, prov, missing = {}, {}, []
    first = re.split(r'[.!?\n।]', text.strip())[0].strip()
    if first: fields['summary'] = first[:300]
    else: _miss(missing, 'summary', 'What is the problem?')
    fields['description'] = text.strip()[:4000]
    m = re.search(r'(?:at|near|on)\s+([A-Za-z0-9][\w\- /]{2,60}?)(?:\s+(?:par|pe|mein|me|has|is|hai)\b|[,.]|$)', t, re.I) \
        or re.search(r'([A-Za-z0-9][\w\- /]{2,60}?)\s+(?:par|pe|mein|me)\b', t, re.I)
    if m: fields['location'] = m.group(1).strip()[:300]
    else: _miss(missing, 'location', 'Where exactly is it (element / chainage / grid)?')
    if re.search(r'helmet|railing|harness|safety|suraksha|fall|dangerous|barricad|ppe', low): fields['category'] = 'safety'
    elif re.search(r'crack|honeycomb|spalling|leak|alignment|level|finish|workmanship|cover', low): fields['category'] = 'workmanship'
    elif re.search(r'material|rust|damaged steel|cement lump|expired', low): fields['category'] = 'material'
    elif re.search(r'drawing|design|dimension', low): fields['category'] = 'design'
    elif re.search(r'register|document|test report|record', low): fields['category'] = 'documentation'
    if re.search(r'critical|urgent|dangerous|turant|immediately|collapse', low): fields['severity'] = 'critical'
    elif re.search(r'minor|small|chhota|cosmetic', low): fields['severity'] = 'minor'
    for k in ('category', 'severity'): prov[k] = 'from the words you used' if k in fields else None
    return fields, {k: v for k, v in prov.items() if v}, missing


def draft(user, kind, text, project_id, site_id=None, on=None, lang='hi'):
    text = (text or '').strip()
    if not text: raise DomainError('Say or type what you want to record', field_errors={'text': ['Required']})
    if len(text) > 2000: raise DomainError('Keep it under 2000 characters', field_errors={'text': ['Too long']})
    if kind == 'material_request':
        f, p, m = material_request(user, text, _project(user, project_id, 'material_request'))
    elif kind == 'dpr':
        f, p, m = dpr(user, text, _project(user, project_id, 'dpr'), site_id, on or timezone.localdate())
    elif kind == 'quality_snag':
        f, p, m = snag(user, text, _project(user, project_id, 'quality_snag'))
    else:
        raise DomainError('Voice capture is available for material requests, DPR and snags', field_errors={'kind': ['Unsupported']})
    return {'kind': kind, 'lang': lang, 'heard': text, 'normalised': normalise(text), 'fields': f, 'provenance': p, 'missing': m,
            'notice': 'Suggestions only — check every value, then save. Nothing has been saved yet.'}
