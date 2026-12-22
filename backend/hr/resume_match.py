"""Resume ↔ job description match (free, runs on our server; no AI service needed).

Text is read from the resume (PDF text layer or Word .docx). The score is out of 100 and made of four parts, each only
counted when the job states it:
  skills 50 · experience 25 · qualification 15 · role 10
A scanned (picture-only) resume has no text, so only the experience the candidate typed is counted and HR is told."""
import io
import re
import zipfile
from decimal import Decimal

WEIGHTS = {'skills': 50, 'experience': 25, 'qualification': 15, 'role': 10}
STOP = set('and or the of for in on at to a an with as by from is are be will can our we you your this that job role work site'.split())
# degree families: any spelling on the left counts as the key
DEGREES = {
    'be': ['b.e', 'b e', 'be', 'b.tech', 'btech', 'b tech', 'bachelor of engineering', 'bachelor of technology'],
    'me': ['m.e', 'm e', 'm.tech', 'mtech', 'm tech', 'master of engineering', 'master of technology'],
    'diploma': ['diploma', 'polytechnic'],
    'iti': ['iti', 'i.t.i'],
    'bsc': ['b.sc', 'bsc', 'bachelor of science'],
    'mba': ['mba', 'pgdm', 'master of business'],
    'ca': ['chartered accountant', 'ca inter', 'ca final', 'icai'],
    'bcom': ['b.com', 'bcom', 'bachelor of commerce'],
}
BRANCHES = ['civil', 'structural', 'mechanical', 'electrical', 'geotechnical', 'transportation', 'surveying', 'computer', 'electronics']


def extract_text(data, name=''):
    """Plain text from a PDF or .docx resume ('' when nothing can be read)."""
    try:
        if data[:5] == b'%PDF-':
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(data))
            return '\n'.join((p.extract_text() or '') for p in r.pages[:10])[:50000]
        if data[:4] == b'PK\x03\x04':
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read('word/document.xml').decode('utf-8', 'ignore')
            xml = re.sub(r'</w:p>', '\n', xml)
            return re.sub(r'<[^>]+>', ' ', xml)[:50000]
    except Exception:
        return ''
    return ''


def _norm(text):
    return ' ' + re.sub(r'[^a-z0-9+#.]+', ' ', (text or '').lower()).replace(' .', ' ') + ' '


def _has(hay, phrase):
    words = [w for w in _norm(phrase).split() if w not in STOP]
    return bool(words) and all(f' {w} ' in hay or f' {w.rstrip(".")} ' in hay for w in words)


def _skills(text):
    return [s.strip() for s in re.split(r'[,;\n/|]+', text or '') if len(s.strip()) > 1][:40]


def _years(text):
    """Largest "N years" figure that reads like total experience."""
    best = None
    for m in re.finditer(r'(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years|yrs|year)', (text or '').lower()):
        v = Decimal(m.group(1))
        if v <= 45 and (best is None or v > best): best = v
    return best


def _degrees(text):
    hay = _norm(text)
    return {k for k, alts in DEGREES.items() if any(_has(hay, a) for a in alts)} | {b for b in BRANCHES if f' {b} ' in hay}


def score(vacancy, candidate):
    """(percent or None, detail). None when the job gives nothing to compare against."""
    text = candidate.resume_text or ''
    hay = _norm(' '.join([text, candidate.skills, candidate.qualification, candidate.current_designation]))
    parts, detail = {}, {'resumeRead': bool(text.strip())}
    want = _skills(vacancy.skills)
    if want:
        hit = [s for s in want if _has(hay, s)]
        parts['skills'] = len(hit) / len(want)
        detail['skills'] = {'matched': hit, 'missing': [s for s in want if s not in hit]}
    if vacancy.min_experience:
        have = candidate.experience_years or _years(text) or Decimal(0)
        if not candidate.experience_years and _years(text): detail['experienceFromResume'] = True
        parts['experience'] = min(1, float(have) / vacancy.min_experience)
        detail['experience'] = {'need': vacancy.min_experience, 'have': float(have)}
    need = _degrees(vacancy.qualification)
    if need:
        got = _degrees(' '.join([text, candidate.qualification]))
        deg_need, br_need = need - set(BRANCHES), need & set(BRANCHES)
        ok_deg = not deg_need or bool(deg_need & got) or ('me' in got and 'be' in deg_need)
        ok_br = not br_need or bool(br_need & got)
        parts['qualification'] = (0.6 if ok_deg else 0) + (0.4 if ok_br else 0) if deg_need and br_need else float(ok_deg and ok_br)
        detail['qualification'] = {'need': vacancy.qualification, 'found': sorted(got & need)}
    role = [w for w in _norm(f'{vacancy.designation} {vacancy.title}').split() if w not in STOP and len(w) > 2 and not w.isdigit()]
    if role:
        hit = sorted({w for w in role if f' {w} ' in hay})
        parts['role'] = len(hit) / len(set(role))
        detail['role'] = {'matched': hit}
    if not parts: return None, detail
    total = sum(WEIGHTS[k] for k in parts)
    pct = round(sum(WEIGHTS[k] * v for k, v in parts.items()) * 100 / total)
    detail['parts'] = {k: round(v * 100) for k, v in parts.items()}
    return max(0, min(100, pct)), detail
