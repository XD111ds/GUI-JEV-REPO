import json
import uuid
import shlex
from pathlib import Path
from .paths import EvaluationError
def layer_script(xcf, directory):
    return '(let* ((image (car (gimp-file-load RUN-NONINTERACTIVE "XCF" "XCF")))\n                    (layer-info (gimp-image-get-layers image))\n                    (count (car layer-info)) (layers (cadr layer-info))\n                    (stream (open-output-file "DIRECTORY/layers.json")))\n                 (display "[" stream)\n                 (let loop ((i 0))\n                  (if (< i count)\n                   (let* ((layer (vector-ref layers i))\n                          (w (car (gimp-drawable-width layer))) (h (car (gimp-drawable-height layer)))\n                          (offsets (gimp-drawable-offsets layer))\n                          (copy-image (car (gimp-image-new w h RGB)))\n                          (copy-layer (car (gimp-layer-new-from-drawable layer copy-image)))\n                          (filename (string-append "DIRECTORY/layer-" (number->string i) ".png")))\n                    (if (> i 0) (display "," stream))\n                    (display "{\\"name\\":" stream) (write (car (gimp-item-get-name layer)) stream)\n                    (display ",\\"width\\":" stream) (display w stream)\n                    (display ",\\"height\\":" stream) (display h stream)\n                    (display ",\\"offset\\":[" stream) (display (car offsets) stream) (display "," stream) (display (cadr offsets) stream)\n                    (display "],\\"opacity\\":" stream) (display (car (gimp-layer-get-opacity layer)) stream)\n                    (display ",\\"visible\\":" stream) (display (if (= (car (gimp-item-get-visible layer)) TRUE) "true" "false") stream)\n                    (display "}" stream)\n                    (gimp-image-insert-layer copy-image copy-layer 0 0)\n                    (gimp-layer-set-offsets copy-layer 0 0)\n                    (gimp-file-save RUN-NONINTERACTIVE copy-image copy-layer filename filename)\n                    (gimp-image-delete copy-image)\n                    (loop (+ i 1)))))\n                 (display "]" stream) (close-output-port stream)\n                 (let* ((copy-image (car (gimp-image-duplicate image)))\n                        (merged (car (gimp-image-merge-visible-layers copy-image CLIP-TO-IMAGE))))\n                   (gimp-file-save RUN-NONINTERACTIVE copy-image merged "DIRECTORY/composite.png" "DIRECTORY/composite.png")\n                   (gimp-image-delete copy-image))\n                 (gimp-image-delete image))'.replace('XCF', xcf).replace('DIRECTORY', directory)

async def collect(paths, interface, outputs):
    outputs = Path(outputs)
    outputs.mkdir(parents=True, exist_ok=True)
    missing = []
    for path in paths.values():
        check = await interface.run_command('if test -f ' + shlex.quote(path) + '; then echo present; elif test -e ' + shlex.quote(path) + '; then echo wrong-type; else echo missing; fi', timeout=20)
        if check.returncode:
            raise EvaluationError('Output existence getter failed')
        if check.stdout.strip() != 'present':
            missing.append(path)
            continue
        try:
            data = await interface.read_bytes(path)
        except Exception as exc:
            raise EvaluationError('Output file read failed') from exc
        (outputs / Path(path).name).write_bytes(data)
    if not missing:
        temporary = '/tmp/visual-getter-' + uuid.uuid4().hex
        result = await interface.run_command('mkdir -m 700 ' + temporary, timeout=20)
        if result.returncode:
            raise EvaluationError('Layer getter temporary directory failed')
        try:
            await interface.write_bytes(temporary + '/read.scm', layer_script(paths['project'], temporary).encode())
            command = 'gimp -n -i -d -f --no-splash -b ' + shlex.quote('(load "' + temporary + '/read.scm")') + " -b '(gimp-quit 0)'"
            result = await interface.run_command(command, timeout=90)
            if result.returncode or 'Error:' in result.stderr:
                raise EvaluationError('Saved XCF layer getter failed: ' + result.stderr[-1000:])
            data = await interface.read_bytes(temporary + '/layers.json')
            (outputs / 'layers.json').write_bytes(data)
            layers = json.loads(data)
            for i in range(len(layers)):
                (outputs / f'layer-{i}.png').write_bytes(await interface.read_bytes(temporary + f'/layer-{i}.png'))
            (outputs / 'composite.png').write_bytes(await interface.read_bytes(temporary + '/composite.png'))
        finally:
            await interface.run_command('rm -rf ' + temporary, timeout=20)
    return missing
