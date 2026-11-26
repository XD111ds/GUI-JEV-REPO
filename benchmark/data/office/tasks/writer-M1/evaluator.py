import hashlib
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Closeout_Report_WMS.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
FALSE = ('0', 'false', 'off', 'none')
TOC_TITLE_WORDS = {'Table', 'of', 'Contents'}

def ptext(el):
    return ''.join((t.text or '' for t in el.iter(W + 't')))

def on(el):
    return el is not None and el.get(W + 'val', 'true') not in FALSE

class Styles:

    def __init__(self, root):
        self.by_id = {s.get(W + 'styleId'): s for s in root.iter(W + 'style')}
        self.default_para = next((s.get(W + 'styleId') for s in root.iter(W + 'style') if s.get(W + 'type') == 'paragraph' and s.get(W + 'default') in ('1', 'true')), None)

    def name(self, sid):
        s = self.by_id.get(sid)
        n = s.find(W + 'name') if s is not None else None
        return (n.get(W + 'val') if n is not None else sid or '').strip().lower()

    def chain(self, sid):
        out, seen = ([], set())
        while sid and sid in self.by_id and (sid not in seen):
            seen.add(sid)
            out.append(self.by_id[sid])
            b = self.by_id[sid].find(W + 'basedOn')
            sid = b.get(W + 'val') if b is not None else None
        return out

def pstyle(styles, p):
    ps = p.find(W + 'pPr/' + W + 'pStyle')
    return ps.get(W + 'val') if ps is not None else styles.default_para

def heading_level(styles, p):
    m = re.fullmatch('heading (\\d)', styles.name(pstyle(styles, p)))
    return int(m.group(1)) if m else None

def breaks_page(styles, p):
    if any((br.get(W + 'type') == 'page' for br in p.iter(W + 'br'))):
        return True
    ppr = p.find(W + 'pPr')
    if ppr is not None and ppr.find(W + 'sectPr') is not None:
        return True
    for src in [ppr] + [s.find(W + 'pPr') for s in styles.chain(pstyle(styles, p))]:
        if src is not None and src.find(W + 'pageBreakBefore') is not None:
            return on(src.find(W + 'pageBreakBefore'))
    return False

def is_toc_sdt(el):
    if el.tag != W + 'sdt':
        return False
    g = el.find(W + 'sdtPr/' + W + 'docPartObj/' + W + 'docPartGallery')
    if g is not None and g.get(W + 'val') == 'Table of Contents':
        return True
    return any((re.match('\\s*TOC\\b', it.text or '') for it in el.iter(W + 'instrText')))

def toc_entries(styles, sdt):
    out = []
    for p in sdt.iter(W + 'p'):
        m = re.fullmatch('(?:toc|contents) ?(\\d)', styles.name(pstyle(styles, p)))
        if not m:
            continue
        txt = []
        for el in p.iter():
            if el.tag == W + 'tab' and el.get(W + 'val') is None:
                break
            if el.tag == W + 't':
                txt.append(el.text or '')
        out.append((''.join(txt).strip(), int(m.group(1))))
    return out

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
    blocks = []
    for el in body:
        if el.tag == W + 'p':
            blocks.append(('p', el))
        elif el.tag == W + 'tbl':
            blocks.append(('tbl', el))
        elif el.tag == W + 'sdt':
            if is_toc_sdt(el):
                blocks.append(('toc', el))
            else:
                content = el.find(W + 'sdtContent')
                for c in content if content is not None else []:
                    blocks.append(('tbl' if c.tag == W + 'tbl' else 'p', c))
    toc_idx = [i for i, (k, _) in enumerate(blocks) if k == 'toc']
    doc_paras = [p for p in body.iter(W + 'p')]
    toc_pnums = set()
    for i in toc_idx:
        ids = {id(p) for p in blocks[i][1].iter(W + 'p')}
        toc_pnums |= {n for n, p in enumerate(doc_paras) if id(p) in ids}
    last_words = {t.split()[-1] for t, _ in expected['headings']} | {''}
    hits = []
    for h in content_guard.new_text(INITIAL, path):
        m = re.fullmatch('word/document\\.xml#p(\\d+)', h['where'])
        tail = re.fullmatch('(.*?)\\d+', h['text'])
        if m and int(m.group(1)) in toc_pnums and (h['text'] in TOC_TITLE_WORDS or (tail and tail.group(1) in last_words)):
            continue
        hits.append(h)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    seq = [(k, el) for k, el in blocks if k == 'tbl' or (k == 'p' and ptext(el).strip())]
    got = ['<table>' if k == 'tbl' else ptext(el) for k, el in seq]
    want = expected['sequence']
    diff = [i for i in range(max(len(got), len(want))) if (got[i] if i < len(got) else None) != (want[i] if i < len(want) else None)]
    check('text and order unchanged', not diff, 'differing positions: %s; got %d items (expected %d)%s' % (diff[:10], len(got), len(want), '; first: %r' % (got[diff[0]][:80] if diff and diff[0] < len(got) else None)))
    if diff:
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}
    paras = [el for k, el in seq if k == 'p']
    by_text = {ptext(p): p for p in paras}
    heads = {t: lvl for t, lvl in expected['headings']}
    wrong = [(t, heading_level(styles, by_text[t]), lvl) for t, lvl in expected['headings'] if heading_level(styles, by_text[t]) != lvl]
    check('headings styled', not wrong, '(heading, got level, expected level): %s' % wrong)
    extra = [(ptext(p)[:50], styles.name(pstyle(styles, p))) for p in paras if ptext(p) not in heads and heading_level(styles, p) is not None]
    check('no other heading paragraphs', not extra, 'non-heading paragraphs with a heading style: %s' % extra)
    for t in (expected['title'], expected['subtitle']):
        n = styles.name(pstyle(styles, by_text[t]))
        check('style unchanged: %s' % t[:24], n == 'normal', n)
    check('one table of contents', len(toc_idx) == 1, '%d TOC blocks' % len(toc_idx))
    if len(toc_idx) == 1:
        ti = toc_idx[0]
        sub_i = next((i for i, (k, el) in enumerate(blocks) if k == 'p' and ptext(el) == expected['subtitle']))
        h1_i = next((i for i, (k, el) in enumerate(blocks) if k == 'p' and ptext(el) == expected['headings'][0][0]))
        between_before = [ptext(el)[:40] for k, el in blocks[sub_i + 1:ti] if k != 'p' or ptext(el).strip()]
        between_after = [ptext(el)[:40] for k, el in blocks[ti + 1:h1_i] if k != 'p' or ptext(el).strip()]
        check('TOC between subtitle and section 1', sub_i < ti < h1_i and (not between_before) and (not between_after), 'subtitle %d, toc %d, section 1 %d; content in between: %s %s' % (sub_i, ti, h1_i, between_before, between_after))
        entries = toc_entries(styles, blocks[ti][1])
        want_e = [(t, lvl) for t, lvl in expected['headings']]
        check('TOC lists the ten headings', entries == want_e, 'entries: %s' % entries)
        early = [i for i in range(0, ti) if blocks[i][0] == 'p' and breaks_page(styles, blocks[i][1])]
        early += [ti] if any((breaks_page(styles, p) for p in blocks[ti][1].iter(W + 'p'))) else []
        check('no page break before the end of the TOC', not early, 'blocks with a page break: %s' % early)
        brk = [i for i in range(ti + 1, h1_i + 1) if blocks[i][0] == 'p' and breaks_page(styles, blocks[i][1])]
        check('section 1 starts on a new page', bool(brk), 'no page break between the TOC and section 1')
    tbls = [el for k, el in seq if k == 'tbl']
    cells = [[ptext(tc) for tc in tr.findall(W + 'tc')] for tr in tbls[0].findall(W + 'tr')] if tbls else None
    check('milestone table unchanged', cells == expected['table'], 'cells: %s' % cells)
    check('page header unchanged', expected['header'] in headers, 'headers: %s' % headers)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
