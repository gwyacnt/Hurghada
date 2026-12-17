"""Render a short silent clip with FastWan or the two-stage Wan I2V model."""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image

import features as f
import media_render as render_tools
from video_assets import MODEL_NAME, ASSETS

DIRECTORY = f.ROOT / 'video-models'
SIZES = {'landscape': (832, 480), 'portrait': (480, 832), 'square': (640, 640)}
FRAMES = 81
FPS = 16


def ready():
    return bool(render_tools.installed(DIRECTORY, ASSETS) and
                shutil.which('ffmpeg') and shutil.which('ffprobe'))


def encode(temp, size, job):
    frames = sorted(temp.glob('frame-*.png'))
    if len(frames) != FRAMES or [p.name for p in frames] != [f'frame-{n:03}.png' for n in range(FRAMES)]:
        raise ValueError('The video model produced an incomplete sequence.')
    with Image.open(frames[0], formats=('PNG',)) as poster:
        if poster.size != size:
            raise ValueError('The generated frame dimensions do not match the requested video.')
        poster.convert('RGB').save(temp/'poster.jpg', quality=91)
    render_tools.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-framerate', str(FPS),
        '-i', 'frame-%03d.png', '-map_metadata', '-1', '-an', '-c:v', 'libx264', '-threads', '5',
        '-preset', 'medium', '-crf', '17', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
        'clip.mp4'], temp, job, 180, 'Could not encode the video. Check FFmpeg and libx264.')
    with subprocess.Popen(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
            '-show_entries', 'stream=codec_name,pix_fmt,width,height,nb_frames,duration',
            '-of', 'json', 'clip.mp4'], cwd=temp, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL) as probe:
        try:
            result = probe.communicate(timeout=15)[0]
        except subprocess.TimeoutExpired:
            probe.kill()
            probe.communicate()
            raise ValueError('Video validation timed out.')
    try:
        video = json.loads(result)['streams'][0]
        ok = (probe.returncode == 0 and video['codec_name'] == 'h264' and video['pix_fmt'] == 'yuv420p'
              and (video['width'], video['height']) == size and int(video['nb_frames']) == FRAMES
              and abs(float(video['duration']) - FRAMES/FPS) < .02)
    except (IndexError, ValueError, TypeError, KeyError):
        ok = False
    if not ok:
        raise ValueError('The generated MP4 was incomplete.')


def wan_command(size, files):
    # A14B I2V has separate motion and detail experts, a Wan 2.1 decoder
    # and the same UMT5 text encoder already used by FastWan.
    low, high, vae = files
    return render_tools.command(size, cfg=3.5) + [
        '-M', 'vid_gen', '--diffusion-model', low, '--high-noise-diffusion-model', high,
        '--vae', vae, '--t5xxl', DIRECTORY / ASSETS[2][0], '--init-img', 'source.png',
        '--sampling-method', 'euler', '--steps', '10', '--high-noise-steps', '8',
        '--flow-shift', '3.0', '--batched-cfg', 'off', '--video-frames', str(FRAMES),
        '--fps', str(FPS), '--vae-tiling', '--vae-tile-size', '256x256',
        '--flash-attn', 'off,diffusion=on', '-o', 'frame-%03d.png']


def render(prompt, shape, output, notify, job, source=None, *, engine='fastwan'):
    if shape not in SIZES:
        raise ValueError('Choose a landscape, portrait or square video.')
    if engine=='wan14':
        import media_profiles
        if not source:
            raise ValueError('Wan 2.2 A14B I2V requires a source image.')
        if not media_profiles.installed(engine):
            raise ValueError('Wan 2.2 A14B I2V is incomplete. Check the model drive.')
    elif engine!='fastwan' or not ready():
        raise ValueError('The local video generator is incomplete. Rerun setup to verify the files.')
    output = Path(output)
    poster = output.with_suffix('.jpg')
    if output.parent.resolve() != f.GENERATED.resolve() or output.suffix != '.mp4' or output.exists() or poster.exists():
        raise ValueError('Choose an unused video output in generated files.')
    size = SIZES[shape]
    try:
        with render_tools.session(prompt, notify, job) as temp:
            if source:
                render_tools.prepare_image(source, temp/'source.png', video_size=size)
            if engine=='wan14':
                argv = wan_command(size, media_profiles.files(engine))
            else:
                model, vae, encoder = (DIRECTORY / row[0] for row in ASSETS)
                # FastWan FullAttn uses its own fixed three-step flow schedule.
                argv = render_tools.command(size) + ['-M', 'vid_gen', '--diffusion-model', model,
                    '--vae', vae, '--t5xxl', encoder, '--sampling-method', 'lcm',
                    '--steps', '3', '--sigmas', '1,0.757,0.522,0', '--video-frames', str(FRAMES),
                    '--fps', str(FPS), '--vae-tiling', '--vae-tile-size', '256x256',
                    '--flash-attn', 'off,diffusion=on', '-o', 'frame-%03d.png']
                if source:
                    argv += ['--init-img', 'source.png']
            notify('Animating your image…' if source else 'Generating video locally…')
            render_tools.run(argv, temp, job, 7200 if engine=='wan14' else 3600,
                             'Video generation failed. Check available GPU memory and model files.', notify)
            notify('Encoding MP4 and checking all frames…')
            encode(temp, size, job)
            render_tools.check(job)
            (temp/'poster.jpg').replace(poster)
            (temp/'clip.mp4').replace(output)
        return output
    except Exception:
        output.unlink(missing_ok=True)
        poster.unlink(missing_ok=True)
        raise
