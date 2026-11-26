import hashlib
import posixpath
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Staff_Survey_2026.xlsx'
ALLOW = []
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
C = '{http://schemas.openxmlformats.org/drawingml/2006/chart}'
XDR = '{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}'
OTHER_TYPES = ('barChart', 'bar3DChart', 'lineChart', 'line3DChart', 'areaChart', 'area3DChart', 'scatterChart', 'radarChart', 'doughnutChart', 'bubbleChart', 'stockChart', 'surfaceChart', 'surface3DChart')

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

def read_charts(path):
    out = []
    with zipfile.ZipFile(path) as z:
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        wrels = _rels(z, 'xl/workbook.xml')
        for sh in wbx.iter(NS + 'sheet'):
            part = wrels[sh.get(RNS + 'id')][1]
            for typ, target in _rels(z, part).values():
                if typ != 'drawing':
                    continue
                drels = _rels(z, target)
                droot = ET.fromstring(z.read(target))
                for anchor in list(droot):
                    frm = anchor.find(XDR + 'from')
                    for gf in anchor.iter('{http://schemas.openxmlformats.org/drawingml/2006/chart}chart'):
                        rid = gf.get(RNS + 'id')
                        if rid in drels:
                            out.append({'sheet': sh.get('name'), 'row': int(frm.find(XDR + 'row').text) if frm is not None else None, 'col': int(frm.find(XDR + 'col').text) if frm is not None else None, 'root': ET.fromstring(z.read(drels[rid][1]))})
    return out

def chart_info(root):
    pies = [e for tag in ('pieChart', 'pie3DChart', 'ofPieChart') for e in root.iter(C + tag)]
    others = [e for tag in OTHER_TYPES for e in root.iter(C + tag)]
    series = []
    for ser in root.iter(C + 'ser'):
        cats = [v.text for v in ser.findall(C + 'cat//' + C + 'pt/' + C + 'v')]
        vals = []
        for v in ser.findall(C + 'val//' + C + 'pt/' + C + 'v'):
            try:
                vals.append(float(v.text))
            except (TypeError, ValueError):
                vals.append(None)
        refs = [f.text for f in ser.iter(C + 'f')]
        d = ser.find(C + 'dLbls')
        sp = d.find(C + 'showPercent') if d is not None else None
        series.append({'cats': cats, 'vals': vals, 'refs': refs, 'percent': sp is not None and sp.get('val') in ('1', 'true')})
    chart_lvl = [d.find(C + 'showPercent') for p in pies for d in p.findall(C + 'dLbls')]
    if any((s is not None and s.get('val') in ('1', 'true') for s in chart_lvl)):
        for s in series:
            s['percent'] = True
    return {'pie': bool(pies) and (not others), 'series': series}

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        wb = load_workbook(path)
        charts = read_charts(path)
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path, allow=ALLOW)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': str(detail)[:600]})
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    check('sheet list', wb.sheetnames == expected['sheets'], repr(wb.sheetnames))
    for name, values in expected['values'].items():
        got = [list(r) for r in wb[name].iter_rows(values_only=True)] if name in wb.sheetnames else None

        def trim(rows):
            rows = [list(r) for r in rows]
            for r in rows:
                while r and r[-1] is None:
                    r.pop()
            while rows and (not rows[-1]):
                rows.pop()
            return rows
        check('values unchanged: ' + name, got is not None and trim(got) == trim(values), 'differs' if got is not None else 'missing')
    check('exactly %d charts, all on the Survey sheet' % len(expected['blocks']), len(charts) == len(expected['blocks']) and all((c['sheet'] == 'Survey' for c in charts)), repr([(c['sheet'], c['row'], c['col']) for c in charts]))
    used = set()
    for k, b in enumerate(expected['blocks'], start=1):
        here = [c for c in charts if c['sheet'] == 'Survey' and c['row'] is not None and (b['title_row'] <= c['row'] + 1 <= b['end_row'])]
        tag = 'Q%d' % k
        check('%s: exactly one chart with its top edge in rows %d-%d' % (tag, b['title_row'], b['end_row']), len(here) == 1, repr([(c['row'] + 1, c['col']) for c in here]))
        if len(here) != 1:
            continue
        c = here[0]
        used.add(id(c))
        check('%s: left edge in column E or further right' % tag, c['col'] >= 4, 'col index %s' % c['col'])
        info = chart_info(c['root'])
        check('%s: pie chart' % tag, info['pie'], 'pie=%s' % info['pie'])
        ser = info['series']
        data_ok = len(ser) == 1 and ser[0]['cats'] == b['options'] and (len(ser[0]['vals']) == len(b['counts'])) and all((v is not None and abs(v - n) < 1e-09 for v, n in zip(ser[0]['vals'], b['counts']))) and all(('Survey' in f for f in ser[0]['refs'] if f and '!' in f))
        check('%s: data = its answer options and Responses' % tag, data_ok, repr([(s['cats'], s['vals'], s['refs']) for s in ser])[:400])
        check('%s: percentage data labels' % tag, ser and all((s['percent'] for s in ser)), repr([s['percent'] for s in ser]))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
