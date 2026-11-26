import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
DOCX_PARTS = re.compile('word/(document|header\\d*|footer\\d*|comments|footnotes|endnotes)\\.xml$')
PPTX_PARTS = re.compile('ppt/(slides/slide|notesSlides/notesSlide)\\d+\\.xml$')

def _value_text(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)

def xlsx_items(path):
    from openpyxl import load_workbook
    wb = load_workbook(path)
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None and _value_text(cell.value) != '':
                    out.append(('%s!%s' % (ws.title, cell.coordinate), _value_text(cell.value)))
    return out

def _paragraph_tokens(path, parts, para_tag, text_tag):
    out = []
    with zipfile.ZipFile(path) as z:
        for name in sorted((n for n in z.namelist() if parts.match(n))):
            root = ET.fromstring(z.read(name))
            for i, p in enumerate(root.iter(para_tag)):
                text = ''.join((t.text or '' for t in p.iter(text_tag)))
                out += [('%s#p%d' % (name, i), tok) for tok in text.split()]
    return out

def docx_items(path):
    return _paragraph_tokens(path, DOCX_PARTS, W + 'p', W + 't')

def pptx_items(path):
    return _paragraph_tokens(path, PPTX_PARTS, A + 'p', A + 't')
EXTRACTORS = {'.xlsx': xlsx_items, '.docx': docx_items, '.pptx': pptx_items}

def items(path):
    ext = Path(path).suffix.lower()
    if ext not in EXTRACTORS:
        raise ValueError('content_guard supports .xlsx/.docx/.pptx, not ' + ext)
    return EXTRACTORS[ext](path)

def _allowed(text, allow):
    for a in allow:
        if a.fullmatch(text) if isinstance(a, re.Pattern) else a == text:
            return True
    return False

def new_text(initial_path, saved_path, allow=()):
    initial = {t for _, t in items(initial_path)}
    hits, seen = ([], set())
    for where, text in items(saved_path):
        if text in seen or text in initial or _allowed(text, allow):
            continue
        if any((text in t for t in initial)):
            continue
        seen.add(text)
        hits.append({'where': where, 'text': text[:200]})
    return hits
