import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Inventory_Restock_Nov2026.xlsx'
ALLOW = []
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'

def col_index(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n

def sheet_layout(path):
    with zipfile.ZipFile(path) as z:
        styles = ET.fromstring(z.read('xl/styles.xml'))
        names = {int(cs.get('xfId')): cs.get('name') for cs in styles.iter(NS + 'cellStyle')}
        xf_name = [names.get(int(xf.get('xfId', 0))) for xf in styles.find(NS + 'cellXfs').findall(NS + 'xf')]

        def name_of(s):
            i = int(s or 0)
            return xf_name[i] if i < len(xf_name) else None
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).iter(PNS + 'Relationship')}
        defined = [d.get('name') for d in wbx.iter(NS + 'definedName')]
        out = {}
        for sh in wbx.iter(NS + 'sheet'):
            target = rels[sh.get(RNS + 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            root = ET.fromstring(z.read(part))
            pane = root.find('.//%ssheetView/%spane' % (NS, NS))
            info = {'cells': {}, 'rows': {}, 'cols': [], 'autofilter': root.find(NS + 'autoFilter') is not None, 'pane': dict(pane.attrib) if pane is not None else None}
            for col in root.iter(NS + 'col'):
                info['cols'].append((int(col.get('min')), int(col.get('max')), name_of(col.get('style')), col.get('hidden') in ('1', 'true')))
            for row in root.iter(NS + 'row'):
                r = int(row.get('r'))
                if row.get('customFormat') in ('1', 'true'):
                    info['rows'][r] = name_of(row.get('s'))
                for c in row.iter(NS + 'c'):
                    info['cells'][r, col_index(c.get('r'))] = name_of(c.get('s'))
            out[sh.get('name')] = info
    return (out, defined)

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
        layout, defined = sheet_layout(path)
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
    sname = expected['sheet']
    if sname not in wb.sheetnames:
        return {'score': 0, 'reason': 'sheet_missing', 'checks': checks}
    for name, values in expected['values'].items():
        got = norm_values(wb[name]) if name in wb.sheetnames else None
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(values))) if (got[i] if i < len(got) else None) != (values[i] if i < len(values) else None)]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    got = norm_values(wb[sname])
    check('header unchanged', got[:1] == [expected['header']], repr(got[:1]))
    want = [[int(v) if isinstance(v, float) and v.is_integer() else v for v in row] for row in expected['expected_rows']]
    data = got[1:]
    wrong = [i + 2 for i in range(max(len(data), len(want))) if (data[i] if i < len(data) else None) != (want[i] if i < len(want) else None)]
    if wrong:
        same_set = sorted(map(repr, data)) == sorted(map(repr, want))
        detail = ('records intact, wrong order' if same_set else 'records changed or split') + '; rows %s' % wrong[:20]
    else:
        detail = ''
    check('rows sorted by Category, Product (records intact)', not wrong, detail)
    style, ncols, low = (expected['style'], expected['style_cols'], set(expected['low_rows']))
    inv = layout[sname]
    missing = ['%s%d' % (chr(64 + c), r) for r in sorted(low) for c in range(1, ncols + 1) if inv['cells'].get((r, c)) != style]
    check('LOW rows A:G have style %s' % style, not missing, 'missing: %s' % missing[:30])
    extra = sorted(('%s!R%dC%d' % (sn, r, c) for sn, info in layout.items() for (r, c), n in info['cells'].items() if n == style and (not (sn == sname and r in low))))
    extra += sorted(('%s!row%d' % (sn, r) for sn, info in layout.items() for r, n in info['rows'].items() if n == style and (not (sn == sname and r in low))))
    extra += ['%s!cols%d-%d' % (sn, a, b) for sn, info in layout.items() for a, b, n, _ in info['cols'] if n == style]
    check('no other cell has style %s' % style, not extra, 'extra: %s' % extra[:30])
    hidden_cols = sorted({c for sn, info in layout.items() if sn == sname for a, b, _, h in info['cols'] if h for c in range(a, min(b, 64) + 1)})
    check('exactly helper columns H:I hidden', hidden_cols == expected['hidden_cols'], repr(hidden_cols))
    other_hidden = [sn for sn, info in layout.items() if sn != sname and any((h for *_, h in info['cols']))]
    check('no hidden columns on other sheets', not other_hidden, repr(other_hidden))
    pane = inv['pane'] or {}
    frozen = pane.get('state') in ('frozen', 'frozenSplit') and float(pane.get('ySplit', 0)) == 1 and (float(pane.get('xSplit', 0)) == 0)
    check('header row frozen (row 1 only)', frozen, repr(pane))
    filters = [sn for sn, info in layout.items() if info['autofilter']]
    filters += [sn for sn in wb.sheetnames if wb[sn].auto_filter.ref]
    filters += [d for d in defined if d and 'FilterDatabase' in d]
    check('no AutoFilter left', not filters, repr(sorted(set(filters))))
    hidden = [r for r, d in wb[sname].row_dimensions.items() if d.hidden]
    check('no hidden rows', not hidden, repr(hidden[:20]))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
