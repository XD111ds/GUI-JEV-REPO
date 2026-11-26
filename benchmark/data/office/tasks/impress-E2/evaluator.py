import hashlib
from pathlib import Path
from pptx import Presentation
from pptx.oxml.ns import qn
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Supervisor_Onboarding_Week1.pptx'
ALLOW = []

def master_default(prs, style):
    tx = prs.slide_masters[0]._element.find(qn('p:txStyles'))
    d = tx.find(qn('p:' + style)).find(qn('a:lvl1pPr')).find(qn('a:defRPr')) if tx is not None else None
    size = int(d.get('sz')) / 100 if d is not None and d.get('sz') else 18.0
    bold = d is not None and d.get('b') in ('1', 'true')
    return (size, bold)

def chars(tf, default):
    out = []
    for i, p in enumerate(tf.paragraphs):
        if i:
            out.append(('\n', None, None))
        for r in p.runs:
            size = r.font.size.pt if r.font.size is not None else default[0]
            bold = r.font.bold if r.font.bold is not None else default[1]
            out += [(c, float(size), bool(bold)) for c in r.text]
    return out

def expected_chars(runs):
    out = []
    for text, size, bold in runs:
        out += [(c, float(size), bool(bold)) for c in text]
    return out

def strip_breaks(seq):
    return [c for c in seq if c[0] != '\n']

def texts(slide):
    return sorted(('\n'.join((p.text for p in sh.text_frame.paragraphs)) for sh in slide.shapes if sh.has_text_frame))

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        tdef, bdef = (master_default(prs, 'titleStyle'), master_default(prs, 'bodyStyle'))
        slides = []
        for s in prs.slides:
            title = s.shapes.title
            body = [sh for sh in s.shapes if sh.has_text_frame and (title is None or sh.shape_id != title.shape_id)]
            slides.append({'title': title.text_frame.text if title is not None else None, 'texts': texts(s), 'n_shapes': len(s.shapes), 'title_chars': chars(title.text_frame, tdef) if title is not None else [], 'body_chars': chars(body[0].text_frame, bdef) if body else []})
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
    want = expected['slides']
    same_deck = len(slides) == len(want) and all((g['texts'] == w['texts'] for g, w in zip(slides, want)))
    check('slides, order and text unchanged', same_deck, '%d slides; titles %r' % (len(slides), [g['title'] for g in slides]))
    if not same_deck:
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}
    shape_diff = [(i + 1, g['n_shapes'], w['n_shapes']) for i, (g, w) in enumerate(zip(slides, want)) if g['n_shapes'] != w['n_shapes']]
    check('shape count per slide unchanged', not shape_diff, repr(shape_diff))
    tsize, tbold = (float(expected['target_size']), bool(expected['target_bold']))
    bad_titles = []
    for i, g in enumerate(slides[1:], start=2):
        wrong = sorted({(sz, b) for c, sz, b in g['title_chars'] if c.strip() and (sz, b) != (tsize, tbold)})
        if wrong:
            bad_titles.append('slide %d %r: %r' % (i, g['title'], wrong))
    check('titles of slides 2-%d are %g pt bold' % (len(slides), tsize), not bad_titles, '; '.join(bad_titles))
    cover = slides[0]
    cover_ok = strip_breaks(cover['title_chars']) == expected_chars(want[0]['title_runs']) and strip_breaks(cover['body_chars']) == expected_chars(want[0]['body_runs'])
    check('cover title and subtitle formatting unchanged', cover_ok, 'title %r; subtitle %r' % (sorted({c[1:] for c in cover['title_chars'] if c[1] is not None}), sorted({c[1:] for c in cover['body_chars'] if c[1] is not None})))
    bad_body = ['slide %d' % i for i, (g, w) in enumerate(zip(slides, want), start=1) if i > 1 and strip_breaks(g['body_chars']) != expected_chars(w['body_runs'])]
    check('body text size and weight unchanged', not bad_body, ', '.join(bad_body))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
