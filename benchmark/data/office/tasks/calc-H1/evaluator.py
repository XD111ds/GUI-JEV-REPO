import datetime as dt
import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Q3_Sales_Review.xlsx'
ALLOW = ['Sum - Revenue', 'Total Result', 'Data', '- multiple -', '- all -', 'Filter', re.compile('-?\\d+(\\.\\d+)?(E[-+]?\\d+)?')]
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
C = '{http://schemas.openxmlformats.org/drawingml/2006/chart}'
TOL = 0.011

def _rels(z, part):
    d, b = posixpath.split(part)
    rp = posixpath.join(d, '_rels', b + '.rels')
    if rp not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(rp)).iter(PNS + 'Relationship'):
        t = r.get('Target')
        out[r.get('Id')] = (r.get('Type').rsplit('/', 1)[-1], t.lstrip('/') if t.startswith('/') else posixpath.normpath(posixpath.join(d, t)))
    return out

def _items_text(si):
    out = []
    for e in si:
        tag = e.tag.replace(NS, '')
        out.append(e.get('v') if tag != 'm' else None)
    return out

def read_package(path):
    with zipfile.ZipFile(path) as z:
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        wrels = _rels(z, 'xl/workbook.xml')
        caches = {}
        pcs = wbx.find(NS + 'pivotCaches')
        for pc in pcs if pcs is not None else []:
            part = wrels[pc.get(RNS + 'id')][1]
            root = ET.fromstring(z.read(part))
            src = root.find(NS + 'cacheSource/' + NS + 'worksheetSource')
            fields = []
            for cf in root.iter(NS + 'cacheField'):
                si = cf.find(NS + 'sharedItems')
                fields.append((cf.get('name'), _items_text(si) if si is not None else []))
            caches[pc.get('cacheId')] = {'sheet': src.get('sheet') if src is not None else None, 'ref': src.get('ref') if src is not None else None, 'fields': fields}
        sheets, pivots, charts = ([], [], [])
        for sh in wbx.iter(NS + 'sheet'):
            name, part = (sh.get('name'), wrels[sh.get(RNS + 'id')][1])
            sheets.append((name, part))
            for typ, target in _rels(z, part).values():
                if typ == 'pivotTable':
                    pt = ET.fromstring(z.read(target))
                    cache = caches.get(pt.get('cacheId'))
                    fnames = [f[0] for f in cache['fields']] if cache else []

                    def fname(i):
                        i = int(i)
                        return 'Data' if i < 0 else fnames[i] if i < len(fnames) else '?'
                    visible = {}
                    for i, pf in enumerate(pt.iter(NS + 'pivotField')):
                        items = pf.find(NS + 'items')
                        if items is None or not cache or i >= len(cache['fields']):
                            continue
                        shared = cache['fields'][i][1]
                        vis = []
                        for it in items.findall(NS + 'item'):
                            if it.get('x') is None or it.get('h') in ('1', 'true'):
                                continue
                            x = int(it.get('x'))
                            vis.append(shared[x] if x < len(shared) else None)
                        visible[fnames[i]] = vis
                    pages = []
                    for pgf in pt.iter(NS + 'pageField'):
                        nm = fname(pgf.get('fld'))
                        pages.append(nm)
                        if pgf.get('item') is not None and cache:
                            shared = cache['fields'][int(pgf.get('fld'))][1]
                            visible[nm] = [shared[int(pgf.get('item'))]]
                    data = [(fname(df.get('fld')), df.get('subtotal') or 'sum') for df in pt.iter(NS + 'dataField')]
                    loc = pt.find(NS + 'location')
                    pivots.append({'sheet': name, 'location': loc.get('ref') if loc is not None else None, 'cache_sheet': cache and cache['sheet'], 'cache_ref': cache and cache['ref'], 'rows': [fname(f.get('x')) for f in pt.findall(NS + 'rowFields/' + NS + 'field')], 'cols': [fname(f.get('x')) for f in pt.findall(NS + 'colFields/' + NS + 'field')], 'pages': pages, 'data': data, 'visible': visible})
                elif typ == 'drawing':
                    for typ2, target2 in _rels(z, target).values():
                        if typ2 == 'chart':
                            charts.append({'sheet': name, 'part': target2, 'root': ET.fromstring(z.read(target2))})
    return {'sheets': sheets, 'pivots': pivots, 'charts': charts}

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

def _ref_box(ref):
    m = re.fullmatch('\\$?([A-Z]+)\\$?(\\d+)(?::\\$?([A-Z]+)\\$?(\\d+))?', ref or '')
    if not m:
        return None

    def col(s):
        n = 0
        for ch in s:
            n = n * 26 + ord(ch) - 64
        return n
    c1, r1 = (col(m.group(1)), int(m.group(2)))
    c2, r2 = (col(m.group(3)), int(m.group(4))) if m.group(3) else (c1, r1)
    return (r1, c1, r2, c2)

def check_pivot(p, spec, ws, universe_items):
    out = []
    out.append(('source is Sales!A1:H73', p['cache_sheet'] == 'Sales' and (p['cache_ref'] or '').replace('$', '') == 'A1:H73', '%s!%s' % (p['cache_sheet'], p['cache_ref'])))
    out.append(('row field %s' % spec['row'], p['rows'] == [spec['row']], repr(p['rows'])))
    out.append(('column field %s' % spec['col'], [c for c in p['cols'] if c != 'Data'] == [spec['col']], repr(p['cols'])))
    out.append(('filter field %s' % spec['page'], p['pages'] == [spec['page']], repr(p['pages'])))
    out.append(('data field = Sum of %s only' % spec['data'], p['data'] == [(spec['data'], 'sum')], repr(p['data'])))
    for field, want in spec['visible'].items():
        got = p['visible'].get(field)
        out.append(('visible %s items' % field, got is not None and sorted(got) == sorted(want), repr(got)))
    box = _ref_box(p['location'])
    if box is None:
        out.append(('rendered output', False, 'location %r' % p['location']))
        return out
    r1, c1, r2, c2 = box
    total = ws.cell(row=r2, column=c2).value
    out.append(('rendered grand total', isinstance(total, (int, float)) and abs(total - spec['grand_total']) <= TOL, 'got %r want %r' % (total, spec['grand_total'])))
    labels = [ws.cell(row=r, column=c1).value for r in range(r1, r2 + 1)]
    want_rows = spec['visible'][spec['row']]
    universe = set(universe_items)
    out.append(('rendered row labels', {x for x in labels if x in universe} == set(want_rows), repr(labels)))
    return out

def chart_series(root):
    out = []
    for ser in root.iter(C + 'ser'):
        name = ''.join((v.text or '' for v in ser.findall(C + 'tx//' + C + 'v')))
        cats = [v.text for v in ser.findall(C + 'cat//' + C + 'pt/' + C + 'v')]
        vals = []
        for v in ser.findall(C + 'val//' + C + 'pt/' + C + 'v'):
            try:
                vals.append(float(v.text))
            except (TypeError, ValueError):
                vals.append(None)
        out.append((name, cats, vals))
    return out

def check_chart(ch, spec):
    out = []
    root = ch['root']
    bars = [e for tag in ('barChart', 'bar3DChart') for e in root.iter(C + tag)]
    others = [e for tag in ('lineChart', 'pieChart', 'areaChart', 'scatterChart', 'radarChart', 'doughnutChart', 'pie3DChart', 'line3DChart', 'area3DChart', 'bubbleChart', 'stockChart', 'ofPieChart') for e in root.iter(C + tag)]
    dirs = [b.find(C + 'barDir').get('val') if b.find(C + 'barDir') is not None else 'col' for b in bars]
    out.append(('chart type is column', bars and (not others) and all((d == 'col' for d in dirs)), 'barDir %s, other types %d' % (dirs, len(others))))
    cells = spec['cells']
    rows, cols = (spec['visible'][spec['row']], spec['visible'][spec['col']])
    series = chart_series(root)
    names = sorted((s[0] for s in series))
    ok = False
    if names == sorted(cols):
        ok = all((sorted(s[1]) == sorted(rows) and len(s[2]) == len(s[1]) and all((v is not None and abs(v - cells.get('%s|%s' % (cat, s[0]), 0.0)) <= TOL for cat, v in zip(s[1], s[2]))) for s in series))
    elif names == sorted(rows):
        ok = all((sorted(s[1]) == sorted(cols) and len(s[2]) == len(s[1]) and all((v is not None and abs(v - cells.get('%s|%s' % (s[0], cat), 0.0)) <= TOL for cat, v in zip(s[1], s[2]))) for s in series))
    out.append(('chart data = regional pivot table (no totals)', ok, repr([(s[0], s[1], s[2]) for s in series])[:600]))
    show = []
    for ser in root.iter(C + 'ser'):
        d = ser.find(C + 'dLbls')
        sv = d.find(C + 'showVal') if d is not None else None
        show.append(sv is not None and sv.get('val') in ('1', 'true'))
    chart_lvl = [d.find(C + 'showVal') for b in bars for d in b.findall(C + 'dLbls')]
    chart_on = any((s is not None and s.get('val') in ('1', 'true') for s in chart_lvl))
    out.append(('value data labels on all series', series and (all(show) or (chart_on and (not any((ser.find(C + 'dLbls') is not None and ser.find(C + 'dLbls/' + C + 'showVal') is not None and (ser.find(C + 'dLbls/' + C + 'showVal').get('val') in ('0', 'false')) for ser in root.iter(C + 'ser')))))), repr(show)))
    lp = root.find('.//' + C + 'legend/' + C + 'legendPos')
    out.append(('legend at the bottom', lp is not None and lp.get('val') == 'b', lp.get('val') if lp is not None else 'no legend'))
    return out

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        wb = load_workbook(path)
        pkg = read_package(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path, allow=ALLOW)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': str(detail)[:800]})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    orig = expected['sheets']
    names = wb.sheetnames
    check('original sheets kept in order', [n for n in names if n in orig] == orig, repr(names))
    new = [n for n in names if n not in orig]
    check('exactly two new sheets', len(new) == 2, repr(new))
    for name, values in expected['values'].items():
        got = norm_values(wb[name]) if name in names else None
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(values))) if (got[i] if i < len(got) else None) != (values[i] if i < len(values) else None)]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    pivots = pkg['pivots']
    check('exactly two pivot tables', len(pivots) == 2, repr([(p['sheet'], p['rows'], p['cols']) for p in pivots]))
    check('pivot tables on two different new sheets', len({p['sheet'] for p in pivots}) == len(pivots) and all((p['sheet'] in new for p in pivots)), repr([p['sheet'] for p in pivots]))
    header = expected['header']
    found = {}
    for key in ('pivot_a', 'pivot_b'):
        spec = expected[key]
        cand = [p for p in pivots if p['rows'] == [spec['row']]]
        if len(cand) != 1:
            check('%s (rows %s) present' % (key, spec['row']), False, repr([p['rows'] for p in pivots]))
            continue
        found[key] = cand[0]
        col = header.index(spec['row'])
        universe = {row[col] for row in expected['values']['Sales'][1:]}
        for n, ok, d in check_pivot(cand[0], spec, wb[cand[0]['sheet']], universe):
            check('%s: %s' % (key, n), ok, d)
    charts = pkg['charts']
    check('exactly one chart in the workbook', len(charts) == 1, repr([(c['sheet'], c['part']) for c in charts]))
    if charts and 'pivot_b' in found:
        ch = charts[0]
        check('chart is on the regional pivot sheet', ch['sheet'] == found['pivot_b']['sheet'], ch['sheet'])
        for n, ok, d in check_chart(ch, expected['pivot_b']):
            check('chart: ' + n, ok, d)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
