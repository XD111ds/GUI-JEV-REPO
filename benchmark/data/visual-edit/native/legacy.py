import json
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from .paths import ROOT
from .readback import READBACK_VERSION, RENDER_NAME, REPORT_NAME, references, sha256
from .media import frames, properties, timeline, video


VERIFIER_VERSION = '1.1.0'

def evaluate(task_id, outputs):
    outputs = Path(outputs)
    goals = json.loads((ROOT / 'tasks' / task_id / 'scoring' / 'goals.json').read_text())
    checks = {}
    details = {}
    if task_id == 'E6':
        required = ['initial.xcf', 'initial.png', 'layers.json', 'layer-0.png', 'layer-1.png', 'composite.png']
    else:
        required = ['initial.mlt', 'initial.mp4', REPORT_NAME]
    missing = [x for x in required if not (outputs / x).is_file()]
    if missing:
        return {'reward': 0.0, 'checks': {'required_outputs': False}, 'missing': missing, 'evaluator_version': VERIFIER_VERSION}
    try:
        if task_id == 'E6':
            layers = json.loads((outputs / 'layers.json').read_text())
            checks['native_xcf'] = (outputs / 'initial.xcf').read_bytes().startswith(b'gimp xcf ')
            checks['editable_layers'] = [x['name'] for x in layers] == goals['layers'] and all((x['width'] == 400 and x['height'] == 160 and (x['offset'] == [0, 0]) and x['visible'] and (x['opacity'] == 100) for x in layers))
            title = np.array(Image.open(outputs / 'layer-0.png').convert('RGBA'))
            expected_title = np.array(Image.open(ROOT / 'tasks/E6/inputs/badge_text.png').convert('RGBA'))
            plate = np.array(Image.open(outputs / 'layer-1.png').convert('RGBA'))
            export = np.array(Image.open(outputs / 'initial.png').convert('RGBA'))
            checks['canvas_size'] = title.shape == plate.shape == export.shape == (160, 400, 4)
            if checks['canvas_size']:
                checks['title_protected'] = np.array_equal(title, expected_title)
                solid = plate[:, :, 3] > 128
                checks['plate_colour'] = bool(np.all(plate[:, :, :3][solid] == goals['plate_rgb']))
                corners = [(slice(0, 28), slice(0, 28)), (slice(0, 28), slice(-28, None)), (slice(-28, None), slice(0, 28)), (slice(-28, None), slice(-28, None))]
                errors = []
                for radius in range(goals['radius_range'][0], goals['radius_range'][1] + 1):
                    expected = Image.new('L', (400, 160))
                    ImageDraw.Draw(expected).rounded_rectangle((0, 0, 399, 159), radius=radius, fill=255)
                    delta = np.abs(plate[:, :, 3].astype(float) - np.array(expected).astype(float)) / 255
                    errors.append(max((float(delta[a, b].mean()) for a, b in corners)))
                checks['rounded_transparent_corners'] = min(errors) < 0.07 and all((int(plate[a, b, 3].min()) == 0 for a, b in corners))
                checks['plate_body_preserved'] = bool(np.all(plate[28:-28, :, 3] == 255) and np.all(plate[:, 28:-28, 3] == 255))
                composite = np.array(Image.open(outputs / 'composite.png').convert('RGBA'))
                visible = composite[:, :, 3] > 0
                checks['png_matches_saved_xcf'] = bool(np.array_equal(export[:, :, 3], composite[:, :, 3]) and np.max(np.abs(export[:, :, :3][visible].astype(int) - composite[:, :, :3][visible].astype(int))) <= 1)
                details['corner_error'] = min(errors)
        else:
            saved = (outputs / 'initial.mlt').read_bytes()
            readback = json.loads((outputs / REPORT_NAME).read_text())
            if not isinstance(readback, dict):
                raise ValueError('Invalid readback report')
            _, refs, resource_errors = references(task_id, saved)
            actual_hashes = {a['name']: a['sha256'] for a in readback.get('assets', [])}
            checks['project_assets_intact'] = not resource_errors and bool(refs) and (readback.get('references_valid') is True) and all((actual_hashes.get(r['name']) == r['expected_sha256'] for r in refs))
            checks['project_readback_bound'] = readback.get('schema_version') == READBACK_VERSION and readback.get('project_sha256') == sha256(saved) and (readback.get('export_sha256') == sha256((outputs / 'initial.mp4').read_bytes()))
            details['project_readback_errors'] = readback.get('errors', []) + resource_errors
            root, nodes, tracks, profile = timeline(outputs / 'initial.mlt')
            checks['profile'] = profile is not None and [int(profile.get(k)) for k in ['width', 'height']] == [1280, 720] and (int(profile.get('frame_rate_den')) > 0) and (int(profile.get('frame_rate_num')) == 30 * int(profile.get('frame_rate_den')))
            story = next((t for t in tracks if t['name'] == 'V1 Story'), None)
            expected = [(n + '.png' if n == 'ending' else n + '.mp4' if n != 'crossfade' else n, s, o) for n, s, o in goals['story']]
            checks['story_order_and_trims'] = story is not None and (not story['disabled']) and ([(e['resource'], e['in'], e['out']) for e in story['entries']] == expected)
            checks['no_gaps_and_duration'] = story is not None and story['frames'] == goals['frames'] and all((e['start'] == (story['entries'][i - 1]['end'] if i else 0) for i, e in enumerate(story['entries'])))
            if goals['transition'] and story is not None:
                transitions = [e for e in story['entries'] if e['resource'] == 'crossfade']
                checks['protected_crossfade'] = len(transitions) == 1
                if transitions:
                    node = nodes[transitions[0]['node']]
                    pair = [(Path(properties(nodes[t.get('producer')]).get('resource', '')).name, frames(t.get('in', '0')), frames(t.get('out'))) for t in node.findall('track')]
                    checks['protected_crossfade'] &= pair == [('intro.mp4', 60, 89), ('shot01.mp4', 0, 29)] and any((properties(t).get('mlt_service') == 'luma' and properties(t).get('disable', '0') == '0' and (frames(t.get('in', '0')) == 0) and (frames(t.get('out', '-1')) == 29) for t in node.findall('transition')))
            overlays = [e for t in tracks if t is not story and (not t['disabled']) for e in t['entries']]
            if goals['badge'] is None:
                checks['no_unexpected_overlay'] = not overlays
            else:
                checks['badge_timing_and_no_cover'] = len(overlays) == 1 and overlays[0]['resource'] == 'badge.png' and ([overlays[0]['start'], overlays[0]['end']] == goals['badge'])
            if task_id == 'H3':
                badges = [nodes[e['node']] for e in overlays if e['resource'] == 'badge.png']
                allowed = {'resource', 'mlt_service', 'length', 'eof', 'audio_index', 'seekable', 'ttl', 'aspect_ratio', 'progressive', 'xml'}
                checks['protected_badge_render_settings'] = len(badges) == 1
                for badge in badges:
                    p = properties(badge)
                    checks['protected_badge_render_settings'] &= p.get('mlt_service') == 'qimage' and p.get('ttl', '1') == '1' and (p.get('aspect_ratio', '1') == '1') and (p.get('progressive', '1') == '1') and (not badge.findall('filter')) and all((k in allowed or k.startswith('shotcut:') for k in p))
                badge_lists = [n for n in root.findall('playlist') if any((e.get('producer') == b.get('id') for b in badges for e in n.findall('entry')))]
                top = next((n for n in reversed(list(root)) if n.tag == 'tractor' and properties(n).get('shotcut') == '1'))
                checks['protected_badge_render_settings'] &= not top.findall('filter') and all((not n.findall('filter') for n in badge_lists))
                badge_list_ids = {n.get('id') for n in badge_lists}
                badge_track_indexes = [i for i, t in enumerate(top.findall('track')) if t.get('producer') in badge_list_ids]
                for index in badge_track_indexes:
                    compositions = [properties(t) for t in top.findall('transition') if properties(t).get('b_track') == str(index)]
                    checks['protected_badge_render_settings'] &= len(compositions) == 1 and compositions[0].get('mlt_service') == 'frei0r.cairoblend' and (compositions[0].get('a_track') == '1') and (compositions[0].get('disable', '0') == '0') and (set(compositions[0]) <= {'a_track', 'b_track', 'version', 'mlt_service', 'disable'})
            size, rate, actual = video(outputs / 'initial.mp4')
            _, _, gold = video(ROOT / 'tasks' / task_id / 'scoring' / 'gold.mp4')
            checks['export_profile'] = size == [1280, 720] and rate == 30
            checks['export_frames'] = len(actual) == goals['frames']
            if checks['export_frames'] and len(gold) == len(actual):
                indexes = list(range(len(actual)))
                a = actual[indexes].astype(float)
                g = gold[indexes].astype(float)
                per_frame = np.abs(a - g).mean(axis=(1, 2, 3))
                checks['export_visual_content'] = bool(np.all(per_frame < 8))
                details['checked_frames'] = len(indexes)
                details['max_frame_mae'] = float(per_frame.max())
                if task_id == 'H3':
                    roi = np.abs(a[:, 152:176, 232:308] - g[:, 152:176, 232:308]).mean(axis=(1, 2, 3))
                    checks['export_badge_and_protected_regions'] = bool(np.all(roi < 8))
                    details['max_badge_roi_mae'] = float(roi.max())
            else:
                checks['export_visual_content'] = False
            rendered = outputs / RENDER_NAME
            checks['saved_project_rendered'] = readback.get('render_completed') is True and rendered.is_file() and (readback.get('render_sha256') == sha256(rendered.read_bytes()))
            if checks['saved_project_rendered'] and checks['project_readback_bound']:
                render_size, render_rate, render_frames = video(rendered)
                checks['saved_project_profile_and_frames'] = render_size == [1280, 720] and render_rate == 30 and (len(render_frames) == goals['frames'])
                if checks['saved_project_profile_and_frames'] and checks['export_frames']:
                    delta = np.abs(render_frames.astype(float) - actual.astype(float))
                    checks['export_matches_saved_project'] = bool(np.all(delta.mean(axis=(1, 2, 3)) < 3))
                    details['max_project_export_frame_mae'] = float(delta.mean(axis=(1, 2, 3)).max())
                    if task_id == 'H3':
                        badge_delta = delta[:, 152:176, 232:308].mean(axis=(1, 2, 3))
                        checks['saved_badge_matches_export'] = bool(np.all(badge_delta < 3))
                        details['max_project_export_badge_mae'] = float(badge_delta.max())
                else:
                    checks['export_matches_saved_project'] = False
            else:
                checks['export_matches_saved_project'] = False
    except (ValueError, KeyError, StopIteration, ET.ParseError, TypeError, IndexError) as exc:
        checks['valid_artifact'] = False
        details['artifact_error'] = type(exc).__name__
    return {'reward': float(bool(checks) and all(checks.values())), 'checks': checks, 'details': details, 'evaluator_version': VERIFIER_VERSION}
