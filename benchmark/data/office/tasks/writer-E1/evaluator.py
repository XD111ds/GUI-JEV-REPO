import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Notice_Office_Relocation.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PR = '{http://schemas.openxmlformats.org/package/2006/relationships}'
FALSE = ('0', 'false', 'off', 'none')

def on(el):
    return el is not None and el.get(W + 'val', 'true') not in FALSE

class Styles:

    def __init__(self, root):
        self.by_id = {s.get(W + 'styleId'): s for s in root.iter(W + 'style')}
        self.default_para = next((s.get(W + 'styleId') for s in root.iter(W + 'style') if s.get(W + 'type') == 'paragraph' and s.get(W + 'default') in ('1', 'true')), None)
        dd = root.find(W + 'docDefaults')
        self.rpr_default = dd.find(W + 'rPrDefault/' + W + 'rPr') if dd is not None else None
        self.ppr_default = dd.find(W + 'pPrDefault/' + W + 'pPr') if dd is not None else None

    def chain(self, sid):
        out, seen = ([], set())
        while sid and sid in self.by_id and (sid not in seen):
            seen.add(sid)
            s = self.by_id[sid]
            out.append(s)
            b = s.find(W + 'basedOn')
            sid = b.get(W + 'val') if b is not None else None
        return out

def para_style(styles, p):
    ps = p.find(W + 'pPr/' + W + 'pStyle')
    return ps.get(W + 'val') if ps is not None else styles.default_para

def first(elements, path, attr=None):
    for e in elements:
        if e is None:
            continue
        x = e.find(path)
        if x is not None and (attr is None or x.get(W + attr) is not None):
            return x if attr is None else x.get(W + attr)
    return None

def p_sources(styles, p):
    return [p.find(W + 'pPr')] + [s.find(W + 'pPr') for s in styles.chain(para_style(styles, p))] + [styles.ppr_default]

def r_sources(styles, p, r):
    rpr = r.find(W + 'rPr')
    cs = rpr.find(W + 'rStyle') if rpr is not None else None
    char = styles.chain(cs.get(W + 'val')) if cs is not None else []
    return [rpr] + [s.find(W + 'rPr') for s in char] + [s.find(W + 'rPr') for s in styles.chain(para_style(styles, p))] + [styles.rpr_default]

def jc(styles, p):
    v = first(p_sources(styles, p), W + 'jc', 'val') or 'left'
    return {'start': 'left', 'end': 'right'}.get(v, v)

def line(styles, p):
    src = p_sources(styles, p)
    return (first(src, W + 'spacing', 'line') or '240', first(src, W + 'spacing', 'lineRule') or 'auto')

def text_runs(p):
    return [r for r in p.iter(W + 'r') if ''.join((t.text or '' for t in r.iter(W + 't'))).strip()]

def ptext(p):
    return ''.join((t.text or '' for t in p.iter(W + 't')))

def read(path):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read('word/document.xml'))
        styles = Styles(ET.fromstring(z.read('word/styles.xml')))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('word/_rels/document.xml.rels')).iter(PR + 'Relationship')}
        body = doc.find(W + 'body')
        footers = []
        for sect in doc.iter(W + 'sectPr'):
            for fr in sect.findall(W + 'footerReference'):
                if fr.get(W + 'type', 'default') == 'default':
                    t = rels[fr.get(R + 'id')]
                    part = t.lstrip('/') if t.startswith('/') else posixpath.normpath(posixpath.join('word', t))
                    footers.append((part, ET.fromstring(z.read(part))))
    return (body, styles, footers)

def has_page_field(p):
    if any((re.search('(^|\\s)PAGE(\\s|$)', f.get(W + 'instr', '')) for f in p.iter(W + 'fldSimple'))):
        return True
    return any((re.search('(^|\\s)PAGE(\\s|$)', it.text or '') for it in p.iter(W + 'instrText')))

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        body, styles, footers = read(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = [h for h in content_guard.new_text(INITIAL, path) if not (h['where'].startswith('word/footer') and h['text'].isdigit())]
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    paras = body.findall(W + 'p')
    texts = [ptext(p) for p in paras]
    want = expected['paragraphs']
    check('paragraph count unchanged', len(paras) == len(want), '%d (expected %d)' % (len(paras), len(want)))
    diff = [i for i in range(max(len(texts), len(want))) if (texts[i] if i < len(texts) else None) != (want[i] if i < len(want) else None)]
    check('paragraph text unchanged', not diff, 'paragraphs differing: %s' % diff[:20])
    if len(paras) != len(want):
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}
    title = paras[expected['title_index']]
    check('title centered', jc(styles, title) == 'center', jc(styles, title))
    not_bold = [i for i, r in enumerate(text_runs(title)) if not on(first(r_sources(styles, title, r), W + 'b'))]
    check('title bold', text_runs(title) and (not not_bold), 'runs not bold: %s' % not_bold)
    size_bad, line_bad = ([], [])
    for i in expected['body_indices']:
        p = paras[i]
        sizes = {first(r_sources(styles, p, r), W + 'sz', 'val') for r in text_runs(p)}
        if sizes != {str(expected['size_half_points'])}:
            size_bad.append((i, sorted((s or 'none' for s in sizes))))
        if line(styles, p) != (str(expected['line']), 'auto'):
            line_bad.append((i, line(styles, p)))
    check('body 12 pt', not size_bad, 'paragraph, sz values: %s' % size_bad[:20])
    check('body 1.5 line spacing', not line_bad, 'paragraph, (line, lineRule): %s' % line_bad[:20])
    so = [(i, jc(styles, paras[i])) for i in expected['signoff_indices'] if jc(styles, paras[i]) != expected['signoff_jc']]
    check('sign-off alignment unchanged', not so, 'changed: %s' % so)
    found = [(part, jc(styles, p)) for part, root in footers for p in root.iter(W + 'p') if has_page_field(p)]
    check('centered page number in footer', any((j == 'center' for _, j in found)), 'default footers: %s; PAGE-field paragraphs (part, jc): %s' % ([p for p, _ in footers], found))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
