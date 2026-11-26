import datetime as dt
import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from openpyxl import load_workbook
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Sales_Report_Oct2026.xlsx'
ALLOW = []
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RNS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PNS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
BUILTIN_FMT = {0: 'General', 1: '0', 2: '0.00', 3: '#,##0', 4: '#,##0.00', 14: 'mm-dd-yy', 49: '@'}

def col_index(ref):
    n = 0
    for ch in re.match('[A-Z]+', ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n

def truthy(v):
    return v is not None and v not in ('0', 'false')

def read_layout(path):
    with zipfile.ZipFile(path) as z:
        styles = ET.fromstring(z.read('xl/styles.xml'))
        fmts = dict(BUILTIN_FMT)
        for nf in styles.iter(NS + 'numFmt'):
            fmts[int(nf.get('numFmtId'))] = nf.get('formatCode')
        bold = []
        for f in styles.find(NS + 'fonts').findall(NS + 'font'):
            b = f.find(NS + 'b')
            bold.append(b is not None and b.get('val', 'true') not in ('0', 'false'))
        xfs = []
        for xf in styles.find(NS + 'cellXfs').findall(NS + 'xf'):
            fid = int(xf.get('fontId', 0))
            xfs.append((fmts.get(int(xf.get('numFmtId', 0)), 'id%s' % xf.get('numFmtId')), bold[fid] if fid < len(bold) else False))

        def style_of(s):
            i = int(s or 0)
            return xfs[i] if i < len(xfs) else ('General', False)
        wbx = ET.fromstring(z.read('xl/workbook.xml'))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).iter(PNS + 'Relationship')}
        out = {}
        for sh in wbx.iter(NS + 'sheet'):
            target = rels[sh.get(RNS + 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            root = ET.fromstring(z.read(part))
            fmt_pr = root.find(NS + 'sheetFormatPr')
            info = {'cells': {}, 'widths': {}, 'hidden_rows': [], 'hidden_cols': [], 'pane': None, 'default_width': float(fmt_pr.get('defaultColWidth', 8.43)) if fmt_pr is not None else 8.43}
            pane = root.find('%ssheetViews/%ssheetView/%spane' % (NS, NS, NS))
            if pane is not None:
                info['pane'] = dict(pane.attrib)
            for col in root.iter(NS + 'col'):
                for c in range(int(col.get('min')), int(col.get('max')) + 1):
                    if col.get('width') is not None:
                        info['widths'][c] = float(col.get('width'))
                    if truthy(col.get('hidden')):
                        info['hidden_cols'].append(c)
            for row in root.iter(NS + 'row'):
                r = int(row.get('r'))
                if truthy(row.get('hidden')):
                    info['hidden_rows'].append(r)
                for c in row.iter(NS + 'c'):
                    info['cells'][r, col_index(c.get('r'))] = style_of(c.get('s'))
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

def is_hkd_2dp(code):
    first = (code or '').split(';')[0]
    return 'HK$' in first and re.search('0\\.00(?![0#])', first) is not None

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        wb = load_workbook(path)
        layout = read_layout(path)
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
        bad = [] if got is None else [i + 1 for i in range(max(len(got), len(values))) if (got[i] if i < len(got) else None) != (values[i] if i < len(values) else None)]
        check('values unchanged: ' + name, got is not None and (not bad), 'rows differing: %s' % bad[:20])
    sh = layout[expected['sheet']]
    ncols, nrows = (expected['ncols'], expected['nrows'])
    cell = lambda r, c: sh['cells'].get((r, c), ('General', False))
    letter = lambda c: chr(64 + c)
    not_bold = ['%s1' % letter(c) for c in range(1, ncols + 1) if not cell(1, c)[1]]
    check('header A1:H1 bold', not not_bold, 'not bold: %s' % not_bold)
    bold_data = ['%s%d' % (letter(c), r) for r in range(2, nrows + 1) for c in range(1, ncols + 1) if cell(r, c)[1]]
    check('data rows not bold', not bold_data, 'bold: %s' % bold_data[:20])
    pane = sh['pane'] or {}
    frozen = pane.get('state') in ('frozen', 'frozenSplit') and float(pane.get('ySplit', 0)) == 1 and (float(pane.get('xSplit', 0)) == 0)
    check('first row frozen (only)', frozen, repr(pane))
    cur = expected['currency_cols']
    wrong = ['%s%d=%s' % (letter(c), r, cell(r, c)[0]) for c in cur for r in range(2, nrows + 1) if not is_hkd_2dp(cell(r, c)[0])]
    check('Unit Price/Amount HK$ currency, 2 decimals', not wrong, 'wrong: %s' % wrong[:10])
    dcol = expected['date_col']
    want_date = expected['date_format'].lower()
    wrong = ['%s%d=%s' % (letter(dcol), r, cell(r, dcol)[0]) for r in range(2, nrows + 1) if cell(r, dcol)[0].replace('\\', '').lower() != want_date]
    check('Order Date format unchanged', not wrong, 'wrong: %s' % wrong[:10])
    other = [c for c in range(1, ncols + 1) if c not in cur and c != dcol]
    wrong = ['%s%d=%s' % (letter(c), r, cell(r, c)[0]) for c in other for r in range(2, nrows + 1) if cell(r, c)[0] != 'General']
    check('other columns keep General format', not wrong, 'wrong: %s' % wrong[:10])
    lo, hi = expected['width_tolerance']
    bad_w = []
    for col, ref in expected['optimal_widths'].items():
        w = sh['widths'].get(col_index(col), sh['default_width'])
        if not lo * ref <= w <= hi * ref:
            bad_w.append('%s=%.2f (optimal %.2f)' % (col, w, ref))
    check('columns A:H at optimal width', not bad_w, 'off: %s' % bad_w)
    notes = layout.get('Notes')
    nw = notes['widths'].get(1, notes['default_width']) if notes else None
    check('Notes column A width unchanged', nw is not None and abs(nw - 60) < 1.0, repr(nw))
    hidden = {sn: (info['hidden_rows'], info['hidden_cols']) for sn, info in layout.items() if info['hidden_rows'] or info['hidden_cols']}
    check('no hidden rows or columns', not hidden, repr(hidden))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
