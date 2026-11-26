import hashlib
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Budget_Variance_Q3_2026.xlsx'
ALLOW = []
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'

def truthy(v):
    return v is not None and v not in ('0', 'false')

def hidden_layout(path):
    with zipfile.ZipFile(path) as z:
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).iter(PNS + 'Relationship')}
        out = {}
        for sh in wbx.iter(NS + 'sheet'):
            target = rels[sh.get(RNS + 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            root = ET.fromstring(z.read(part))
            rows = sorted((int(r.get('r')) for r in root.iter(NS + 'row') if truthy(r.get('hidden'))))
            cols = sorted((c for col in root.iter(NS + 'col') if truthy(col.get('hidden')) for c in range(int(col.get('min')), int(col.get('max')) + 1)))
            out[sh.get('name')] = (rows, cols)
    return out

def norm_values(ws):
    rows = []
    for row in ws.iter_rows(values_only=True):
        row = list(row)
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
        layout = hidden_layout(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path, allow=ALLOW)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    check('sheet list', wb.sheetnames == expected['sheets'], repr(wb.sheetnames))
    if expected['sheet'] not in wb.sheetnames or expected['sheet'] not in layout:
        return {'score': 0, 'reason': 'sheet_missing', 'checks': checks}
    for name, values in expected['values'].items():
        got = norm_values(wb[name]) if name in wb.sheetnames else None
        want = [list(r) for r in values]
        for r in want:
            while r and r[-1] is None:
                r.pop()
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(want))) if (got[i] if i < len(got) else None) != (want[i] if i < len(want) else None)]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    rows, cols = layout[expected['sheet']]
    na, helpers = (set(expected['na_rows']), set(expected['helper_cols']))
    check('N/A rows hidden', na <= set(rows), 'not hidden: %s' % sorted(na - set(rows)))
    check('no other row hidden', set(rows) <= na, 'also hidden: %s' % sorted(set(rows) - na)[:20])
    check('helper columns hidden', helpers <= set(cols), 'not hidden: %s' % sorted(helpers - set(cols)))
    check('no other column hidden', set(cols) <= helpers, 'also hidden: %s' % sorted(set(cols) - helpers)[:20])
    other = {sn: v for sn, v in layout.items() if sn != expected['sheet'] and (v[0] or v[1])}
    check('nothing hidden on other sheets', not other, repr(other))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
