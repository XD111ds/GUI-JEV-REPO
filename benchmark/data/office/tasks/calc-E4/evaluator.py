import datetime as dt
import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Duty_Roster_Dec2026.xlsx'
ALLOW = []
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'

def col_index(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n

def truthy(v):
    return v is not None and v not in ('0', 'false')

def fill_layout(path):
    with zipfile.ZipFile(path) as z:
        styles = ET.fromstring(z.read('xl/styles.xml'))
        fills = []
        for f in styles.find(NS + 'fills').findall(NS + 'fill'):
            pf = f.find(NS + 'patternFill')
            rgb = None
            if pf is not None and pf.get('patternType') not in (None, 'none', 'gray125'):
                fg = pf.find(NS + 'fgColor')
                rgb = (fg.get('rgb') or 'theme/indexed')[-6:].upper() if fg is not None else 'unknown'
            fills.append(rgb)
        xf_fill = [fills[int(xf.get('fillId', 0))] if int(xf.get('fillId', 0)) < len(fills) else None for xf in styles.find(NS + 'cellXfs').findall(NS + 'xf')]

        def fill_of(s):
            i = int(s or 0)
            return xf_fill[i] if i < len(xf_fill) else None
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).iter(PNS + 'Relationship')}
        out = {}
        for sh in wbx.iter(NS + 'sheet'):
            target = rels[sh.get(RNS + 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            root = ET.fromstring(z.read(part))
            info = {'cells': {}, 'rows': {}, 'cols': {}, 'hidden': []}
            for col in root.iter(NS + 'col'):
                for c in range(int(col.get('min')), int(col.get('max')) + 1):
                    if fill_of(col.get('style')):
                        info['cols'][c] = fill_of(col.get('style'))
                    if truthy(col.get('hidden')):
                        info['hidden'].append('col%d' % c)
            for row in root.iter(NS + 'row'):
                r = int(row.get('r'))
                if truthy(row.get('hidden')):
                    info['hidden'].append('row%d' % r)
                if truthy(row.get('customFormat')) and fill_of(row.get('s')):
                    info['rows'][r] = fill_of(row.get('s'))
                for c in row.iter(NS + 'c'):
                    info['cells'][r, col_index(c.get('r'))] = fill_of(c.get('s'))
            out[sh.get('name')] = info
    return out

def norm_values(ws):
    rows = []
    for row in ws.iter_rows(values_only=True):
        row = [v.isoformat() if isinstance(v, dt.datetime) else v for v in row]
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
        layout = fill_layout(path)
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
        while want and (not want[-1]):
            want.pop()
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(want))) if (got[i] if i < len(got) else None) != (want[i] if i < len(want) else None)]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    sh = layout[expected['sheet']]
    r0, r1 = (expected['first_row'], expected['last_row'])
    target = {c: expected['weekend_rgb'] for c in expected['weekend_cols']}
    target.update({c: expected['holiday_rgb'] for c in expected['holiday_cols']})
    al = {tuple(x) for x in expected['al_cells']}
    ref = lambda r, c: '%s%d' % (get_column_letter(c), r)
    for label, cols in (('weekend', expected['weekend_cols']), ('holiday', expected['holiday_cols'])):
        miss = ['%s=%s' % (ref(r, c), sh['cells'].get((r, c))) for c in cols for r in range(r0, r1 + 1) if sh['cells'].get((r, c)) != target[c]]
        check('%s columns rows %d-%d are %s' % (label, r0, r1, target[cols[0]]), not miss, 'wrong: %s' % miss[:20])
    al_bad = ['%s=%s' % (ref(r, c), sh['cells'].get((r, c))) for r, c in sorted(al) if sh['cells'].get((r, c)) != expected['al_rgb']]
    check('annual-leave cells keep light green', not al_bad, 'wrong: %s' % al_bad)
    extra = []
    for (r, c), rgb in sorted(sh['cells'].items()):
        if rgb is None or (r, c) in al or (c in target and rgb == target[c] and (r >= r0)):
            continue
        extra.append('%s=%s' % (ref(r, c), rgb))
    extra += ['col %s=%s' % (get_column_letter(c), rgb) for c, rgb in sorted(sh['cols'].items()) if target.get(c) != rgb]
    extra += ['row %d=%s' % (r, rgb) for r, rgb in sorted(sh['rows'].items())]
    for sn, info in layout.items():
        if sn != expected['sheet']:
            extra += ['%s!%s=%s' % (sn, ref(r, c), rgb) for (r, c), rgb in sorted(info['cells'].items()) if rgb]
            extra += ['%s!col%d' % (sn, c) for c in info['cols']] + ['%s!row%d' % (sn, r) for r in info['rows']]
    check('no fill anywhere else', not extra, 'extra: %s' % extra[:20])
    hidden = {sn: info['hidden'] for sn, info in layout.items() if info['hidden']}
    check('nothing hidden', not hidden, repr(hidden))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
