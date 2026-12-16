"""Local generation primitives shared by the image and video renderers."""
from __future__ import annotations

import contextlib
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


@contextlib.contextmanager
def session(prompt, notify, job):
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 16000 or '\x00' in prompt:
        raise ValueError('Enter a description of up to 16,000 characters.')
    check(job)
    f.GENERATED.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(f.GENERATED).free < 512*1024**2:
        raise ValueError('Free at least 512 MiB on the application drive before rendering.')
    with tempfile.TemporaryDirectory(dir=f.GENERATED, prefix='.render-') as name:
        temp = Path(name)
        (temp / 'prompt.txt').write_text(prompt.strip(), encoding='utf-8')
        active = f.service('is-active')
        if active:
            notify('Making room on the GPU…')
            if not f.service('stop'):
                raise ValueError('Could not pause the chat model. Please retry.')
        try:
            with (f.DATA / 'inference.gate').open('a') as gate:
                try:
                    fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as error:
                    raise ValueError('Another task is using the model. Try again when it finishes.') from error
                check(job)
                yield temp
                check(job)
        finally:
            if active:
                notify('Restoring your chat model…')
                try:
                    if not f.service('start'):
                        job['restartWarning'] = True
                except (OSError, subprocess.SubprocessError):
                    job['restartWarning'] = True


def _sampling_step(tail, total, previous):
    # The CLI also reports unrelated file and tile counts while loading.
    # Do not call a preflight "3/3" the end of an eight-step video render.
    for i, n in reversed(re.findall(rb'(?<!\d)([1-8])\s*/\s*([348])(?!\d)', tail)):
        if int(n)==total and previous < int(i) <= total:
            return int(i)
    return previous


def run(argv, temp, job, seconds, failure, notify=None):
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
        previous = 0
        total = int(argv[argv.index('--steps')+1]) if '--steps' in argv else 0
        try:
            while proc.poll() is None:
                check(job)
                if time.monotonic() > deadline:
                    raise ValueError('Local rendering timed out. Please try again.')
                chunk = proc.stdout.read(65536)
                if chunk and notify:
                    tail = (tail + chunk)[-2048:]
                    step = _sampling_step(tail,total,previous)
                    if step > previous:
                        previous = step
                        notify(f'Rendering · step {step} of {total}' if step < total else 'Finishing the render…')
                time.sleep(.15)
            check(job)
            if proc.returncode:
                raise ValueError(failure)
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


def command(size):
    return [f.PICTURES / 'sd-cli', '--prompt-file', 'prompt.txt', '--disable-image-metadata',
            '-W', str(size[0]), '-H', str(size[1]), '--cfg-scale', '1', '-t', '5',
            '--offload-to-cpu', '--max-vram', '11', '--mmap', '-s', str(secrets.randbelow(2**30))]


def image(prompt, notify, job, source=None, shape='auto', region=None, engine='klein4'):
    if engine=='klein9':
        import media_profiles
        if not media_profiles.installed(engine):raise ValueError('The selected Klein 9B model is incomplete.')
    elif engine!='klein4' or not installed():
        raise ValueError('Image editing requires FLUX.2 Klein. Rerun setup to verify the image models.')
    out = f.GENERATED / ('Image-' + secrets.token_hex(10) + '.png')
    try:
        with session(prompt, notify, job) as temp:
            if region is not None:
                size, selection = region_input(source, temp/'source.png', region)
            else:
                size = prepare_image(source, temp/'source.png', shape)
            notify('Editing your image…' if source else 'Creating your image…')
            model, vae, encoder = (IMAGES / row[0] for row in EDIT_ASSETS)
            if engine=='klein9':model,encoder=media_profiles.files(engine)
            argv = command(size) + ['--diffusion-model', model, '--vae', vae, '--llm', encoder,
                                     '--steps', '4', '--sampling-method', 'euler',
                                     '--attn-type', 'flash', '-o', 'result.png']
            if source:
                argv += ['-r', 'source.png']
            run(argv, temp, job, 1200, 'Image generation failed. Check available GPU memory and model files.', notify)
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
