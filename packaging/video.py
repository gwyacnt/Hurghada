"""Install local image and video models, reusing verified files across setup runs."""
from pathlib import Path
import fcntl
import hashlib
import os
import runpy
import shutil
import stat
import subprocess

_app = Path(__file__).resolve().parents[1]/'app'
_records = runpy.run_path(str(_app/'video_assets.py'))
ASSETS, EDIT_ASSETS = _records['ASSETS'], _records['EDIT_ASSETS']
_studio = runpy.run_path(str(_app/'studio_assets.py'))
STUDIO_ASSETS = _studio['ASSETS']
SOURCE_ASSETS = _studio['SOURCE_ASSETS']

def matches(path, size, sha):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == sha

def fetch(path, size, sha, url, *, repair=False):
    if matches(path, size, sha):
        print('Verified', path.name, flush=True)
        return
    if path.is_symlink() or path.exists() and (not repair or not path.is_file()
            or path.stat().st_nlink!=1 or path.stat().st_uid!=os.getuid()):
        raise SystemExit(f'Unexpected media model at {path}. Verify it before retrying setup.')
    # Keep a mismatching original until the replacement passes size and SHA checks.
    def activate():
        if path.exists():
            import secrets
            old = path.with_name(path.name + '.damaged-' + secrets.token_hex(5))
            os.link(path, old, follow_symlinks=False)
            print('Saved original', old)
        partial.replace(path)
    partial = path.with_suffix(path.suffix+'.part')
    if partial.is_symlink() or (partial.exists() and
            (not partial.is_file() or partial.stat().st_nlink != 1 or partial.stat().st_uid != os.getuid())):
        raise SystemExit(f'Unsafe partial download at {partial}.')
    print(f'Downloading {path.name} ({size / 1e9:.2f} GB). Interrupted downloads can resume.', flush=True)
    for attempt in range(2):
        if partial.exists() and partial.stat().st_size >= size:
            if matches(partial, size, sha):
                activate()
                return
            partial.unlink()
        used = partial.stat().st_size if partial.exists() else 0
        if shutil.disk_usage(path.parent).free < size - used + 512 * 1024**2:
            raise SystemExit('Not enough space for '+path.name+'. Free space and rerun setup.')
        transfer = subprocess.run(['curl', '-q', '--fail', '--location', '--proto', '=https',
            '--proto-redir', '=https', '--connect-timeout', '30', '--speed-time', '100',
            '--speed-limit', '1024', '--retry', '4', '--continue-at', '-', '--output', partial, url])
        if transfer.returncode:
            if transfer.returncode not in (33, 36) or attempt:
                raise SystemExit('Media download interrupted. Rerun setup to resume '+path.name+'.')
        elif matches(partial, size, sha):
            activate()
            return
        partial.unlink(missing_ok=True)
    raise SystemExit('Media model checksum mismatch for '+path.name)

def install(root, *, images=True, video=True, source_models=False, omni_turbo=False, repair=False):
    if not (images or video):
        return
    root = Path(root)
    cli = root/'pictures/sd-cli'
    env = dict(os.environ, LD_LIBRARY_PATH=str(cli.parent))
    help_text = subprocess.check_output([cli, '--help'], env=env, stderr=subprocess.STDOUT, timeout=30)
    with_omni = omni_turbo and images
    if with_omni:
        required = (b'--llm_vision', b'--sigmas', b'--lora-model-dir', b'--ref-image')
        if not all(token in help_text for token in required):
            raise SystemExit('Install the pinned renderer for Qwen Image 2.1 Omni Turbo.')
    with_wan = source_models and video
    if with_wan:
        required = (b'--init-img', b'--high-noise-diffusion-model', b'--high-noise-steps')
        if not all(token in help_text for token in required):
            raise SystemExit('Install the pinned renderer for Wan 2.2 A14B image-to-video.')
    if video and not all(token in help_text for token in (b'vid_gen', b'--sigmas', b'--video-frames')):
        raise SystemExit('The installed sd-cli lacks video support. Reinstall the pinned image runtime.')
    if video:
        encoders = subprocess.check_output(['ffmpeg','-hide_banner','-encoders'], timeout=20)
        if b'libx264 ' not in encoders or b' aac ' not in encoders or not shutil.which('ffprobe'):
            raise SystemExit('Install the Debian ffmpeg package with libx264, AAC and ffprobe.')
    options={"repair":True} if repair else {}
    profiles = []
    if images:
        _install_group(root/'image-models', EDIT_ASSETS, **options)
        profiles.append('klein9')
        if with_omni:
            profiles.append('omni8')
        print('FLUX.2 Klein 4B image weights verified.', flush=True)
    if video:
        _install_group(root/'video-models', ASSETS, **options)
        profiles.extend(('ltx', 'ltx-open'))
        print('FastWan 2.2 5B, Wan VAE, UMT5 and H.264 video support verified.', flush=True)
    # Keep both profiles local. Downloading their weights never selects an engine.
    records = tuple(row for profile in profiles for row in STUDIO_ASSETS[profile])
    if with_wan:
        records += SOURCE_ASSETS['wan14']
    _install_group(root/'studio-models', records, **options)
    if with_omni:
        print('Qwen Image 2.1 Omni Turbo weights and 8-step adapter verified.', flush=True)
    if with_wan:
        print('Wan 2.2 A14B image-to-video weights verified.', flush=True)
    if images:
        print('FLUX.2 Klein 9B image weights verified.', flush=True)
    if video:
        print('Both LTX 2.3 video profiles and their audio decoders verified.', flush=True)

def _install_group(directory, records, **options):
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid() or stat.S_IMODE(directory.stat().st_mode) & 0o077:
        raise SystemExit('Media models require a private directory. Verified individual model links are supported.')
    lock_path = directory/'.setup.lock'
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError as exc:
        raise SystemExit('Cannot lock the media model directory safely.') from exc
    with os.fdopen(fd,'a') as lock:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise SystemExit('Unexpected media model lock file.')
        fcntl.flock(lock, fcntl.LOCK_EX)
        for record in records:
            fetch(directory/record[0], *record[1:], **options)
