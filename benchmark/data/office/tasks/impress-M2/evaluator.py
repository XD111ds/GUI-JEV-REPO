import hashlib
import re
from pathlib import Path
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Northwind_Q3_QBR.pptx'
MONTHS = 'January|February|March|April|May|June|July|August|September|October|November|December'
DAYS = 'Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday'
ALLOW = [re.compile('[0-9/.,:-]+'), re.compile('(%s|%s|%s|%s)[,.]?' % (MONTHS, DAYS, '|'.join((m[:3] for m in MONTHS.split('|'))), '|'.join((d[:3] for d in DAYS.split('|')))))]
FOOTER_PH = {PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER}
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
DATE_TYPE = 'datetime3'

def is_footer(sh):
    return sh.is_placeholder and sh.placeholder_format.type in FOOTER_PH

def master_kind(master, expected):
    xml = master._element
    bg = [e.get('val', '').upper() for e in xml.iter(A + 'srgbClr') if e.getparent().getparent().tag.endswith('bgPr')]
    band = any((e.get('val', '').upper() == expected['brand_band'] for e in xml.iter(A + 'srgbClr')))
    if expected['legacy_bg'] in bg:
        return 'legacy'
    return 'brand' if band and bg in ([], ['FFFFFF']) else 'other'

def slide_info(slide, expected):
    body = [sh for sh in slide.shapes if not is_footer(sh)]
    t = ('\n'.join((p.text for p in sh.text_frame.paragraphs)) for sh in body if sh.has_text_frame)
    fields = {}
    for sh in slide.shapes:
        if is_footer(sh):
            kind = sh.placeholder_format.type
            fl = [f.get('type') for f in sh._element.iter(A + 'fld')]
            fields[kind] = (fl, sh.text_frame.text.strip() if sh.has_text_frame else '')
    return {'texts': sorted((x for x in t if x.strip())), 'n_shapes': sum((1 for sh in body if not (sh.has_text_frame and (not sh.text_frame.text.strip())))), 'hidden': slide._element.get('show') in ('0', 'false'), 'layout': slide.slide_layout.name, 'master': master_kind(slide.slide_layout.slide_master, expected), 'master_part': str(slide.slide_layout.slide_master.part.partname), 'fields': fields}

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        slides = [slide_info(s, expected) for s in prs.slides]
        masters = [master_kind(m, expected) for m in prs.slide_masters]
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
    known = {tuple(s['texts']): s for s in expected['slides']}
    titles = [known[tuple(s['texts'])]['title'] if tuple(s['texts']) in known else None for s in slides]
    check('every slide content unchanged', None not in titles, 'slides with changed text: %s' % [i + 1 for i, t in enumerate(titles) if t is None])
    check('slide set and order unchanged', titles == expected['order'], repr(titles))
    n_shapes = {s['title']: s['n_shapes'] for s in expected['slides']}
    diff = ['%s: %d (was %d)' % (t, s['n_shapes'], n_shapes[t]) for t, s in zip(titles, slides) if t and s['n_shapes'] != n_shapes[t]]
    check('shape count per slide unchanged (footer fields not counted)', not diff, repr(diff))
    bad = ['%s: %s' % (t or i + 1, s['master']) for i, (t, s) in enumerate(zip(titles, slides)) if s['master'] != 'brand']
    check('every slide uses the brand master', not bad, repr(bad))
    title_masters = {s['master_part'] for t, s in zip(titles, slides) if t in expected['title_slide_layout']}
    content_masters = {s['master_part'] for t, s in zip(titles, slides) if t not in expected['title_slide_layout']}
    check('cover and Thank You keep the Title Slide master', len(title_masters) == 1 and (not title_masters & content_masters), 'title slides on %s, content slides on %s' % (sorted(title_masters), sorted(content_masters)))
    check('old 2024 master removed from the file', 'legacy' not in masters, 'masters: %r' % masters)
    bad = ['%s: %s' % (t or i + 1, s['layout']) for i, (t, s) in enumerate(zip(titles, slides)) if s['layout'] != ('Title Slide' if t in expected['title_slide_layout'] else 'Title, Content')]
    check('layouts unchanged', not bad, repr(bad))
    bad = []
    for i, (t, s) in enumerate(zip(titles, slides)):
        f = s['fields']
        num = f.get(PP_PLACEHOLDER.SLIDE_NUMBER, ([], ''))
        date = f.get(PP_PLACEHOLDER.DATE, ([], ''))
        if t in expected['no_footer']:
            if num[1] or date[1] or num[0] or date[0]:
                bad.append('%s: has number/date %r %r' % (t, num, date))
        elif 'slidenum' not in num[0] or date[0] != [DATE_TYPE]:
            bad.append('%s: number %r date %r' % (t or i + 1, num, date))
    check('slide number + variable long date on slides 2-8 only', not bad, repr(bad))
    ftr = ['%s: %r' % (t or i + 1, s['fields'][PP_PLACEHOLDER.FOOTER][1]) for i, (t, s) in enumerate(zip(titles, slides)) if s['fields'].get(PP_PLACEHOLDER.FOOTER, ([], ''))[1]]
    check('no footer text added', not ftr, repr(ftr))
    hidden = [t or i + 1 for i, (t, s) in enumerate(zip(titles, slides)) if s['hidden']]
    check('no slide hidden', not hidden, repr(hidden))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
