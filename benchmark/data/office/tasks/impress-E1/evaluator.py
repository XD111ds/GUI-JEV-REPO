import hashlib
from pathlib import Path
from pptx import Presentation
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Q4_Service_Review_Contoso.pptx'
ALLOW = []

def texts(slide):
    return sorted(('\n'.join((p.text for p in sh.text_frame.paragraphs)) for sh in slide.shapes if sh.has_text_frame))

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        slides = [(texts(s), s._element.get('show') in ('0', 'false'), len(s.shapes)) for s in prs.slides]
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
    by_texts = {tuple(s['texts']): s['title'] for s in expected['slides']}
    titles = [by_texts.get(tuple(t)) for t, _, _ in slides]
    unmatched = [i + 1 for i, t in enumerate(titles) if t is None]
    check('every slide content unchanged', not unmatched, 'slides with changed text: %s' % unmatched)
    found = sorted((t for t in titles if t))
    want = sorted((s['title'] for s in expected['slides']))
    check('no slide deleted or duplicated', len(slides) == expected['n_slides'] and found == want, '%d slides; missing %s; extra %s' % (len(slides), sorted(set(want) - set(found)), sorted((t for t in set(found) if found.count(t) > 1))))
    n_shapes = {s['title']: s['n_shapes'] for s in expected['slides']}
    shape_diff = ['%s: %d (was %d)' % (t, n, n_shapes[t]) for t, (_, _, n) in zip(titles, slides) if t and n != n_shapes[t]]
    check('shape count per slide unchanged', not shape_diff, repr(shape_diff))
    backup = set(expected['backup'])
    order = [t for t in titles if t not in backup]
    check('non-backup slides in agenda order', order == expected['order'], repr(order))
    hidden = sorted((t or 'slide %d' % (i + 1) for i, (t, (_, h, _)) in enumerate(zip(titles, slides)) if h))
    check('exactly the backup slides hidden', hidden == sorted(backup), 'hidden: %r' % hidden)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
