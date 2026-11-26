import hashlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Cleaning_Services_Agreement.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FALSE = ('0', 'false', 'off', 'none')

class Styles:

    def __init__(self, root):
        self.by_id = {s.get(W + 'styleId'): s for s in root.iter(W + 'style')}
        self.default_para = next((s.get(W + 'styleId') for s in root.iter(W + 'style') if s.get(W + 'type') == 'paragraph' and s.get(W + 'default') in ('1', 'true')), None)
        dd = root.find(W + 'docDefaults')
        self.rpr_default = dd.find(W + 'rPrDefault/' + W + 'rPr') if dd is not None else None

    def chain(self, sid):
        out, seen = ([], set())
        while sid and sid in self.by_id and (sid not in seen):
            seen.add(sid)
            out.append(self.by_id[sid])
            b = self.by_id[sid].find(W + 'basedOn')
            sid = b.get(W + 'val') if b is not None else None
        return out

    def name(self, sid):
        s = self.by_id.get(sid)
        n = s.find(W + 'name') if s is not None else None
        return n.get(W + 'val') if n is not None else sid

def para_style(styles, p):
    ps = p.find(W + 'pPr/' + W + 'pStyle')
    return ps.get(W + 'val') if ps is not None else styles.default_para

def first(elements, tag):
    for e in elements:
        if e is not None and e.find(W + tag) is not None:
            return e.find(W + tag)
    return None

def on(el):
    return el is not None and el.get(W + 'val', 'true') not in FALSE

def chars(styles, p):
    out = []
    pchain = [s.find(W + 'rPr') for s in styles.chain(para_style(styles, p))]
    for r in p.iter(W + 'r'):
        rpr = r.find(W + 'rPr')
        cs = rpr.find(W + 'rStyle') if rpr is not None else None
        src = [rpr] + ([s.find(W + 'rPr') for s in styles.chain(cs.get(W + 'val'))] if cs is not None else []) + pchain + [styles.rpr_default]
        hl = first(src, 'highlight')
        shd = first(src, 'shd')
        u = first(src, 'u')
        props = {'strike': on(first(src, 'strike')) or on(first(src, 'dstrike')), 'highlight': hl is not None and (hl.get(W + 'val') or 'none').lower() != 'none' or (shd is not None and (shd.get(W + 'fill') or 'auto').lower() not in ('auto', 'none', '')), 'underline': u is not None and (u.get(W + 'val') or 'single') != 'none', 'italic': on(first(src, 'i')), 'bold': on(first(src, 'b'))}
        for t in r.iter(W + 't'):
            out.extend(((c, props) for c in t.text or ''))
    return out

def text(cs):
    return ''.join((c for c, _ in cs))

def read(path):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read('word/document.xml'))
        styles = Styles(ET.fromstring(z.read('word/styles.xml')))
    return (doc.find(W + 'body'), styles)

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        body, styles = read(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    paras = body.findall(W + 'p')
    pcs = [chars(styles, p) for p in paras]
    texts = [text(c) for c in pcs]
    want = expected['paragraphs']
    check('paragraph count unchanged', len(paras) == len(want), '%d (expected %d)' % (len(paras), len(want)))
    diff = [i for i in range(max(len(texts), len(want))) if (texts[i] if i < len(texts) else None) != (want[i] if i < len(want) else None)]
    check('paragraph text unchanged', not diff, 'paragraphs differing: %s' % diff[:20])
    tables = body.findall(W + 'tbl')
    cells = [[[chars(styles, p) for p in tc.iter(W + 'p')] for tc in tr.findall(W + 'tc')] for tr in tables[0].findall(W + 'tr')] if tables else []
    grid = [[''.join((text(c) for c in cell)) for cell in row] for row in cells]
    check('fee table text unchanged', len(tables) == 1 and grid == expected['table'], '%d tables; %s' % (len(tables), grid))
    if len(paras) != len(want):
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}

    def visible(cs):
        return [(c, pr) for c, pr in cs if not c.isspace()]
    all_runs = [(i, cs) for i, cs in enumerate(pcs)] + [('table', c) for row in cells for cell in row for c in cell]
    hl_left = [(i, ''.join((c for c, pr in visible(cs) if pr['highlight']))[:40]) for i, cs in all_runs if any((pr['highlight'] for _, pr in visible(cs)))]
    check('no highlighting left', not hl_left, 'highlighted text: %s' % hl_left[:10])
    obsolete = set(expected['obsolete'])
    not_struck, wrongly = ([], [])
    for i, cs in all_runs:
        is_obs = i != 'table' and texts[i] in obsolete
        vis = visible(cs)
        if is_obs and (not all((pr['strike'] for _, pr in vis))):
            not_struck.append((i, ''.join((c if not pr['strike'] else '_' for c, pr in vis))[:60]))
        if not is_obs and any((pr['strike'] for _, pr in vis)):
            wrongly.append((i, ''.join((c for c, pr in vis if pr['strike']))[:40]))
    check('obsolete clauses struck through', not not_struck and all((o in texts for o in obsolete)), 'unstruck chars shown, struck as _: %s' % not_struck)
    check('nothing else struck through', not wrongly, 'struck: %s' % wrongly[:10])
    keep = []
    for t, sub in expected['underlined']:
        if t in texts:
            i = texts.index(t)
            off = t.index(sub)
            if not all((pr['underline'] for c, pr in pcs[i][off:off + len(sub)] if not c.isspace())):
                keep.append('underline of %r' % sub)
    for t in expected['italic']:
        if t in texts and (not all((pr['italic'] for _, pr in visible(pcs[texts.index(t)])))):
            keep.append('italic review note')
    if cells and (not all((pr['bold'] for cell in cells[0] for c in cell for _, pr in visible(c)))):
        keep.append('bold table header')
    check('other formatting kept', not keep, 'lost: %s' % keep)
    sbad = [(i, styles.name(para_style(styles, p)), expected['styles'][i]) for i, p in enumerate(paras) if (styles.name(para_style(styles, p)) or '').lower() != expected['styles'][i].lower()]
    check('paragraph styles unchanged', not sbad, 'changed: %s' % sbad)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
