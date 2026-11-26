import json
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from .paths import ROOT
from .readback_2 import RENDER_NAME, REPORT_NAME, references, sha256
from .media import timeline, verdict, video
from .paths import EvaluationError


def evaluate(task_id, outputs):
    outputs = Path(outputs)
    checks = {}
    details = {}
    goals = json.loads((ROOT / 'tasks' / task_id / 'scoring' / 'goals.json').read_text())
    required = ['initial.mlt', 'initial.mp4', REPORT_NAME, RENDER_NAME]
    missing = [n for n in required if not (outputs / n).is_file()]
    if missing:
        return verdict({'required_outputs': False}, {'missing': missing})
    try:
        saved = (outputs / 'initial.mlt').read_bytes()
        report = json.loads((outputs / REPORT_NAME).read_text())
        _, refs, errors = references(task_id, saved)
        checks['assets_intact'] = not errors and bool(refs) and (report.get('references_valid') is True) and all(({a['name']: a['sha256'] for a in report.get('assets', [])}.get(r['name']) == r['expected_sha256'] for r in refs))
        checks['project_export_readback_bound'] = report.get('project_sha256') == sha256(saved) and report.get('export_sha256') == sha256((outputs / 'initial.mp4').read_bytes()) and (report.get('render_sha256') == sha256((outputs / RENDER_NAME).read_bytes()))
        root, nodes, tracks, profile = timeline(outputs / 'initial.mlt')
        checks['project_profile'] = profile is not None and [int(profile.get(k)) for k in ['width', 'height']] == [1280, 720] and (int(profile.get('frame_rate_den')) > 0) and (int(profile.get('frame_rate_num')) == 30 * int(profile.get('frame_rate_den')))
        visible = [t for t in tracks if not t['disabled'] and t['entries']]
        actual_source = []
        if len(visible) == 1:
            for e in visible[0]['entries']:
                actual_source.extend(((e['resource'], i) for i in range(e['in'], e['out'] + 1)))
        expected = [(name, i) for name, start, end in goals['segments'] for i in range(start, end + 1)]
        checks['source_order_frames_and_no_gaps'] = len(visible) == 1 and visible[0]['frames'] == 300 and (actual_source == expected)
        size, rate, actual = video(outputs / 'initial.mp4')
        gs, gr, gold = video(ROOT / 'tasks' / task_id / 'scoring' / 'gold.mp4')
        rs, rr, render = video(outputs / RENDER_NAME)
        if gs != [1280, 720] or gr != 30 or len(gold) != goals['frames']:
            raise EvaluationError('Authoring reference profile invalid')
        checks['export_and_render_profile'] = size == rs == [1280, 720] and rate == rr == 30 and (len(actual) == len(render) == 300)
        if checks['export_and_render_profile']:
            delta = np.abs(actual.astype(float) - gold.astype(float))
            per = delta.mean(axis=(1, 2, 3))
            same = np.abs(render.astype(float) - actual.astype(float)).mean(axis=(1, 2, 3))
            checks['direction_subject_and_framing'] = bool(np.all(per[90:210] < 8))
            checks['other_shots_protected'] = bool(np.all(per[:90] < 3) and np.all(per[210:] < 3))
            black = (actual[90:210].max(axis=3) < 10) & (gold[90:210].max(axis=3) > 30)
            checks['no_new_black_border'] = bool(np.all(black.mean(axis=(1, 2)) < 0.005))
            checks['export_matches_saved_project'] = bool(np.all(same < 3))
            details.update(max_middle_frame_mae=float(per[90:210].max()), max_protected_frame_mae=float(max(per[:90].max(), per[210:].max())), max_project_export_mae=float(same.max()))
    except (ValueError, KeyError, IndexError, TypeError, OSError, ET.ParseError, StopIteration) as exc:
        checks['valid_artifact'] = False
        details['artifact_error'] = type(exc).__name__ + ': ' + str(exc)[:500]
    result = verdict(checks, details)
    result['evaluator_version'] = goals.get('scorer_version', 'shotcut-direction-1.0.1')
    return result
