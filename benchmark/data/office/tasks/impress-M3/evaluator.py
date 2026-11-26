import hashlib
from pathlib import Path
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Fabrikam_Q3_Ops_Dashboard.pptx'
ALLOW = []
TITLES = (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)

def shapes_of(slide):
    out = []
    for sh in slide.shapes:
        kind = 'picture' if sh.shape_type == 13 else 'title' if sh.is_placeholder and sh.placeholder_format.type in TITLES else 'text'
        text = sh.text_frame.text if sh.has_text_frame else None
        if kind == 'text' and (not (text or '').strip()):
            continue
        out.append({'kind': kind, 'text': text, 'geom': [int(sh.left or 0), int(sh.top or 0), int(sh.width or 0), int(sh.height or 0)]})
    return out

def key(s):
    return (s['kind'], s['text'])

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        slides = [{'title': s.shapes.title.text if s.shapes.title is not None else None, 'shapes': shapes_of(s), 'hidden': s._element.get('show') in ('0', 'false')} for s in prs.slides]
    except Exception as exc:
        return {'score': 0, 'reason': 'output_unreadable', 'checks': [{'name': 'readable', 'pass': False, 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}]}
    checks = []
    hits = content_guard.new_text(INITIAL, path, allow=ALLOW)
    checks.append({'name': 'no new text', 'pass': not hits, 'detail': repr(hits[:20])})
    if hits:
        return {'score': 0, 'reason': 'new_text', 'new_text': hits, 'checks': checks}

    def check(name, ok, detail=''):
        checks.append({'name': name, 'pass': bool(ok), 'detail': detail})
    tol, half = (expected['tol'], expected['slide_width'] / 2)
    check('saved', hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected['input_sha256'], 'file bytes differ from the generated input')
    titles = [s['title'] for s in slides]
    check('slides and order unchanged', titles == expected['order'], repr(titles))
    want = {s['title']: s for s in expected['slides']}
    content, centred, kept = ([], [], [])
    for s in slides:
        exp = want.get(s['title'])
        if exp is None:
            continue
        got = sorted((key(x) for x in s['shapes']))
        if got != sorted((key(x) for x in exp['shapes'])):
            content.append('%s: %r' % (s['title'], got))
            continue
        by_key = {key(x): x['geom'] for x in s['shapes']}
        for x in exp['shapes']:
            g, e = (by_key[key(x)], x['geom'])
            label = '%s / %s' % (s['title'], x['text'][:20] if x['text'] else x['kind'])
            movable = s['title'] in expected['chart_slides'] and (x['kind'] == 'picture' or x['text'] == expected['captions'][s['title']])
            if movable:
                cx = g[0] + g[2] / 2
                if abs(cx - half) > tol:
                    centred.append('%s: centre %.2f in, slide centre %.2f in' % (label, cx / 914400, half / 914400))
                if any((abs(a - b) > tol for a, b in zip(g[1:], e[1:]))):
                    kept.append('%s: top/size %r -> %r' % (label, e[1:], g[1:]))
            elif any((abs(a - b) > tol for a, b in zip(g, e))):
                kept.append('%s: %r -> %r' % (label, e, g))
    check('every slide content unchanged', not content, repr(content))
    check('chart pictures and captions centred horizontally', not centred, repr(centred))
    check('no vertical move or resize; other objects unchanged', not kept, repr(kept))
    hidden = [s['title'] for s in slides if s['hidden']]
    check('no slide hidden', not hidden, repr(hidden))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
