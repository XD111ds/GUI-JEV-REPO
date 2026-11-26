import datetime as dt
import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'AP_Invoice_Register_Oct2026.xlsx'
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
PIVOT_TEXT = re.compile('\\d+|Total Result|Count - Invoice No\\*?|Invoice No|Data|Values')

def col_index(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n

def _part(base, target):
    return target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(base), target))

def _rels(z, part):
    name = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
    if name not in z.namelist():
        return []
    return [(r.get('Type', ''), _part(part, r.get('Target'))) for r in ET.fromstring(z.read(name)).iter(PNS + 'Relationship')]

def read_layout(path):
    with zipfile.ZipFile(path) as z:
        styles = ET.fromstring(z.read('xl/styles.xml'))
        fills = []
        for f in styles.find(NS + 'fills').findall(NS + 'fill'):
            pf = f.find(NS + 'patternFill')
            rgb = None
            if pf is not None and pf.get('patternType') not in (None, 'none', 'gray125'):
                fg = pf.find(NS + 'fgColor')
                rgb = fg.get('rgb') or 'theme%s' % fg.get('theme') or 'indexed%s' % fg.get('indexed') if fg is not None else 'solid'
                rgb = rgb[-6:].upper() if rgb and len(rgb) == 8 else rgb
            fills.append(rgb)
        xf_fill = [fills[int(xf.get('fillId', 0))] for xf in styles.find(NS + 'cellXfs').findall(NS + 'xf')]

        def fill_of(s):
            i = int(s or 0)
            return xf_fill[i] if i < len(xf_fill) else None
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        wrels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).iter(PNS + 'Relationship')}
        defined = [d.get('name') for d in wbx.iter(NS + 'definedName')]
        out = {}
        for sh in wbx.iter(NS + 'sheet'):
            part = _part('xl/workbook.xml', wrels[sh.get(RNS + 'id')])
            root = ET.fromstring(z.read(part))
            info = {'fills': {}, 'row_fills': {}, 'col_fills': [], 'pivots': [], 'autofilter': root.find(NS + 'autoFilter') is not None}
            for col in root.iter(NS + 'col'):
                if fill_of(col.get('style')):
                    info['col_fills'].append((int(col.get('min')), int(col.get('max')), fill_of(col.get('style'))))
            for row in root.iter(NS + 'row'):
                r = int(row.get('r'))
                if row.get('customFormat') in ('1', 'true') and fill_of(row.get('s')):
                    info['row_fills'][r] = fill_of(row.get('s'))
                for c in row.iter(NS + 'c'):
                    if fill_of(c.get('s')):
                        info['fills'][r, col_index(c.get('r'))] = fill_of(c.get('s'))
            for typ, ppart in _rels(z, part):
                if not typ.endswith('/pivotTable'):
                    continue
                pt = ET.fromstring(z.read(ppart))
                cache = next((p for t, p in _rels(z, ppart) if t.endswith('/pivotCacheDefinition')), None)
                cd = ET.fromstring(z.read(cache)) if cache else None
                ws_src = cd.find('%scacheSource/%sworksheetSource' % (NS, NS)) if cd is not None else None
                loc = pt.find(NS + 'location')
                info['pivots'].append({'source_sheet': ws_src.get('sheet') if ws_src is not None else None, 'source_ref': ws_src.get('ref') if ws_src is not None else None, 'fields': [f.get('name') for f in cd.iter(NS + 'cacheField')] if cd is not None else [], 'row_fields': [int(f.get('x')) for f in pt.findall('%srowFields/%sfield' % (NS, NS))], 'col_fields': [int(f.get('x')) for f in pt.findall('%scolFields/%sfield' % (NS, NS))], 'page_fields': [int(f.get('fld')) for f in pt.findall('%spageFields/%spageField' % (NS, NS))], 'data_fields': [(int(f.get('fld')), f.get('subtotal', 'sum')) for f in pt.findall('%sdataFields/%sdataField' % (NS, NS))], 'location': loc.get('ref') if loc is not None else None})
            out[sh.get('name')] = info
    return (out, defined)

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

def pivot_ok(p, nrows):
    if p['source_sheet'] != 'Invoices' or not p['source_ref']:
        return 'source is %r' % p['source_sheet']
    c1, r1, c2, r2 = range_boundaries(p['source_ref'])
    if r1 != 1 or r2 < nrows + 1 or c1 > 1:
        return 'source range %s does not cover the whole table' % p['source_ref']
    try:
        inv = p['fields'].index('Invoice No')
    except ValueError:
        return 'Invoice No not in the cache fields'
    if p['row_fields'] != [inv]:
        return 'row fields %s' % [p['fields'][i] if 0 <= i < len(p['fields']) else i for i in p['row_fields']]
    if [x for x in p['col_fields'] if x != -2] or p['page_fields']:
        return 'extra column/filter fields'
    if p['data_fields'] != [(inv, 'count')]:
        return 'data fields %s' % p['data_fields']
    return ''

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        wb = load_workbook(path)
        layout, defined = read_layout(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    orig = expected['sheets']
    new_sheets = [s for s in wb.sheetnames if s not in orig]
    pivot_sheets = [s for s in new_sheets if layout[s]['pivots']]
    hits = content_guard.new_text(INITIAL, path, allow=[])
    hits = [h for h in hits if not (h['where'].rsplit('!', 1)[0] in pivot_sheets and PIVOT_TEXT.fullmatch(h['text']))]
    check('no new text', not hits, repr(hits[:20]))
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    check('original sheets kept in order, exactly one new sheet', [s for s in wb.sheetnames if s in orig] == orig and len(new_sheets) == 1, repr(wb.sheetnames))
    if expected['sheet'] not in wb.sheetnames:
        return {'score': 0, 'reason': 'sheet_missing', 'checks': checks}
    for name, values in expected['values'].items():
        got = norm_values(wb[name]) if name in wb.sheetnames else None
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(values))) if (got[i] if i < len(got) else None) != (values[i] if i < len(values) else None)]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    nrows = len(expected['values'][expected['sheet']]) - 1
    found = [(s, p, pivot_ok(p, nrows)) for s in new_sheets for p in layout[s]['pivots']]
    other = [s for s in orig if layout.get(s, {}).get('pivots')]
    good = [(s, p) for s, p, why in found if not why]
    check('pivot table on the new sheet: Invoice No rows, Count of Invoice No', len(good) == 1 and (not other), repr([(s, why or 'ok') for s, p, why in found]) + ('; pivots on original sheets: %s' % other if other else ''))
    if good:
        s, p = good[0]
        c1, r1, c2, r2 = range_boundaries(p['location'])
        ws = wb[s]
        table = {}
        for r in range(r1, r2 + 1):
            k, v = (ws.cell(r, c1).value, ws.cell(r, c1 + 1).value)
            if isinstance(k, str) and isinstance(v, (int, float)):
                table[k] = int(v)
        want = expected['counts']
        diff = sorted((k for k in set(want) | set(table) - {'Total Result'} if table.get(k) != want.get(k)))
        check('pivot output counts correct', not diff, 'differing: %s' % diff[:20])
    color, ncols, dups = (expected['color'], expected['ncols'], set(expected['dup_rows']))
    inv = layout[expected['sheet']]
    missing = ['%s%d' % (chr(64 + c), r) for r in sorted(dups) for c in range(1, ncols + 1) if inv['fills'].get((r, c)) != color]
    wrong = ['%s%d=%s' % (chr(64 + c), r, inv['fills'][r, c]) for r in sorted(dups) for c in range(1, ncols + 1) if inv['fills'].get((r, c)) not in (None, color)]
    check('duplicate rows A:F filled Yellow', not missing, 'missing: %s; other colors: %s' % (missing[:20], wrong[:10]))
    extra = []
    for sn in orig:
        info = layout.get(sn)
        if not info:
            continue
        on_dup = lambda r: sn == expected['sheet'] and r in dups
        extra += ['%s!R%dC%d' % (sn, r, c) for r, c in sorted(info['fills']) if not (on_dup(r) and (c <= ncols and info['fills'][r, c] == color or c > ncols))]
        extra += ['%s!row%d' % (sn, r) for r in sorted(info['row_fills']) if not on_dup(r)]
        extra += ['%s!cols%d-%d' % (sn, a, b) for a, b, _ in info['col_fills']]
    check('no other cell has a fill', not extra, 'extra: %s' % extra[:30])
    filters = [sn for sn, info in layout.items() if info['autofilter']]
    filters += [sn for sn in wb.sheetnames if wb[sn].auto_filter.ref]
    filters += [d for d in defined if d and 'FilterDatabase' in d]
    check('no AutoFilter left', not filters, repr(sorted(set(filters))))
    hidden = [r for r, d in wb[expected['sheet']].row_dimensions.items() if d.hidden]
    check('no hidden rows', not hidden, repr(hidden[:20]))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
