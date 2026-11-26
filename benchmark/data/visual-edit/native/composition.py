import json
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from .paths import ROOT
from .readback_2 import RENDER_NAME, REPORT_NAME, references, sha256
from .media import timeline, verdict, video


def evaluate(task_id, outputs):
    outputs = Path(outputs)
    goals = json.loads((ROOT / 'tasks' / task_id / 'scoring' / 'goals.json').read_text())
    required = ['initial.mlt', 'initial.mp4', REPORT_NAME, RENDER_NAME]
    missing = [name for name in required if not (outputs / name).is_file()]
    if missing:
        return verdict({'required_outputs': False}, {'missing': missing})
    checks, details = ({}, {})
    try:
        saved = (outputs / 'initial.mlt').read_bytes()
        report = json.loads((outputs / REPORT_NAME).read_text())
        _, refs, errors = references(task_id, saved)
        hashes = {a['name']: a['sha256'] for a in report.get('assets', [])}
        checks['assets_intact'] = not errors and bool(refs) and (report.get('references_valid') is True) and all((hashes.get(r['name']) == r['expected_sha256'] for r in refs))
        checks['project_export_readback_bound'] = report.get('schema_version') == 1 and report.get('render_completed') is True and (report.get('project_sha256') == sha256(saved)) and (report.get('export_sha256') == sha256((outputs / 'initial.mp4').read_bytes())) and (report.get('render_sha256') == sha256((outputs / RENDER_NAME).read_bytes()))
        root, nodes, tracks, profile = timeline(outputs / 'initial.mlt')
        checks['project_profile'] = profile is not None and [int(profile.get(k)) for k in ['width', 'height']] == [1280, 720] and (int(profile.get('frame_rate_den')) > 0) and (int(profile.get('frame_rate_num')) == 30 * int(profile.get('frame_rate_den')))
        actual_coverage = source_coverage(tracks)
        expected = {name: sorted(((target + i - start, i) for target, end_target, start, end in segments for i in range(start, end + 1))) for name, segments in goals['coverage'].items()}
        for mapping in (actual_coverage, expected):
            for name, rows in mapping.items():
                if name.endswith('.png'):
                    mapping[name] = [(target_frame, 0) for target_frame, _ in rows]
        checks['editable_source_frames_timing_and_no_gaps'] = actual_coverage == expected
        size, rate, actual = video(outputs / 'initial.mp4')
        rs, rr, render = video(outputs / RENDER_NAME)
        _, _, gold = video(ROOT / 'tasks' / task_id / 'scoring' / 'gold.mp4')
        checks['export_and_render_profile'] = size == rs == [1280, 720] and rate == rr == 30 and (len(actual) == len(render) == len(gold) == goals['frames'])
        if checks['export_and_render_profile']:
            delta = np.abs(actual.astype(float) - gold.astype(float))
            per = delta.mean(axis=(1, 2, 3))
            project_delta = np.abs(render.astype(float) - actual.astype(float))
            same = project_delta.mean(axis=(1, 2, 3))
            checks['complete_visual_goal'] = bool(np.all(per < goals['pixel_mae_max']))
            checks['export_matches_saved_project'] = bool(np.all(same < goals['project_export_mae_max']))
            details.update(max_frame_mae=float(per.max()), max_project_export_mae=float(same.max()))
            roi_errors = []
            for x1, y1, x2, y2 in goals.get('localized_rois', []):
                roi_errors.append(float(delta[:, y1:y2, x1:x2].mean(axis=(1, 2, 3)).max()))
            if roi_errors:
                checks['localized_subject_geometry_and_contour'] = all((v < 5 for v in roi_errors))
                details['max_localized_roi_mae'] = roi_errors
                local_consistency = [float(project_delta[:, y1:y2, x1:x2].mean(axis=(1, 2, 3)).max()) for x1, y1, x2, y2 in goals['localized_rois']]
                checks['localized_export_matches_saved_project'] = all((v < goals['project_export_mae_max'] for v in local_consistency))
                details['max_localized_project_export_mae'] = local_consistency
            protected = []
            for x1, y1, x2, y2 in goals.get('protected_rois', []):
                protected.append(float(delta[:, y1:y2, x1:x2].mean(axis=(1, 2, 3)).max()))
            if protected:
                checks['protected_content'] = all((v < 3 for v in protected))
                details['max_protected_roi_mae'] = protected
            if task_id == 'E4':
                checks['badge_absent_outside_requested_interval'] = bool(np.all(per[:60] < 3) and np.all(per[240:] < 3))
            if goals.get('chroma_green'):
                green = (actual[:, :, :, 1].astype(int) > actual[:, :, :, 0].astype(int) + 40) & (actual[:, :, :, 1].astype(int) > actual[:, :, :, 2].astype(int) + 40)
                checks['green_screen_removed'] = bool(np.all(green.mean(axis=(1, 2)) < 0.003))
                details['max_green_fraction'] = float(green.mean(axis=(1, 2)).max())
            if task_id == 'M2':
                black = (actual.max(axis=3) < 8) & (gold.max(axis=3) > 30)
                checks['no_empty_regions'] = bool(np.all(black.mean(axis=(1, 2)) < 0.0005))
                boundary_errors = [float(delta[:, :, x - 1:x + 2].mean(axis=(1, 2, 3)).max()) for x in goals['boundaries']]
                checks['straight_equal_width_column_boundaries'] = all((e < 5 for e in boundary_errors))
                details['boundary_mae'] = boundary_errors
    except (ValueError, KeyError, IndexError, TypeError, OSError, ET.ParseError, StopIteration) as exc:
        checks['valid_artifact'] = False
        details['artifact_error'] = type(exc).__name__ + ': ' + str(exc)[:100]
    return verdict(checks, details)

def source_coverage(tracks):
    mapping = {}
    for track in tracks:
        if track['disabled']:
            continue
        for item in track['entries']:
            values = mapping.setdefault(item['resource'], [])
            values.extend(((item['start'] + i - item['in'], i) for i in range(item['in'], item['out'] + 1)))
    return {name: sorted(rows) for name, rows in mapping.items()}
