import hashlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Minutes_Steering_Committee.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

def ptext(p):
    return ''.join((t.text or '' for t in p.iter(W + 't')))

def read(path):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read('word/document.xml'))
        styles = ET.fromstring(z.read('word/styles.xml'))
    names, default = ({}, None)
    for s in styles.iter(W + 'style'):
        if s.get(W + 'type') != 'paragraph':
            continue
        n = s.find(W + 'name')
        names[s.get(W + 'styleId')] = (n.get(W + 'val') if n is not None else s.get(W + 'styleId')).lower()
        if s.get(W + 'default') in ('1', 'true'):
            default = s.get(W + 'styleId')
    return (doc.find(W + 'body'), names, default)

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        body, names, default = read(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})

    def style(p):
        ps = p.find(W + 'pPr/' + W + 'pStyle')
        sid = ps.get(W + 'val') if ps is not None else default
        return names.get(sid, sid)
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    all_text = [ptext(p) for p in body.iter(W + 'p')]
    left = [d for d in expected['drafts'] if any(('[DRAFT]' in t or d[8:40] in t for t in all_text))]
    check('draft paragraphs deleted', not left, 'still present (in part): %s' % [d[:40] for d in left])
    paras = [p for p in body.findall(W + 'p') if ptext(p).strip()]
    texts = [ptext(p) for p in paras]
    want = expected['paragraphs']
    check('other paragraphs unchanged', texts == want, 'got %d non-empty paragraphs (expected %d); first difference at %s' % (len(texts), len(want), next((i for i in range(max(len(texts), len(want))) if (texts[i:i + 1] or [None]) != (want[i:i + 1] or [None])), None)))
    by_text = {}
    for p in paras:
        by_text.setdefault(ptext(p), p)
    head_bad, title_bad, body_bad = ([], [], [])
    for kind, t in zip(expected['kinds'], want):
        p = by_text.get(t)
        if p is None:
            continue
        s = style(p)
        if kind == 'h' and s != expected['heading_style_name']:
            head_bad.append((t, s))
        elif kind == 't' and s != expected['title_style_name']:
            title_bad.append((t, s))
        elif kind == 'p' and s != expected['body_style_name']:
            body_bad.append((t[:40], s))
    check('section headings use Heading 2', not head_bad, 'wrong style: %s' % head_bad)
    check('title keeps Title style', not title_bad, 'wrong style: %s' % title_bad)
    check('other paragraphs keep their style', not body_bad, 'wrong style: %s' % body_bad)
    tables = body.findall(W + 'tbl')
    grid = [[ptext(tc) for tc in tr.findall(W + 'tc')] for tr in tables[0].findall(W + 'tr')] if tables else None
    check('action-items table unchanged', len(tables) == 1 and grid == expected['table'], '%d tables; cells %s' % (len(tables), grid))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
