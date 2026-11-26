import hashlib
from pathlib import Path
from pptx import Presentation
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Tailspin_2027_Roadmap.pptx'
ALLOW = []

def info(slide):
    shapes = [sh for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
    texts = sorted(('\n'.join((p.text for p in sh.text_frame.paragraphs)) for sh in shapes))
    paras = [[p.text.strip() for p in sh.text_frame.paragraphs if p.text.strip()] for sh in shapes]
    return {'texts': texts, 'paras': paras, 'hidden': slide._element.get('show') in ('0', 'false')}

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        slides = [info(s) for s in prs.slides]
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
    known = {tuple(s['texts']): s['title'] for s in expected['slides'] + expected['agenda']}
    sections = expected['sections']
    names = []
    for s in slides:
        if tuple(s['texts']) in known:
            names.append(known[tuple(s['texts'])])
        elif s['paras'] == [sections]:
            names.append(None)
        else:
            names.append('?')
    bad = [i + 1 for i, n in enumerate(names) if n == '?']
    check('every slide content unchanged (summary lists exactly the six sections)', not bad, 'unrecognised slides: %s' % ['%d: %r' % (i, slides[i - 1]['paras']) for i in bad])
    check('old Agenda slide deleted', expected['removed'][0] not in names, repr(names))
    check('exactly one summary slide', names.count(None) == 1, '%d summary slides' % names.count(None))
    found = sorted((n for n in names if n not in (None, '?', expected['removed'][0])))
    want = sorted((s['title'] for s in expected['slides']))
    check('no other slide deleted or duplicated', found == want, 'missing %s; duplicated %s' % (sorted(set(want) - set(found)), sorted({n for n in found if found.count(n) > 1})))
    check('final order: cover, summary, sections, Thank You, appendix A-C', names == expected['order'], repr(names))
    hidden = sorted((n if n else 'summary' for n, s in zip(names, slides) if s['hidden']))
    check('exactly the appendix slides hidden', hidden == sorted(expected['appendix']), 'hidden: %r' % hidden)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
