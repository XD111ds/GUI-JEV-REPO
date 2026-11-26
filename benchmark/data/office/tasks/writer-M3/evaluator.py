import hashlib
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Ops_Review_Appendix_B.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FALSE = ('0', 'false', 'off', 'none')
HEAD_FILL, ALT_FILL, LAST_FILL = ('00599D', 'DDDDDD', 'ADC5E7')

def ptext(el):
    return ''.join((t.text or '' for t in el.iter(W + 't')))

class Styles:

    def __init__(self, root):
        self.by_id = {s.get(W + 'styleId'): s for s in root.iter(W + 'style')}
        self.default_para = next((s.get(W + 'styleId') for s in root.iter(W + 'style') if s.get(W + 'type') == 'paragraph' and s.get(W + 'default') in ('1', 'true')), None)

    def chain(self, sid):
        out, seen = ([], set())
        while sid and sid in self.by_id and (sid not in seen):
            seen.add(sid)
            out.append(self.by_id[sid])
            b = self.by_id[sid].find(W + 'basedOn')
            sid = b.get(W + 'val') if b is not None else None
        return out

def jc(styles, p):
    ps = p.find(W + 'pPr/' + W + 'pStyle')
    sid = ps.get(W + 'val') if ps is not None else styles.default_para
    for src in [p.find(W + 'pPr')] + [s.find(W + 'pPr') for s in styles.chain(sid)]:
        if src is not None and src.find(W + 'jc') is not None:
            v = src.find(W + 'jc').get(W + 'val')
            return {'start': 'left', 'end': 'right'}.get(v, v)
    return 'left'

def fill(tc):
    shd = tc.find(W + 'tcPr/' + W + 'shd')
    f = shd.get(W + 'fill') if shd is not None else None
    return None if f in (None, 'auto', 'FFFFFF') else f.upper()

def is_header(tr):
    h = tr.find(W + 'trPr/' + W + 'tblHeader')
    return h is not None and h.get(W + 'val', 'true') not in FALSE

def read(path):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read('word/document.xml'))
        styles = Styles(ET.fromstring(z.read('word/styles.xml')))
        headers = [ptext(ET.fromstring(z.read(n))) for n in sorted(z.namelist()) if re.fullmatch('word/header\\d*\\.xml', n)]
    return (doc.find(W + 'body'), styles, headers)

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        body, styles, headers = read(path)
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
    blocks = [el for el in body if el.tag in (W + 'p', W + 'tbl')]
    seq = ['<table>' if el.tag == W + 'tbl' else ptext(el) for el in blocks if el.tag == W + 'tbl' or ptext(el).strip()]
    want = expected['sequence']
    diff = [i for i in range(max(len(seq), len(want))) if (seq[i] if i < len(seq) else None) != (want[i] if i < len(want) else None)]
    check('paragraphs and tables in order', not diff, 'differing positions %s; got %s' % (diff[:10], [s[:30] for s in seq][:14]))
    tables = [el for el in blocks if el.tag == W + 'tbl']
    nested = [t for t in body.iter(W + 'tbl')]
    check('exactly two tables', len(tables) == 2 and len(nested) == 2, '%d top-level, %d total' % (len(tables), len(nested)))
    if diff or len(tables) != 2:
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}
    for name, tbl, data in zip(('B1', 'B2'), tables, expected['tables']):
        rows = tbl.findall(W + 'tr')
        cells = [[tc for tc in tr.findall(W + 'tc')] for tr in rows]
        texts = [[ptext(tc) for tc in r] for r in cells]
        check('%s cells equal the data' % name, texts == data, 'cells: %s' % texts)
        if texts != data:
            continue
        hdr = [i for i, tr in enumerate(rows) if is_header(tr)]
        check('%s first row repeats as heading' % name, hdr == [0], 'heading rows: %s' % hdr)
        n = len(rows)
        want_fill = [HEAD_FILL] + [None if k % 2 == 1 else ALT_FILL for k in range(1, n - 1)] + [LAST_FILL]
        got_fill = [sorted({fill(tc) or '-' for tc in r}) for r in cells]
        check('%s Box List Blue shading' % name, got_fill == [[f or '-'] for f in want_fill], 'row fills: %s (expected %s)' % (got_fill, want_fill))
        bad = []
        for i, r in enumerate(cells):
            for j, tc in enumerate(r):
                al = {jc(styles, p) for p in tc.findall(W + 'p')}
                if j > 0 and al != {'right'} or (j == 0 and 'right' in al):
                    bad.append((i, j, sorted(al)))
        check('%s columns 2-4 right-aligned, column 1 not' % name, not bad, '(row, col, jc): %s' % bad[:12])
    check('page header unchanged', expected['header'] in headers, 'headers: %s' % headers)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
