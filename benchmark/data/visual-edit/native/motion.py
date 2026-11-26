import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from fractions import Fraction
from .paths import ROOT
from .readback_2 import RENDER_NAME, REPORT_NAME, props, references, sha256
from .media import timeline, verdict, video
from .paths import EvaluationError


def evaluate(task_id, outputs):
    outputs = Path(outputs)
    goals = json.loads((ROOT / 'tasks' / task_id / 'scoring' / 'goals.json').read_text())
    checks = {}
    details = {}
    missing = [name for name in ['initial.mlt', 'initial.mp4', REPORT_NAME, RENDER_NAME] if not (outputs / name).is_file()]
    if missing:
        return verdict({'required_outputs': False}, {'missing': missing})
    try:
        saved = (outputs / 'initial.mlt').read_bytes()
        report = json.loads((outputs / REPORT_NAME).read_text())
        _, refs, errors = references(task_id, saved)
        hashes = {asset['name']: asset['sha256'] for asset in report.get('assets', [])}
        checks['actual_source_assets_intact'] = bool(refs) and (not errors) and (report.get('references_valid') is True) and all((hashes.get(ref['name']) == ref['expected_sha256'] for ref in refs))
        checks['saved_project_export_render_bound'] = report.get('project_sha256') == sha256(saved) and report.get('export_sha256') == sha256((outputs / 'initial.mp4').read_bytes()) and (report.get('render_completed') is True) and (report.get('render_sha256') == sha256((outputs / RENDER_NAME).read_bytes()))
        root, nodes, tracks, profile = timeline(outputs / 'initial.mlt')
        checks['editable_project_profile'] = profile is not None and [int(profile.get(k)) for k in ['width', 'height']] == [1280, 720] and (int(profile.get('frame_rate_den')) > 0) and (int(profile.get('frame_rate_num')) == 30 * int(profile.get('frame_rate_den')))
        size, rate, actual = video(outputs / 'initial.mp4')
        rs, rr, render = video(outputs / RENDER_NAME)
        gs, gr, gold = video(ROOT / 'tasks' / task_id / 'scoring' / 'gold.mp4')
        if gs != [1280, 720] or gr != 30 or len(gold) != goals['frames']:
            raise EvaluationError('Authoring reference profile invalid')
        checks['full_duration_profile'] = size == rs == [1280, 720] and rate == rr == 30 and (len(actual) == len(render) == goals['frames'])
        if checks['full_duration_profile']:
            per = np.abs(actual.astype(float) - gold.astype(float)).mean(axis=(1, 2, 3))
            same = np.abs(actual.astype(float) - render.astype(float)).mean(axis=(1, 2, 3))
            checks['export_matches_actual_saved_project'] = bool(np.all(same < goals['project_export_mae_max']))
            checks['no_unrequested_blank_regions'] = bool(np.all(((actual.max(axis=3) < 10) & (gold.max(axis=3) > 30)).mean(axis=(1, 2)) < 0.005))
            program, active = visible_source_program(tracks, nodes, goals['frames'])
            if task_id == 'M3':
                checks['original_landscape_complete'] = all((item is not None and item[0] == 'landscape.png' for item in program))
                checks['editable_active_position_scale_keyframes'] = changing_geometry_keyframes(root, active)
                checks['motion_present_and_endpoints_correct'] = float(np.abs(actual[-1].astype(float) - actual[0].astype(float)).mean()) > 4 and bool(np.all(per[:3] < 3) and np.all(per[-3:] < 5))
                motion, extra = smooth_motion_checks(actual, gold, goals)
                checks.update(motion)
                details.update(extra)
                path_reference = gold[np.asarray(extra['matched_progress_frames'])]
                checks['no_unrequested_blank_regions'] = bool(np.all(((actual.max(axis=3) < 10) & (path_reference.max(axis=3) > 30)).mean(axis=(1, 2)) < 0.005))
            else:
                mapping, extra = source_mapping_checks(task_id, program, goals)
                checks.update(mapping)
                details.update(extra)
                if task_id == 'M4':
                    checks['visual_motion_timing_and_composition'] = bool(np.all(per < goals['pixel_mae_max']))
                    checks['normal_speed_intervals_protected'] = bool(np.all(per[:90] < 3) and np.all(per[330:] < 3))
                else:
                    sources = {name: video(ROOT / 'tasks' / task_id / 'inputs' / name)[2] for name in goals['source_media']}
                    content, extra = camera_content_checks(actual, sources, program, goals)
                    checks.update(content)
                    details.update(extra)
                    flash = np.flatnonzero(actual.mean(axis=(1, 2, 3)) > 240)
                    checks['shared_visible_event_aligned'] = len(flash) == 1 and abs(int(flash[0]) - goals['event_output_frame']) <= 1
                    details['event_frames'] = flash.tolist()
            details.update(max_frame_mae=float(per.max()), max_project_export_mae=float(same.max()), checked_frames=len(actual))
    except (ValueError, KeyError, IndexError, TypeError, OSError, ET.ParseError, StopIteration) as exc:
        checks['valid_artifact'] = False
        details['artifact_error'] = type(exc).__name__ + ': ' + str(exc)[:500]
    result = verdict(checks, details)
    result['evaluator_version'] = 'motion-checked-1.0.1'
    return result

def visible_source_program(tracks, nodes, total):
    program = [None] * total
    active = set()
    for track in tracks:
        if track['disabled']:
            continue
        for clip in track['entries']:
            node = nodes[clip['node']]
            settings = props(node)
            service = settings.get('mlt_service')
            resource = settings.get('resource', '')
            speed = Fraction(1)
            if service == 'timewarp':
                speed_text, separator, resource = resource.partition(':')
                if not separator:
                    raise ValueError('Invalid timewarp resource')
                speed = Fraction(speed_text)
                if speed <= 0 or Fraction(settings.get('warp_speed', '0')) != speed:
                    raise ValueError('Unbound timewarp speed')
            name = Path(resource).name
            if not name.endswith(('.mp4', '.png')):
                continue
            for output_frame in range(max(0, clip['start']), min(total, clip['end'])):
                source = Fraction(clip['in'] + output_frame - clip['start']) * speed
                program[output_frame] = (name, source.numerator // source.denominator, speed)
                active.add(clip['node'])
    return (program, active)

def source_mapping_checks(task_id, program, goals):
    if task_id == 'M4':
        expected = []
        for start, end, speed in goals['speed_segments']:
            repeats = int(1 / Fraction(str(speed)))
            expected.extend((('shot01.mp4', source) for source in range(start, end) for _ in range(repeats)))
        actual = [None if item is None else item[:2] for item in program]
        bad = [index for index, (value, target) in enumerate(zip(actual, expected)) if value != target]
        return ({'every_source_frame_and_local_speed_preserved': len(actual) == len(expected) and (not bad)}, {'incorrect_source_mapping_frames': bad[:30], 'incorrect_source_mapping_count': len(bad)})
    expected = [None] * goals['frames']
    for name, start, end, source_in, source_out in goals['coverage']:
        if end - start != source_out - source_in + 1:
            raise ValueError('Invalid authored camera coverage')
        for frame in range(start, end):
            expected[frame] = (name, source_in + frame - start)
    wrong_camera = []
    wrong_sync = []
    wrong_speed = []
    for index, (item, target) in enumerate(zip(program, expected)):
        if item is None or item[0] != target[0]:
            wrong_camera.append(index)
            continue
        if abs(item[1] - target[1]) > goals['synchronization_tolerance_frames']:
            wrong_sync.append(index)
        if item[2] != 1:
            wrong_speed.append(index)
    return ({'camera_switch_intervals_and_source_coverage': not wrong_camera, 'all_camera_frames_synchronized': not wrong_sync, 'camera_normal_speed_preserved': not wrong_speed}, {'wrong_camera_frames': wrong_camera[:30], 'out_of_sync_frames': wrong_sync[:30], 'out_of_sync_frame_count': len(wrong_sync), 'speed_changed_frames': wrong_speed[:30]})

def changing_geometry_keyframes(root, active):
    eligible = set(active)
    nodes = {node.get('id'): node for node in root if node.get('id')}
    top = next((node for node in reversed(list(root)) if node.tag == 'tractor' and props(node).get('shotcut') == '1'))

    def reachable(identifier):
        if identifier in eligible:
            return
        eligible.add(identifier)
        for child in nodes[identifier]:
            if child.tag in {'track', 'entry'} and child.get('hide') not in {'video', 'both'} and (child.get('producer') in nodes):
                reachable(child.get('producer'))
    reachable(top.get('id'))
    valid = False
    discrete = False
    for node in root:
        if node.get('id') not in eligible:
            continue
        for effect in node.findall('filter'):
            parameters = props(effect)
            if parameters.get('disable') == '1' or parameters.get('mlt_service') != 'affine':
                continue
            value = parameters.get('transition.rect', '')
            values = re.findall('(?:^|;)[^=;]+=(.*?)(?=;|$)', value)
            if len(values) >= 2 and len(set(values)) >= 2:
                valid = True
                discrete |= '|=' in value
    return valid and (not discrete)

def smooth_motion_checks(actual, gold, goals):
    thumbnail = gold[:, ::12, ::12].astype(np.int16)
    progress = []
    errors = []
    for frame in actual:
        costs = np.abs(thumbnail - frame[::12, ::12].astype(np.int16)).mean(axis=(1, 2, 3))
        candidate = int(np.argmin(costs))
        progress.append(candidate)
        errors.append(float(np.abs(frame.astype(float) - gold[candidate].astype(float)).mean()))
    steps = np.abs(np.diff(actual.astype(float), axis=0)).mean(axis=(1, 2, 3))
    reference_steps = np.abs(np.diff(gold.astype(float), axis=0)).mean(axis=(1, 2, 3))
    limit = float(reference_steps.max() * goals['motion_step_reference_multiplier'] + goals['motion_step_rounding_allowance'])
    longest = run = 0
    edge = goals['motion_easing_endpoint_frames']
    for static in steps[edge:-edge] < goals['motion_static_frame_mae']:
        run = run + 1 if static else 0
        longest = max(longest, run)
    checks = {'all_frames_follow_preserved_landscape_path': max(errors) < goals['pixel_mae_max'], 'monotone_pan_and_zoom_progress': bool(np.all(np.diff(progress) >= -2)), 'smooth_motion_without_jumps_or_interior_pauses': float(steps.max()) <= limit and longest <= goals['motion_max_static_run']}
    return (checks, {'max_path_composition_mae': max(errors), 'max_motion_step_mae': float(steps.max()), 'motion_step_limit': limit, 'longest_interior_static_run': longest, 'matched_progress_frames': progress})

def camera_content_checks(actual, sources, program, goals):
    content_errors = []
    blank_errors = []
    for index, item in enumerate(program):
        if item is None or item[0] not in sources or (not 0 <= item[1] < len(sources[item[0]])):
            content_errors.append(float('inf'))
            blank_errors.append(1.0)
            continue
        source_frame = sources[item[0]][item[1]]
        content_errors.append(float(np.abs(actual[index].astype(float) - source_frame.astype(float)).mean()))
        blank_errors.append(float(((actual[index].max(axis=2) < 10) & (source_frame.max(axis=2) > 30)).mean()))
    return ({'actual_selected_camera_content_preserved': max(content_errors) < goals['pixel_mae_max'], 'no_unrequested_blank_regions': max(blank_errors) < 0.005}, {'max_selected_camera_content_mae': max(content_errors)})
