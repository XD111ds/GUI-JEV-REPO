import hashlib
from pathlib import Path
from pptx import Presentation
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Fabrikam_Capabilities_Contoso.pptx'
ALLOW = []
FIX = 18000

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        slides = [[{'text': sh.text_frame.text if sh.has_text_frame else None, 'geom': [int(sh.left), int(sh.top), int(sh.width), int(sh.height)]} for sh in s.shapes] for s in prs.slides]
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
    titles = [next((x['text'] for x in g if x['text'] == w['title']), None) for g, w in zip(slides, want)]
    same_deck = len(slides) == expected['n_slides'] and titles == [w['title'] for w in want]
    check('same slides in the same order', same_deck, '%d slides; titles found %r' % (len(slides), titles))
    if not same_deck:
        failed = [k['name'] for k in checks if not k['pass']]
        return {'score': 0, 'reason': '; '.join(failed), 'checks': checks}
    left_over, missing, moved, unknown = ([], [], [], [])
    for i, (g, w) in enumerate(zip(slides, want), start=1):
        now = {}
        for x in g:
            now.setdefault(x['text'], []).append(x['geom'])
        keep = {x['text']: x['geom'] for x in w['keep']}
        for t in w['remove']:
            if t in now:
                left_over.append('slide %d: %r' % (i, t[:40]))
        for t, geom in keep.items():
            if t not in now:
                missing.append('slide %d: %r' % (i, (t or '')[:40]))
            elif len(now[t]) != 1 or any((abs(a - b) > FIX for a, b in zip(now[t][0], geom))):
                moved.append('slide %d: %r now %r (was %r)' % (i, (t or '')[:40], now[t], geom))
        for t in now:
            if t not in keep and t not in w['remove']:
                unknown.append('slide %d: %r' % (i, (t or '')[:40]))
                if t and any((t in r for r in expected['remove_texts'])):
                    left_over.append('slide %d: %r (text partly deleted, object still there)' % (i, t[:40]))
    check('internal stamps and employee contact boxes deleted', not left_over, '; '.join(left_over))
    check('every other object kept with its text', not missing and (not unknown), 'missing %s; changed/unknown %s' % (missing, unknown))
    check('kept objects not moved, resized or duplicated', not moved, '; '.join(moved))
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
