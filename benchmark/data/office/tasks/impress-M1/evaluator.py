import hashlib
import posixpath
import re
import zipfile
from pathlib import Path
from pptx import Presentation
from ... import content_guard
INITIAL = Path(__file__).resolve().parent / 'inputs' / 'Woodgrove_Atlas_SteerCo.pptx'
ALLOW = []

def texts(slide):
    t = ('\n'.join((p.text for p in sh.text_frame.paragraphs)) for sh in slide.shapes if sh.has_text_frame)
    return sorted((x for x in t if x.strip()))

def layout_names(path):
    with zipfile.ZipFile(path) as z:

        def target(part, kind):
            d, b = posixpath.split(part)
            rels = z.read(posixpath.join(d, '_rels', b + '.rels')).decode()
            for rel in re.findall('<Relationship [^>]*>', rels):
                if rel.find('/relationships/%s"' % kind) >= 0:
                    return posixpath.normpath(posixpath.join(d, re.search('Target="([^"]+)"', rel).group(1)))
            return None
        prels = z.read('ppt/_rels/presentation.xml.rels').decode()
        rid = {re.search('Id="([^"]+)"', r).group(1): re.search('Target="([^"]+)"', r).group(1) for r in re.findall('<Relationship [^>]*>', prels)}
        out = []
        for r in re.findall('<p:sldId [^>]*r:id="([^"]+)"', z.read('ppt/presentation.xml').decode()):
            lay = target(posixpath.normpath('ppt/' + rid[r]), 'slideLayout')
            m = re.search('<p:cSld name="([^"]*)"', z.read(lay).decode()) if lay else None
            out.append(m.group(1) if m else None)
        return out

def evaluate(result_paths, expected):
    path = result_paths['output']
    try:
        prs = Presentation(path)
        slides = [(texts(s), s._element.get('show') in ('0', 'false'), sum((1 for sh in s.shapes if not (sh.has_text_frame and (not sh.text_frame.text.strip()))))) for s in prs.slides]
        layouts = layout_names(path)
        assert len(layouts) == len(slides), 'slide list mismatch'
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
    known = {tuple(s['texts']): s['title'] for s in expected['slides'] + expected['outdated']}
    titles = [known.get(tuple(t)) for t, _, _ in slides]
    unmatched = [i + 1 for i, t in enumerate(titles) if t is None]
    check('every slide content unchanged', not unmatched, 'slides with changed text: %s' % unmatched)
    outdated = {s['title'] for s in expected['outdated']}
    left = [t for t in titles if t in outdated]
    check('superseded slides deleted', not left, 'still present: %r' % left)
    found = sorted((t for t in titles if t and t not in outdated))
    want = sorted(expected['order'])
    check('no current slide deleted or duplicated', found == want, 'missing %s; duplicated %s' % (sorted(set(want) - set(found)), sorted({t for t in found if found.count(t) > 1})))
    n_shapes = {s['title']: s['n_shapes'] for s in expected['slides'] + expected['outdated']}
    shape_diff = ['%s: %d (was %d)' % (t, n, n_shapes[t]) for t, (_, _, n) in zip(titles, slides) if t and n != n_shapes[t]]
    check('non-empty shape count per slide unchanged', not shape_diff, repr(shape_diff))
    check('slides in agenda order', titles == expected['order'], repr(titles))
    sections = set(expected['order']) - set(expected['title_slide_layout']) - {'Agenda'}
    bad = ['%s: %s' % (t, l) for t, l in zip(titles, layouts) if t in sections and l != 'Title, Content']
    check('section slides use Title, Content', not bad, repr(bad))
    bad = ['%s: %s' % (t, l) for t, l in zip(titles, layouts) if t in expected['title_slide_layout'] and l != 'Title Slide' or (t == 'Agenda' and l != 'Title, Content')]
    check('cover, Agenda and Thank You layouts unchanged', not bad, repr(bad))
    hidden = [t or 'slide %d' % (i + 1) for i, (t, (_, h, _)) in enumerate(zip(titles, slides)) if h]
    check('no slide hidden', not hidden, 'hidden: %r' % hidden)
    failed = [k['name'] for k in checks if not k['pass']]
    verdict = {'score': int(not failed), 'checks': checks}
    if failed:
        verdict['reason'] = '; '.join(failed)
    return verdict
