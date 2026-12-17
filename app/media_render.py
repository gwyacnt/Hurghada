"""Local generation primitives shared by the image and video renderers."""
from __future__ import annotations

import contextlib
from contextvars import ContextVar
import fcntl
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from PIL import Image, ImageDraw, ImageOps

import features as f
from video_assets import EDIT_ASSETS

IMAGES = f.ROOT / 'image-models'
SIZES = {'landscape': (1152, 768), 'portrait': (768, 1152), 'square': (1024, 1024)}


def installed(folder=IMAGES, records=EDIT_ASSETS):
    try:
        return os.access(f.PICTURES / 'sd-cli', os.X_OK) and all(
            (folder / name).is_file() and (folder / name).stat().st_size == size
            for name, size, _, _ in records)
    except OSError:
        return False


def check(job):
    if job.get('cancel'):
        raise InterruptedError()


def dimensions(shape, size=None):
    if shape == 'auto':
        if not size:
            return SIZES['square']
        # Stay near one megapixel while preserving the original proportions.
        w, h = size
        scale = min(1024 / (w*h)**.5, 1536 / max(w, h))
        return tuple(max(256, round(x * scale / 16) * 16) for x in size)
    if shape not in SIZES:
        raise ValueError('Choose an image aspect ratio.')
    return SIZES[shape]


def read_source(source):
    try:
        with Image.open(source, formats=('JPEG', 'PNG', 'WEBP', 'GIF')) as original:
            if original.width*original.height > 40_000_000:
                raise ValueError('The source image exceeds 40 megapixels.')
            frame = ImageOps.exif_transpose(original).convert('RGBA')
            frame.info.clear()
            return frame
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Could not read the selected image. Use a valid PNG, JPEG, GIF or WebP.') from error


def flatten(frame):
    background = Image.new('RGB', frame.size, 'white')
    background.paste(frame, mask=frame.getchannel('A'))
    return background


def region_input(source, destination, region):
    """Include context around the selected area without shrinking the entire canvas."""
    canvas = read_source(source)
    w, h = canvas.size
    x0, y0, x1, y1 = region
    box = math.floor(w*x0), math.floor(h*y0), math.ceil(w*x1), math.ceil(h*y1)
    left, top, right, bottom = box
    if not (0 <= left < right <= w and 0 <= top < bottom <= h):
        raise ValueError('Choose an area inside the image.')
    # Surround a tight selection with some of the original scene. Use extra
    # context across the short side of a long, narrow selection.
    span = max(right-left, bottom-top)
    pad_x = max(8, (right-left)//4, (span//2-(right-left))//2)
    pad_y = max(8, (bottom-top)//4, (span//2-(bottom-top))//2)
    crop = max(0, left-pad_x), max(0, top-pad_y), min(w, right+pad_x), min(h, bottom+pad_y)
    context = flatten(canvas.crop(crop))
    size = dimensions('auto', context.size)
    context.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
    context.save(destination, 'PNG')
    return size, (canvas, box, crop)


def merge_region(destination, selection):
    """Blend inside the rectangle only. Keep the original size, color and alpha elsewhere."""
    canvas, box, crop = selection
    a, b, c, d = crop
    left, top, right, bottom = box
    with Image.open(destination, formats=('PNG',)) as rendered:
        # Resize only the needed area, even on very large sources.
        sx, sy = rendered.width / (c-a), rendered.height / (d-b)
        src = (max(0., (left-a)*sx), max(0., (top-b)*sy),
               min(rendered.width, (right-a)*sx), min(rendered.height, (bottom-b)*sy))
        patch = rendered.convert('RGBA').resize((right-left, bottom-top), Image.Resampling.LANCZOS, box=src)
    feather = min(20, min(patch.size)//20)
    mask = Image.new('L', patch.size, 255)
    draw = ImageDraw.Draw(mask)
    for i in range(feather):
        draw.rectangle((i,i,patch.width-1-i,patch.height-1-i), outline=round(255*(i+1)/(feather+1)))
    canvas.paste(patch, (left, top), mask)
    canvas.save(destination, 'PNG')


def prepare_image(source, destination, shape='auto', video_size=None):
    if source is None:
        return video_size or dimensions(shape)
    frame = read_source(source)
    size = video_size or dimensions(shape, frame.size)
    background = flatten(frame)
    # Wan needs a first frame at the exact output size. The FLUX reference
    # can differ in aspect ratio from the requested output.
    if video_size:
        background = ImageOps.fit(background, size, method=Image.Resampling.LANCZOS)
    else:
        background.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
    background.save(destination, 'PNG')
    return size


def validate_prompt(prompt):
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 16000 or '\x00' in prompt:
        raise ValueError('Enter a description of up to 16,000 characters.')
    # The CLI resolves inline directives as filenames. Only the attachment
    # handler and the selected model may supply files to the renderer.
    if re.search(r'<(?:image|embedding|lora):', prompt, re.I):
        raise ValueError('Remove inline image, embedding or LoRA tags. Use attachments and the model menu instead.')


_BATCH = ContextVar('render_batch', default=None)


@contextlib.contextmanager
def batch(notify, job):
    """Keep the inference gate across consecutive renders in one worker."""
    check(job)
    owner = _BATCH.get()
    # A copied context may outlive its original gate. Never reuse that lease
    # or allow a separate job/thread to bypass the process-wide file lock.
    if owner is not None and not owner[1].closed:
        if owner[0] is not job or owner[2] != threading.get_ident():
            raise ValueError('Another task is using the model. Try again when it finishes.')
        yield
        check(job)
        return
    active = f.service('is-active')
    if active:
        notify('Making room on the GPU…')
        check(job)
    try:
        # The resident model holds a shared lock until it stops.
        if active and not f.service('stop'):
            raise ValueError('Could not pause the chat model. Please retry.')
        with (f.DATA / 'inference.gate').open('a') as gate:
            try:
                fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError('Another task is using the model. Try again when it finishes.') from error
            check(job)
            token = _BATCH.set((job, gate, threading.get_ident()))
            try:
                yield
                check(job)
            finally:
                _BATCH.reset(token)
    finally:
        if active:
            try:
                notify('Restoring your chat model…')
            finally:
                try:
                    if not f.service('start'):
                        job['restartWarning'] = True
                except (OSError, subprocess.SubprocessError):
                    job['restartWarning'] = True


@contextlib.contextmanager
def session(prompt, notify, job):
    validate_prompt(prompt)
    check(job)
    f.GENERATED.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(f.GENERATED).free < 512*1024**2:
        raise ValueError('Free at least 512 MiB on the application drive before rendering.')
    with tempfile.TemporaryDirectory(dir=f.GENERATED, prefix='.render-') as name:
        temp = Path(name)
        (temp / 'prompt.txt').write_text(prompt.strip(), encoding='utf-8')
        with batch(notify, job):
            yield temp


def _sampling_step(tail, total, previous):
    # The CLI also reports unrelated file and tile counts while loading.
    # Do not call a preflight "3/3" the end of an eight-step video render.
    for i, n in reversed(re.findall(rb'(?<!\d)([1-9]\d?)\s*/\s*([1-9]\d?)(?!\d)', tail)):
        if int(n)==total and previous < int(i) <= total:
            return int(i)
    return previous


# This pinned adapter contains 32 blocks × 7 projections × 2 matrices.
# sd-cli may still save a PNG when an adapter is missing or only partly used.
OMNI_REPORT = b'diffusion: (448 / 448) LoRA tensors have been applied'


def run(argv, temp, job, seconds, failure, notify=None, required_report=None):
    check(job)
    env = dict(os.environ)
    if argv[0] == f.PICTURES / 'sd-cli':
        env.update(LD_LIBRARY_PATH=str(f.PICTURES), GGML_VK_VISIBLE_DEVICES='0')
    deadline = time.monotonic() + seconds
    # Keep prompts and generated pixels off the process command line, terminal
    # and journal. Only report numeric progress, never raw model output.
    with subprocess.Popen(argv, cwd=temp, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True) as proc:
        os.set_blocking(proc.stdout.fileno(), False)
        tail = b''
        confirmed = required_report is None
        previous = 0
        total = int(argv[argv.index('--steps')+1]) if '--steps' in argv else 0
        if '--high-noise-steps' in argv:
            total += max(0, int(argv[argv.index('--high-noise-steps')+1]))
        try:
            while proc.poll() is None:
                check(job)
                if time.monotonic() > deadline:
                    raise ValueError('Local rendering timed out. Please try again.')
                chunk = proc.stdout.read(65536)
                if chunk:
                    window = tail + chunk
                    confirmed = confirmed or required_report in window
                    tail = window[-2048:]
                if chunk and notify:
                    step = _sampling_step(tail,total,previous)
                    if step > previous:
                        previous = step
                        notify(f'Rendering · step {step} of {total}' if step < total else 'Finishing the render…')
                time.sleep(.15)
            check(job)
            if proc.returncode:
                raise ValueError(failure)
            # A final log message can land between the last read and exit.
            if not confirmed and required_report not in tail + (proc.stdout.read() or b''):
                raise ValueError('The renderer could not confirm the full Turbo adapter. Check the model files and renderer version.')
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


def command(size, cfg=1):
    return [f.PICTURES / 'sd-cli', '--prompt-file', 'prompt.txt', '--disable-image-metadata',
            '-W', str(size[0]), '-H', str(size[1]), '--cfg-scale', str(cfg), '-t', '5',
            '--offload-to-cpu', '--max-vram', '11', '--mmap', '-s', str(secrets.randbelow(2**30))]


def _reference_name(index):
    return 'source.png' if index == 1 else f'source-{index}.png'


def reference_arguments(count):
    import media_profiles
    if type(count) is not int or not 1<=count<=media_profiles.MAX_IMAGES:
        raise ValueError('Choose one to four reference images.')
    return [arg for i in range(1,count+1) for arg in ('-r', _reference_name(i))]


def _aligned(size):
    # Qwen Image 2.1 maps a 32-pixel patch to four latent tokens.
    return tuple(max(32, round(side / 32) * 32) for side in size)


def _omni_reference(path, count):
    # Cap the aggregate image prefix on 16 GB GPUs. Keep each view separate
    # and keep its aspect ratio instead of cropping a grid of references.
    with Image.open(path, formats=('PNG',)) as image:
        scale = min(1.0, math.sqrt(2 * 1024**2 / (count * image.width * image.height)))
        size = _aligned((image.width * scale, image.height * scale))
        if image.size == size:
            return
        prepared = image.resize(size, Image.Resampling.LANCZOS)
    prepared.save(path, 'PNG')


def omni_sigmas(size):
    # ChatR Labs distills the Qwen 2.1 FlowMatch schedule *without* terminal
    # stretching. Its 8-step adapter differs from the native Qwen Turbo preset.
    length = (size[0] // 16) * (size[1] // 16)
    shift = math.exp(0.5 + (length - 256) * (0.9 - 0.5) / (8192 - 256))
    values = [shift / (shift + step / (8 - step)) for step in range(8)]
    return ','.join(format(v, '.9g') for v in values + [0.0])


def omni_command(size, weights, count, temp):
    model, vae, encoder, vision, adapter = weights
    # Keep adapter selection outside chat text. The CLI accepts absolute
    # paths inside LoRA tags, so permit only the pinned tag we append here.
    with (temp / 'prompt.txt').open('a', encoding='utf-8') as stream:
        stream.write(' <lora:' + adapter.name + ':1>')
    argv = command(size) + ['--diffusion-model', model, '--vae', vae, '--llm', encoder,
                            '--lora-model-dir', adapter.parent, '--lora-apply-mode', 'forward',
                            '--steps', '8', '--sigmas', omni_sigmas(size), '--sampling-method', 'euler',
                            '--attn-type', 'flash', '-o', 'result.png']
    if count:
        argv += ['--llm_vision', vision] + reference_arguments(count)
    return argv


def image(prompt, notify, job, source=None, shape='auto', region=None, engine='klein4', references=()):
    if references:
        if not source or engine not in ('klein4','klein9','omni8') or region is not None:
            raise ValueError('Use a supported editor without a selected area for multiple references.')
        reference_arguments(1+len(references))
    if engine in ('klein9','omni8'):
        import media_profiles
        if not media_profiles.installed(engine):raise ValueError('The selected image model is incomplete.')
    elif engine!='klein4' or not installed():
        raise ValueError('This image editor is unavailable. Rerun setup to verify the image models.')
    out = f.GENERATED / ('Image-' + secrets.token_hex(10) + '.png')
    try:
        with session(prompt, notify, job) as temp:
            if region is not None:
                size, selection = region_input(source, temp/'source.png', region)
            else:
                size = prepare_image(source, temp/'source.png', shape)
            notify('Editing your image…' if source else 'Creating your image…')
            count = 1 + len(references) if source else 0
            for i, reference in enumerate(references, 2):
                check(job)
                prepare_image(reference, temp / _reference_name(i))
            if engine == 'omni8':
                size = _aligned(size)
                for index in range(1, count + 1):
                    check(job)
                    _omni_reference(temp / _reference_name(index), count)
                argv = omni_command(size, media_profiles.files(engine), count, temp)
            else:
                model, vae, encoder = (IMAGES / row[0] for row in EDIT_ASSETS)
                if engine=='klein9':model,encoder=media_profiles.files(engine)
                argv = command(size) + ['--diffusion-model', model, '--vae', vae, '--llm', encoder,
                                         '--steps', '4', '--sampling-method', 'euler',
                                         '--attn-type', 'flash', '-o', 'result.png']
                if count:
                    argv += reference_arguments(count)
            run(argv, temp, job, 1800 if engine=='omni8' else 1200,
                'Image generation failed. Check available GPU memory and model files.', notify,
                OMNI_REPORT if engine=='omni8' else None)
            with Image.open(temp/'result.png', formats=('PNG',)) as result:
                if result.size != size:
                    raise ValueError('The generated image was incomplete.')
                result.verify()
            check(job)
            if region is not None:
                notify('Blending the selected area…')
                merge_region(temp/'result.png', selection)
                check(job)
            (temp/'result.png').replace(out)
        return out
    except Exception:
        out.unlink(missing_ok=True)
        raise
