import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Regional_Sales_Oct2026.xlsx'
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
BUILTIN = {0: 'General', 1: '0', 2: '0.00', 3: '#,##0', 4: '#,##0.00'}

def col_index(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n

def read_layout(path):
    with zipfile.ZipFile(path) as z:
        styles = ET.fromstring(z.read('xl/styles.xml'))
        codes = dict(BUILTIN)
        for nf in styles.iter(NS + 'numFmt'):
            codes[int(nf.get('numFmtId'))] = nf.get('formatCode')
        xf_code = [codes.get(int(xf.get('numFmtId', 0)), 'id%s' % xf.get('numFmtId')) for xf in styles.find(NS + 'cellXfs').findall(NS + 'xf')]
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).iter(PNS + 'Relationship')}
        out = {}
        for sh in wbx.iter(NS + 'sheet'):
            target = rels[sh.get(RNS + 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            root = ET.fromstring(z.read(part))
            tab = root.find('%ssheetPr/%stabColor' % (NS, NS))
            pane = root.find('.//%ssheetView/%spane' % (NS, NS))
            fmts = {}
            for c in root.iter(NS + 'c'):
                s = int(c.get('s') or 0)
                fmts[int(re.search('\\d+', c.get('r')).group(0)), col_index(c.get('r'))] = xf_code[s] if s < len(xf_code) else None
            out[sh.get('name')] = {'state': sh.get('state', 'visible'), 'pane': dict(pane.attrib) if pane is not None else {}, 'tab': (tab.get('rgb') or '')[-6:].upper() if tab is not None and tab.get('rgb') else 'theme/indexed' if tab is not None else None, 'fmts': fmts}
    return out

def norm_values(ws):
    rows = []
    for row in ws.iter_rows(values_only=True):
        row = [int(v) if isinstance(v, float) and v.is_integer() else v for v in row]
        while row and row[-1] is None:
            row.pop()
        rows.append(row)
    while rows and (not rows[-1]):
        rows.pop()
    return rows

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        wb = load_workbook(path)
        layout = read_layout(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path, allow=[])
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    check('sheet order Index, North, East, West', wb.sheetnames == expected['order'], repr(wb.sheetnames))
    check('all sheets visible', all((i['state'] == 'visible' for i in layout.values())), repr({k: i['state'] for k, i in layout.items()}))
    want_vals = {'Index': [[v for v in r] for r in expected['index_values']]}
    for region, rows in expected['regions'].items():
        want_vals[region] = [expected['header']] + rows
    for name, want in want_vals.items():
        want = [[int(v) if isinstance(v, float) and v.is_integer() else v for v in r] for r in want]
        while want and (not [v for v in want[-1] if v is not None]):
            want.pop()
        want = [r[:max([i + 1 for i, v in enumerate(r) if v is not None] or [0])] for r in want]
        got = norm_values(wb[name]) if name in wb.sheetnames else None
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(want))) if (got[i] if i < len(got) else []) != (want[i] if i < len(want) else [])]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    money = set(expected['money_cols'])
    for region, rows in expected['regions'].items():
        info = layout.get(region)
        if info is None:
            check('%s present' % region, False)
            continue
        last = len(rows) + 1
        wrong_money = ['%s%d=%s' % (chr(64 + c), r, info['fmts'].get((r, c))) for r in range(2, last + 1) for c in sorted(money) if info['fmts'].get((r, c)) != expected['number_format']]
        check('%s: E2:F%d use %s' % (region, last, expected['number_format']), not wrong_money, repr(wrong_money[:10]))
        other = ['%s%d=%s' % (chr(64 + c), r, f) for (r, c), f in sorted(info['fmts'].items()) if c not in money and f not in (None, 'General')]
        check('%s: other columns keep General' % region, not other, repr(other[:10]))
        p = info['pane']
        frozen = p.get('state') in ('frozen', 'frozenSplit') and float(p.get('ySplit', 0)) == 1 and (float(p.get('xSplit', 0)) == 0)
        check('%s: header row frozen' % region, frozen, repr(p))
        check('%s: tab color %s' % (region, expected['tab_colors'][region]), info['tab'] == expected['tab_colors'][region], repr(info['tab']))
    idx = layout.get('Index', {})
    check('Index: no tab color', idx.get('tab') is None, repr(idx.get('tab')))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
