import hashlib
import itertools
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Contract_MSA_Northwind.docx'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
OTHER_REVS = ('rPrChange', 'pPrChange', 'sectPrChange', 'tblPrChange', 'trPrChange', 'tcPrChange', 'moveFrom', 'moveTo', 'numberingChange', 'cellIns', 'cellDel')

def texts(el, tag):
    return ''.join((t.text or '' for t in el.iter(W + tag)))

def read(path):
    with zipfile.ZipFile(path) as z:
        doc = ET.fromstring(z.read('word/document.xml'))
        headers = [texts(ET.fromstring(z.read(n)), 't') for n in sorted(z.namelist()) if re.fullmatch('word/header\\d*\\.xml', n)]
    return (doc.find(W + 'body'), headers)

def segments(p):
    out = []
    for el in p:
        if el.tag in (W + 'ins', W + 'del'):
            out.append((el.tag[len(W):], texts(el, 't') + texts(el, 'delText')))
        elif el.tag != W + 'pPr':
            out.append(('plain', texts(el, 't')))
    return out

def variant_tokens(path):
    body, _ = read(path)
    toks = set()
    for p in body.iter(W + 'p'):
        segs = segments(p)
        revs = [i for i, (k, _) in enumerate(segs) if k != 'plain']
        for choice in itertools.product((True, False), repeat=len(revs)):
            keep = dict(zip(revs, choice))
            s = ''.join((t for i, (k, t) in enumerate(segs) if k == 'plain' or (k == 'ins' and keep[i]) or (k == 'del' and (not keep[i]))))
            toks |= set(s.split())
    return toks

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        body, headers = read(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    allowed = variant_tokens(INITIAL)
    hits = [h for h in content_guard.new_text(INITIAL, path) if h['text'] not in allowed]
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    a = expected['authors']
    revs = [(el.tag[len(W):], el.get(W + 'author'), texts(el, 't') + texts(el, 'delText')) for el in body.iter() if el.tag in (W + 'ins', W + 'del')]
    for role in ('legal', 'sales'):
        left = [r for r in revs if r[1] == a[role]]
        check('%s changes resolved (%s)' % (role, a[role]), not left, 'still pending: %s' % left[:10])
    fin = [{'type': t, 'text': x} for t, au, x in revs if au == a['finance']]
    check('finance changes still pending (%s)' % a['finance'], fin == expected['finance_pending'], 'pending finance changes: %s' % fin)
    strangers = [r for r in revs if r[1] not in a.values()]
    strangers += [el.tag[len(W):] for el in body.iter() if el.tag[len(W):] in OTHER_REVS]
    check('no other tracked changes', not strangers, 'other revision markup: %s' % strangers[:10])
    paras = body.findall(W + 'p')
    want = expected['paragraphs']
    check('paragraph count unchanged', len(paras) == len(want), '%d (expected %d)' % (len(paras), len(want)))
    if len(paras) == len(want):
        bad = []
        for i, (p, w) in enumerate(zip(paras, want)):
            got = {'visible': texts(p, 't'), 'deleted': texts(p, 'delText')}
            if got != w:
                bad.append({'para': i, 'got': got['visible'][:160], 'expected': w['visible'][:160], 'got_deleted': got['deleted'][:80], 'expected_deleted': w['deleted'][:80]})
        check('paragraph text as expected', not bad, repr(bad[:6]))
    check('page header unchanged', expected['header'] in headers, 'headers: %s' % headers)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
