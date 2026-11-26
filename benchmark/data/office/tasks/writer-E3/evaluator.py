import hashlib
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Lab_Report_Carbonate.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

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

def first_val(elements, tag):
    for e in elements:
        if e is not None and e.find(W + tag) is not None:
            return e.find(W + tag).get(W + 'val')
    return None

def char_positions(styles, p):
    out = []
    pchain = [s.find(W + 'rPr') for s in styles.chain(para_style(styles, p))]
    for r in p.iter(W + 'r'):
        rpr = r.find(W + 'rPr')
        cs = rpr.find(W + 'rStyle') if rpr is not None else None
        src = [rpr] + ([s.find(W + 'rPr') for s in styles.chain(cs.get(W + 'val'))] if cs is not None else []) + pchain + [styles.rpr_default]
        va = first_val(src, 'vertAlign') or 'baseline'
        pos = int(first_val(src, 'position') or 0)
        level = -1 if va == 'subscript' or (va == 'baseline' and pos < 0) else 1 if va == 'superscript' or (va == 'baseline' and pos > 0) else 0
        for t in r.iter(W + 't'):
            out.extend(((c, level) for c in t.text or ''))
    return out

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
    want = expected['paragraphs']
    texts = [''.join((c for c, _ in char_positions(styles, p))) for p in paras]
    check('paragraph count unchanged', len(paras) == len(want), '%d (expected %d)' % (len(paras), len(want)))
    diff = [i for i in range(max(len(texts), len(want))) if (texts[i] if i < len(texts) else None) != (want[i] if i < len(want) else None)]
    check('paragraph text unchanged', not diff, 'paragraphs differing: %s' % diff[:20])
    if len(paras) != len(want):
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}
    sbad = [(i, styles.name(para_style(styles, p)), expected['styles'][i]) for i, p in enumerate(paras) if (styles.name(para_style(styles, p)) or '').lower() != expected['styles'][i].lower()]
    check('paragraph styles unchanged', not sbad, 'changed: %s' % sbad)
    targets = {(i, off) for i, off in expected['subscript_targets']}
    missing, extra = ([], [])
    for i, p in enumerate(paras):
        if diff and i in diff:
            continue
        for off, (c, level) in enumerate(char_positions(styles, p)):
            if (i, off) in targets:
                if level != -1:
                    missing.append((i, off, texts[i][max(0, off - 4):off + 1]))
            elif level != 0 and (not c.isspace()):
                extra.append((i, off, texts[i][max(0, off - 4):off + 2], 'sub' if level < 0 else 'super'))
    check('formula digits subscript', not missing and (not diff), 'not subscript (paragraph, offset, context): %s' % missing)
    check('nothing else subscript or superscript', not extra, '(paragraph, offset, context, kind): %s' % extra[:20])
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
