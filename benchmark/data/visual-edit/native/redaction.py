import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
import math
from .paths import ROOT
from .readback_2 import RENDER_NAME, REPORT_NAME, references, sha256
from .media import timeline, verdict, video


VERSION = 'shotcut-packaging-1.0.1'

WIDTH, HEIGHT, FPS = (1280, 720, 30)

def evaluate(task_id, outputs):
    goals = json.loads((ROOT / 'tasks' / task_id / 'scoring' / 'goals.json').read_text())
    try:
        checks, details = _score_h2(Path(outputs), goals)
    except (ValueError, KeyError, IndexError, TypeError, OSError, ET.ParseError, StopIteration) as exc:
        checks = {'valid_saved_artifacts': False}
        details = {'artifact_error': type(exc).__name__ + ': ' + str(exc)[:700]}
    result = verdict(checks, details)
    result['evaluator_version'] = VERSION
    return result

def _video_checks(task_id, outputs, goals, overrides=None):
    outputs = Path(outputs)
    checks = {}
    details = {}
    data = None
    required = ['initial.mlt', 'initial.mp4', REPORT_NAME, RENDER_NAME]
    missing = [name for name in required if not (outputs / name).is_file()]
    if missing:
        return ({'required_video_outputs': False}, {'missing': missing}, None)
    saved = (outputs / 'initial.mlt').read_bytes()
    report = json.loads((outputs / REPORT_NAME).read_text())
    root, refs, errors = references(task_id, saved, asset_overrides=overrides)
    received = {row['name']: row['sha256'] for row in report.get('assets', [])}
    checks['actual_assets_authenticated'] = not errors and bool(refs) and (report.get('references_valid') is True) and all((received.get(row['name']) == row['expected_sha256'] for row in refs))
    checks['saved_project_export_render_bound'] = report.get('schema_version') == 1 and report.get('project_sha256') == sha256(saved) and (report.get('export_sha256') == sha256((outputs / 'initial.mp4').read_bytes())) and (report.get('render_sha256') == sha256((outputs / RENDER_NAME).read_bytes())) and (report.get('render_completed') is True)
    parsed, nodes, tracks, profile = timeline(outputs / 'initial.mlt')
    checks['native_project_profile'] = profile is not None and [int(profile.get(k)) for k in ['width', 'height']] == [WIDTH, HEIGHT] and (int(profile.get('frame_rate_den')) > 0) and (int(profile.get('frame_rate_num')) == FPS * int(profile.get('frame_rate_den')))
    size, rate, actual = video(outputs / 'initial.mp4')
    rs, rr, rendered = video(outputs / RENDER_NAME)
    checks['export_and_saved_project_complete'] = size == rs == [WIDTH, HEIGHT] and rate == rr == FPS and (len(actual) == len(rendered) == goals['frames'])
    if checks['export_and_saved_project_complete']:
        deltas = np.abs(actual.astype(float) - rendered.astype(float)).mean(axis=(1, 2, 3))
        checks['export_matches_saved_project'] = bool(np.all(deltas < goals['project_export_mae_max']))
        details['max_project_export_mae'] = float(deltas.max())
        data = {'actual': actual, 'rendered': rendered, 'root': parsed, 'nodes': nodes, 'tracks': tracks}
    else:
        checks['export_matches_saved_project'] = False
    details['readback_errors'] = report.get('errors', []) + errors
    return (checks, details, data)

def _keyframed_geometry(root, producer_ids=None):
    names = {'transition.rect', 'rect', 'filter.1', 'filter.2', 'filter.3', 'filter.4'}
    if producer_ids is not None:
        producer_ids = set(producer_ids)
        nodes = {node.get('id'): node for node in root if node.get('id')}
        tops = [node for node in root if node.tag == 'tractor' and any((p.get('name') == 'shotcut' and p.text == '1' for p in node.findall('property')))]
        for top in tops:
            for track in top.findall('track'):
                if track.get('hide') in {'video', 'both'}:
                    continue
                playlist = nodes.get(track.get('producer'))
                if playlist is not None and playlist.tag == 'playlist' and any((e.get('producer') in producer_ids for e in playlist.findall('entry'))):
                    producer_ids.add(playlist.get('id'))
                    producer_ids.add(top.get('id'))
    for node in root:
        if producer_ids is not None and node.get('id') not in producer_ids:
            continue
        for effect in node.findall('filter'):
            props = {p.get('name'): p.text for p in effect.findall('property')}
            if props.get('disable') == '1':
                continue
            for name, value in props.items():
                if name not in names:
                    continue
                values = re.findall('(?:^|;)[^=;]+=(.*?)(?=;|$)', value or '')
                if len(values) >= 2 and len(set(values)) >= 2:
                    return True
    return False

def _complete_source_tracks(tracks, resources, total):
    result = []
    for track in tracks:
        clips = track['entries']
        if track['disabled'] or not clips or track['frames'] != total:
            continue
        expected = 0
        for clip in clips:
            if clip['resource'] not in resources or clip['start'] != expected or clip['in'] != expected or (clip['out'] != clip['end'] - 1):
                break
            expected = clip['end']
        else:
            if expected == total:
                result.append(track)
    return result

def _rect_mask(box, shape=(180, 320), pad=0):
    x, y, w, h = box
    x0 = max(0, int((x - pad) // 4))
    x1 = min(shape[1], math.ceil((x + w + pad) / 4))
    y0 = max(0, int((y - pad) // 4))
    y1 = min(shape[0], math.ceil((y + h + pad) / 4))
    mask = np.zeros(shape, bool)
    if x1 > x0 and y1 > y0:
        mask[y0:y1, x0:x1] = True
    return mask

def _gradient(pixels):
    value = pixels.astype(float)
    return float(np.abs(np.diff(value, axis=0)).mean() + np.abs(np.diff(value, axis=1)).mean()) if min(value.shape[:2]) > 1 else 0

def _score_h2(outputs, goals):
    checks, details, data = _video_checks('H2', outputs, goals)
    if data is None:
        return (checks, details)
    actual = data['actual']
    _, _, source = video(ROOT / 'tasks/H2/inputs/shot01.mp4')
    source_tracks = _complete_source_tracks(data['tracks'], {'shot01.mp4'}, 360)
    checks['all_source_frames_and_original_timing'] = len(source_tracks) == 1 and all((not t['entries'] or t in source_tracks or t['disabled'] for t in data['tracks']))
    active = {clip['node'] for track in source_tracks for clip in track['entries']}
    checks['editable_following_keyframes'] = _keyframed_geometry(data['root'], active)
    services = {p.text for f in data['root'].iter('filter') for p in f.findall('property') if p.get('name') == 'mlt_service'}
    checks['spatial_redaction_filter_present'] = bool(services & {'frei0r.pixeliz0r', 'boxblur', 'frei0r.squareblur', 'frei0r.IIRblur', 'frei0r.gblur', 'avfilter.gblur', 'avfilter.boxblur'})
    privacy = []
    changes = []
    colour = []
    structure = []
    protected = []
    bystander = []
    uncovered = []
    for frame, box in enumerate(goals['target_boxes']):
        delta = np.abs(actual[frame].astype(float) - source[frame].astype(float))
        allowed = _rect_mask(box, pad=16) if box else np.zeros((180, 320), bool)
        protected.append(float(delta[~allowed].mean()))
        bystander.append(float(delta[_rect_mask(goals['protected_person'])].mean()))
        if box:
            x, y, w, h = box
            x0 = max(0, round((x + w * 0.18) / 4))
            x1 = min(320, round((x + w * 0.82) / 4))
            y0 = max(0, round((y + h * 0.27) / 4))
            y1 = min(180, round((y + h * 0.84) / 4))
            if x1 - x0 < 6 or y1 - y0 < 6:
                continue
            a = actual[frame, y0:y1, x0:x1]
            s = source[frame, y0:y1, x0:x1]
            structure.append(float(a.astype(float).mean(axis=2).std()))
            colour.append(float(np.max(np.abs(a.astype(float).mean(axis=(0, 1)) - s.astype(float).mean(axis=(0, 1))))))
            for ay, by in [(0, a.shape[0] // 2), (a.shape[0] // 2, a.shape[0])]:
                for ax, bx in [(0, a.shape[1] // 2), (a.shape[1] // 2, a.shape[1])]:
                    target = a[ay:by, ax:bx]
                    original = s[ay:by, ax:bx]
                    base = _gradient(original)
                    if base < 2:
                        continue
                    ratio = _gradient(target) / base
                    difference = float(np.abs(target.astype(float) - original.astype(float)).mean())
                    privacy.append(ratio)
                    changes.append(difference)
                    if ratio >= goals['privacy_gradient_ratio_max'] or difference < goals['privacy_mean_change_min']:
                        uncovered.append(frame)
    checks['face_details_redacted_continuously'] = bool(privacy) and (not uncovered)
    checks['redaction_preserves_low_frequency_face_colour'] = bool(colour) and max(colour) < 70
    checks['redaction_retains_low_frequency_face_structure'] = bool(structure) and min(structure) >= goals['privacy_low_frequency_std_min']
    checks['nearby_person_stays_clear'] = max(bystander) < goals['protected_mae_max']
    checks['all_non_target_regions_preserved'] = max(protected) < goals['protected_mae_max']
    after_exit_delta = np.abs(actual[goals['mask_exit_frame']:].astype(float) - source[goals['mask_exit_frame']:].astype(float)).mean(axis=3)
    after_exit_changed = (after_exit_delta > 12).mean(axis=(1, 2))
    checks['no_mask_after_target_exit'] = bool(np.all(after_exit_delta.mean(axis=(1, 2)) < goals['protected_mae_max']) and np.all(after_exit_changed < goals['after_exit_changed_fraction_max']))
    details.update(max_face_gradient_ratio=max(privacy, default=None), min_face_change=min(changes, default=None), min_face_low_frequency_std=min(structure, default=None), max_face_colour_drift=max(colour, default=None), uncovered_frames=sorted(set(uncovered)), max_protected_mae=max(protected), max_nearby_person_mae=max(bystander), max_after_exit_changed_fraction=float(after_exit_changed.max()))
    return (checks, details)
