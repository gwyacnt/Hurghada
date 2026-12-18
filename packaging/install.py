"""Install into a private, version-marked user directory. No weights in the checkout."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile

PKG = Path(__file__).resolve().parent
SRC = PKG.parent / "app"
sys.path.insert(0,str(PKG))
try:
    import planning
finally:
    sys.path.pop(0)
DEPENDENCIES = """python3 python3-venv python3-bs4 python3-requests python3-pil python3-markdown-it
python3-cryptography python3-gi gir1.2-webkit2-4.1 python3-gi-cairo cmake ninja-build
bubblewrap libseccomp2 espeak-ng poppler-utils poppler-data fonts-dejavu-core git curl gnome-terminal
librsvg2-common libgtk-3-bin libglib2.0-bin pulseaudio-utils
zenity build-essential mesa-vulkan-drivers libvulkan1 zstd libgomp1 libjpeg62-turbo
libpng16-16t64 libwebp7 libtiff6 libopenjp2-7 libarchive13t64 libgif7 desktop-file-utils
ca-certificates iproute2 libcurl4t64 openssl libatomic1 libnuma1 libdrm-amdgpu1 libstdc++6
systemd libpam-systemd dbus-user-session sudo util-linux gzip tar xz-utils tzdata
nodejs fontconfig libexttextcat-data fonts-liberation fonts-noto-core fonts-noto-color-emoji ffmpeg
gir1.2-gtk-3.0 gsettings-desktop-schemas xdg-desktop-portal xdg-desktop-portal-gtk""".split()
VIDEO_DEPENDENCIES = """gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base
gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav gstreamer1.0-gl""".split()
WHISPER = "c331e9ca30b539cb5104150cabd654b6d6cd011c"
WHISPER_MODEL = ("60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
 "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin")
SD_CLI = ("1941732181fdeef66f864571ccbb2959dccc5eb9099307fba202a01e906bc79f",
 "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1248-c48ce01/sd-master-c48ce01-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip")
SD_MODEL = ("3f067a1b943cf162f2b8f8588f6cf5824bd5b4c7d1d88d87164b9ca123616549",
 "https://huggingface.co/stabilityai/sd-turbo/resolve/b261bac6fd2cf515557d5d0707481eafa0485ec2/sd_turbo.safetensors")
INTEGRATION = ("local-ai.service", "local-ai-engine.service", "org.localai.Workspace.desktop")

def run(*cmd, cwd=None, **options):
    subprocess.run([str(s) for s in cmd],check=True,cwd=cwd,**options)

def installed_packages():
    # Native binaries are required even when a foreign architecture is enabled.
    rows = subprocess.check_output(["/usr/bin/dpkg-query", "-W",
        "-f=${Package} ${Architecture} ${db:Status-Status}\\n"], text=True)
    return {name for name, arch, state in (line.split() for line in rows.splitlines())
            if arch in ("amd64", "all") and state == "installed"}

def missing_packages(installed, video):
    packages = DEPENDENCIES + (VIDEO_DEPENDENCIES if video else [])
    if not installed.intersection({"pipewire-pulse", "pulseaudio"}):
        packages.append("pipewire-audio")
    # The GTK fallback alone does not provide the screenshot portal.
    if "gnome" in os.environ.get("XDG_CURRENT_DESKTOP","").lower() or not installed.intersection({
            "xdg-desktop-portal-kde","xdg-desktop-portal-wlr","xdg-desktop-portal-hyprland"}):
        packages.append("xdg-desktop-portal-gnome")
    if not Path("/dev/kfd").exists():
        packages.append("firmware-amd-graphics")
    return [name for name in packages if name not in installed]

def install_packages(missing):
    # Only apt runs as root. The su fallback never interpolates user arguments.
    update = ["/usr/bin/apt-get", "update"]
    install = ["/usr/bin/apt-get", "install", "--no-install-recommends", "--no-remove", *missing]
    if Path("/usr/bin/sudo").exists():
        run("/usr/bin/sudo", *update)
        run("/usr/bin/sudo", *install)
    else:
        run("/usr/bin/su", "-s", "/bin/sh", "-c",
            shlex.join(update) + " && " + shlex.join(install), "root")

def check_video(*, playback=True):
    # Check the final container and both encoders entirely in memory. The
    # inputs are synthetic and never access a microphone, camera or desktop.
    clip = subprocess.check_output(["/usr/bin/ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
        "-i", "color=s=32x32:d=0.2", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.2",
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000",
        "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"], timeout=20)
    info = subprocess.check_output(["/usr/bin/ffprobe", "-v", "error", "-show_entries",
        "stream=codec_name,sample_rate", "-of", "json", "pipe:0"], input=clip, timeout=20)
    streams = json.loads(info).get("streams", [])
    if not any(s.get("codec_name")=="h264" for s in streams):
        raise SystemExit("FFmpeg could not produce an H.264 MP4.")
    if not any(s.get("codec_name")=="aac" and str(s.get("sample_rate"))=="48000" for s in streams):
        raise SystemExit("FFmpeg could not encode a 48 kHz AAC audio track.")
    if not playback:return
    with tempfile.TemporaryDirectory() as td:
        run("/usr/bin/python3", "-BI", "-c", """
import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst
Gst.init(None)
elements = ('playbin', 'qtdemux', 'h264parse', 'avdec_h264', 'videoconvert',
            'aacparse', 'avdec_aac', 'audioconvert', 'audioresample')
missing = [x for x in elements if not Gst.ElementFactory.find(x)]
if missing: raise SystemExit('Missing GStreamer playback elements: ' + ', '.join(missing))
""", env=dict(os.environ, GST_REGISTRY=str(Path(td)/"registry.bin")), timeout=45)

def check_system(install, video=True):
    if os.getuid()==0:raise SystemExit("Run setup as your desktop user. Only system packages require sudo.")
    distro = platform.freedesktop_os_release()
    if (platform.machine()!="x86_64" or sys.version_info[:2]!=(3,13)
            or distro.get("ID")!="debian" or distro.get("VERSION_ID")!="13"):
        raise SystemExit("This release targets Debian 13 x86-64 with /usr/bin/python3.13.")
    missing = missing_packages(installed_packages(), video)
    if missing:
        if not install: raise SystemExit("Missing Debian packages: "+" ".join(missing)+"\nRun ./setup to review apt's proposed changes.")
        install_packages(missing)
        remaining = missing_packages(installed_packages(), video)
        if remaining: raise SystemExit("Missing after apt installation: "+" ".join(remaining))
    if not os.access("/dev/kfd",os.R_OK|os.W_OK) or not any(os.access(p,os.R_OK|os.W_OK) for p in Path("/dev/dri").glob("renderD*")):
        raise SystemExit("No access to AMD compute and render devices. Review your render/video groups, sign in again and retry.")
    run("/usr/bin/python3","-BI","-c","import requests, bs4, PIL, markdown_it, cryptography, gi; gi.require_version('Gtk','3.0'); gi.require_version('WebKit2','4.1'); from gi.repository import WebKit2, Gtk")
    check_video(playback=video)
    # Check the actual user session and read-only worker isolation before fetching weights.
    run("systemctl","--user","show-environment",stdout=subprocess.DEVNULL,timeout=10)
    run("bwrap","--unshare-all","--die-with-parent","--ro-bind","/usr","/usr",
        "--symlink","usr/lib","/lib","--symlink","usr/lib64","/lib64","/usr/bin/true",timeout=10)
    ram=int(Path("/proc/meminfo").read_text().split("MemTotal:")[1].split()[0])/1048576
    print(f"Memory {ram:.1f} GiB. Systemd user session and offline workers ready.")
    vram=0.0
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*/device/mem_info_vram_total")):
        if "-" not in card.parts[-3] and (card.parent/"vendor").read_text().strip()=="0x1002":
            vram=max(vram,int(card.read_text())/2**30)
            print(f"AMD {card.parts[-3]} · {int(card.read_text())/2**30:.1f} GiB VRAM")
    print("System dependencies and AMD device access OK.",flush=True)
    return ram,vram

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def checked_file(path, sha):
    """Linked weights may be read from a mounted drive, never replaced or written."""
    if path.is_symlink():
        if (not path.is_file() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022
                or digest(path)!=sha):
            raise SystemExit(f"Cannot verify linked {path.name}. Check the model drive and permissions. The link was kept.")
        return True
    return path.is_file() and digest(path)==sha

def fetch(path,sha,url):
    if checked_file(path,sha):return
    tmp=path.with_name(path.name+".part")
    if tmp.is_symlink() or tmp.exists() and (not tmp.is_file() or tmp.stat().st_nlink!=1):
        raise SystemExit("Unsafe partial download: "+tmp.name)
    for attempt in range(2):
        try:
            run("curl","-q","-fL","--proto","=https","--proto-redir","=https","--connect-timeout","20","--retry","4",
                "--speed-time","100","--speed-limit","1024","-C","-","-o",tmp,url)
        except subprocess.CalledProcessError as e:
            if tmp.is_file() and digest(tmp)==sha:tmp.replace(path);return
            if e.returncode not in (33, 36) or attempt:raise
        else:
            if digest(tmp)==sha:tmp.replace(path);return
        tmp.unlink(missing_ok=True)
    raise SystemExit("Checksum failed for "+path.name)

# Only byte-identical retired Python sources shipped with earlier releases
# are eligible for removal. Keep extensions and any local modifications.
_RETIRED = frozenset((
    "1614a3d575c02562c4eb739d2ece7fb875a81720a303c0e19a4beac2b1ff4c4d",
    "17887281e16b489a79f5894ac7abc71b41680bcdee6a800d853ccaadcbafcc7b",
    "22b8b99051db1e4302af3ae8271d786bb56e24531f2acf951e0957faf4d53dc4",
    "3ed602ffd84d4371aceff1cf841e82a2d349a28c92b1321141de050a5debd7ef",
    "4fc534317af937820e9434bfc615f6bfa879721632cdd61e5452f24a02256e66",
    "816099737215e5f495081f91a12d50204932347714ef3212957e5cd34241a34c",
    "946f4c01d66f0528f6423a2401b682b81e99260ca33fcc8f8fc7ca637a84324f",
    "b1b1ab8ba49558d50750f25932feb535b9413a95d40f9d8132a01ca166245026",
    "e7a65a9ba57d3c5f0a3e316c456ea10e6629efa27b5318183c39b1a082392232",
))

def remove_obsolete(root, manifest):
    for path in root.glob("*.py"):
        if (path.name not in manifest and not path.is_symlink() and path.is_file()
                and path.stat().st_size <= 200_000 and digest(path) in _RETIRED):
            path.unlink()

def integration_path(name):
    return Path.home()/(".config/systemd/user" if name.endswith(".service") else ".local/share/applications")/name

def templates(root,name):
    text=(SRC/name).read_text()
    # Substitute the display name before the path. Custom install paths can contain a brand name.
    return tuple(text.replace("Zawty",label).replace("@APP_DIR@",str(root)).encode()
                 for label in ("Zawty","Hurghada","Local AI"))


def migrate_templates(root):
    # Only replace exact unmodified, previously shipped integration files.
    for name in INTEGRATION:
        target=integration_path(name)
        current,*previous=templates(root,name)
        if target.is_symlink() or not target.is_file() or target.read_bytes() not in previous:
            continue
        if (root/name).read_bytes()!=current or target.stat().st_uid!=os.getuid():
            raise SystemExit("Local integration changed while installing.")
        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as temp:
            temp.write(current)
        Path(temp.name).replace(target)


def legacy_install(root):
    """Recognize the original private layout only with all three installed templates."""
    if root.name!="LocalAI" or root.is_symlink() or not root.is_dir():return False
    for path in (root,root/"engine",root/"data"):
        if (path.is_symlink() or not path.is_dir() or path.stat().st_uid!=os.getuid()
                or path.stat().st_mode & 0o077):return False
    for path in (root/"data/web.key",root/"data/engine.key",root/"data/local.sqlite"):
        if (path.is_symlink() or not path.is_file() or path.stat().st_uid!=os.getuid()
                or path.stat().st_mode & 0o077 or path.stat().st_size<32):return False
    for name in INTEGRATION:
        expected=templates(root,name)
        for path in (root/name,integration_path(name)):
            if (path.is_symlink() or not path.is_file() or path.stat().st_uid!=os.getuid()
                    or path.stat().st_mode & 0o022 or path.read_bytes() not in expected):return False
    return True

def prefix_for(prefix):
    if prefix is not None:return prefix.expanduser().resolve()
    base=(Path.home()/".local/share/qwen-desk-kit").resolve()
    child=base/"LocalAI"
    if not (base/".qwen-desk-kit").exists() and legacy_install(child):return child
    return base

def check_portrait_dirs(root):
    for name in ("studio-models", "portrait-venv", "portrait-venv/bin", "portrait-venv/lib",
                 "portrait-venv/lib/python3.13", "portrait-venv/lib/python3.13/site-packages"):
        path=root/name
        mask=0o077 if "/" not in name else 0o022
        if path.is_symlink() or path.exists() and (not path.is_dir() or path.stat().st_uid!=os.getuid() or path.stat().st_mode & mask):
            raise SystemExit("Unsafe installation directory: "+name)
    env=root/"portrait-venv"
    python=env/"bin/python"
    if (env/"pyvenv.cfg").is_symlink() or python.is_symlink() and python.resolve()!=Path("/usr/bin/python3").resolve():
        raise SystemExit("Unexpected portrait environment link.")

def check_prefix(root):
    if not re.fullmatch(r"/[A-Za-z0-9._/-]+",str(root)):raise SystemExit("Choose an installation path without whitespace or shell characters.")
    if root.is_relative_to(PKG.parent) or PKG.parent.is_relative_to(root):raise SystemExit("Use a separate, private installation directory outside the source checkout.")
    marker=root/".qwen-desk-kit"
    if marker.is_symlink() or marker.exists() and (not marker.is_file() or marker.read_bytes()!=b"1\n"):
        raise SystemExit("Unrecognized installation marker. Keeping this directory unchanged.")
    if root.exists() and any(root.iterdir()) and not marker.is_file() and not legacy_install(root):
        raise SystemExit("This directory contains other files. Select an empty --prefix.")
    if root.exists() and (root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077):
        raise SystemExit("Choose a private directory you own with mode 0700.")
    check_portrait_dirs(root)
    for name in ("android","data","data/updates","data/generated","data/uploads","data/imported","cache","engine","engine/config",
                 "engine/runtime","engine/logs","engine/cache","engine/models","engine/share","voice","pictures","tools-venv"):
        path=root/name
        if path.is_symlink() or path.exists() and (not path.is_dir() or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o022):
            raise SystemExit("Unsafe installation directory: "+name)

# ZIP extractors can discard every Unix permission bit. Restore only
# executable entry points that are part of the reviewed source manifest.
LAUNCHERS = frozenset("""
android/build.sh desktop.py engine/bench.py engine/bin/strata engine/gemma-start.sh
engine/llama-start.sh engine/select.sh engine/staging/bootstrap.sh engine/staging/prepare.sh
engine/start.sh engine/strata-start.sh fallback.sh integration.py phone-access.sh
""".split())

# Update only byte-identical bundled defaults. An edited list, including
# an empty list that disables providers, is always the user's choice.
_PREVIOUS_SEARCH_CONFIGS = frozenset({
    '62641fa768b03f0ae5121d520663363922d8931097fbd7a8e59feaca4b8ba97e',
})

def stage(root):
    check_prefix(root)
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    marker=root/".qwen-desk-kit"
    if not marker.exists():
        with marker.open("x") as f:f.write("1\n")
    for name in ("data/generated","data/uploads","data/imported","cache","engine/runtime","engine/logs","voice","pictures"):
        (root/name).mkdir(parents=True,exist_ok=True)
    key=root/"data/updates/publisher.pem"
    key.parent.mkdir(mode=0o700,exist_ok=True)
    if not os.path.lexists(key):
        with key.open("xb") as target:
            target.write((PKG/"publisher.pem").read_bytes())
        key.chmod(0o600)
    for name in ("web.key","engine.key"):
        p=root/"data"/name
        if not p.exists():
            with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f:f.write(secrets.token_urlsafe(48)+"\n")
        if p.is_symlink() or p.stat().st_mode&0o077 or len(p.read_bytes().strip())<32:raise SystemExit("Unsafe credential file: "+name)
    manifest = (PKG/"manifest.txt").read_text().splitlines()
    for rel in manifest:
        p=SRC/rel;dest=root/rel
        if p.is_symlink() or not p.resolve().is_relative_to(SRC) or not dest.resolve().is_relative_to(root):raise SystemExit("Unsafe manifest entry.")
        if rel == "search_providers.json" and dest.is_file() and not dest.is_symlink():
            if digest(dest) not in _PREVIOUS_SEARCH_CONFIGS:
                continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        text=p.read_text()
        if rel in INTEGRATION:text=text.replace("@APP_DIR@",str(root))
        with tempfile.NamedTemporaryFile(mode="w",dir=dest.parent,delete=False) as f:
            f.write(text)
        tmp=Path(f.name);tmp.chmod(0o700 if rel in LAUNCHERS else 0o600);tmp.replace(dest)
    remove_obsolete(root, manifest)
    run("desktop-file-validate",root/INTEGRATION[-1])
    run("systemd-analyze","--user","verify",root/INTEGRATION[0],root/INTEGRATION[1])
    if not (root/"data/local.sqlite").exists():
        run("/usr/bin/python3","-B","-c","import chat;chat.init()",cwd=root)

def tools(root,repair=False):
    env=root/"tools-venv"
    if not (env/"bin/python").is_file():run("/usr/bin/python3","-m","venv",env)
    pip=(env/"bin/python","-m","pip","--disable-pip-version-check")
    run(*pip,"install",*(["--force-reinstall"] if repair else []),"--only-binary=:all:","--require-hashes","-r",PKG/"requirements.txt")
    run(*pip,"check")
    for line in (PKG/"ocr.sha256").read_text().splitlines():
        sha,url=line.split()
        p=root/"cache"/(sha+".deb")
        fetch(p,sha,url)
        run("dpkg-deb","-x",p,env/"ocr")

def voice(root,repair=False):
    src=root/"cache/whisper.cpp"
    dst=root/"voice"
    if repair or not (dst/"whisper-cli").is_file() or not (dst/"revision").exists() or (dst/"revision").read_text().strip()!=WHISPER:
        if not (src/".git").exists():run("git","init","-q",src)
        run("git","fetch","--depth","1","https://github.com/ggml-org/whisper.cpp.git",WHISPER,cwd=src)
        run("git","checkout","--detach",WHISPER,cwd=src)
        run("cmake","-G","Ninja","-S",src,"-B",src/"build","-DCMAKE_BUILD_TYPE=Release",
            "-DBUILD_SHARED_LIBS=OFF","-DWHISPER_BUILD_TESTS=OFF","-DWHISPER_BUILD_SERVER=OFF","-DGGML_NATIVE=ON")
        run("cmake","--build",src/"build",*(["--clean-first"] if repair else []),"--target","whisper-cli","-j4")
        shutil.copy2(src/"build/bin/whisper-cli",dst/"whisper-cli")
        shutil.copy2(src/"LICENSE",dst/"LICENSE")
        (dst/"revision").write_text(WHISPER+"\n")
    fetch(dst/"ggml-base.bin",*WHISPER_MODEL)
    run(dst/"whisper-cli","--help",stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def image_runtime(root):
    dst=root/"pictures"
    archive=root/"cache/sd-cli.zip"
    fetch(archive,*SD_CLI)
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=dst) as td:
        for i in z.infolist():
            name=Path(i.filename).name
            if name=="sd-cli" or ".so" in name or name.startswith("LICENSE"):
                if (dst/name).is_symlink():raise SystemExit("Keeping linked runtime file: "+name)
                p=Path(td)/name
                with p.open("xb") as out,z.open(i) as data:shutil.copyfileobj(data,out)
                p.chmod(0o700 if name=="sd-cli" else 0o600)
        if not (Path(td)/"sd-cli").is_file():raise SystemExit("Missing sd-cli in the verified runtime.")
        for p in Path(td).iterdir():p.replace(dst/p.name)
    run(dst/"sd-cli","--help",env=dict(os.environ,LD_LIBRARY_PATH=str(dst)),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def portraits(root):
    check_portrait_dirs(root)
    assets=runpy.run_path(str(SRC/"portrait_assets.py"))["ASSETS"]
    for name,(sha,url) in assets.items():
        if (not re.fullmatch(r"[a-z0-9_]+[.]onnx",name) or not re.fullmatch(r"[a-f0-9]{64}",sha)
                or not url.startswith("https://")):
            raise SystemExit("Invalid portrait model record.")
    env=root/"portrait-venv"
    models=root/"studio-models"
    for path in (env,models):path.mkdir(mode=0o700,exist_ok=True)
    python=env/"bin/python"
    if not python.is_file():run("/usr/bin/python3","-m","venv",env)
    pip=(python,"-I","-m","pip","--disable-pip-version-check")
    run(*pip,"install","--no-cache-dir","--only-binary=:all:","--require-hashes","-r",PKG/"portrait-requirements.lock")
    run(*pip,"check")
    run(python,"-BI","-c","import cv2, numpy, onnxruntime, PIL")
    for name,pair in assets.items():fetch(models/name,*pair)
    print("Portrait runtime and model files verified.",flush=True)

def images(root):
    image_runtime(root)
    fetch(root/"pictures/sd_turbo.safetensors",*SD_MODEL)
    portraits(root)


def setup_gemma(root):
    # ./setup uses isolated Python, so resolve the helper from this package only.
    sys.path.insert(0,str(PKG))
    try:
        import gemma
    finally:
        sys.path.pop(0)
    gemma.install(root,run,fetch)

def setup_video(root, *, images, video, source_models=False, omni_turbo=False, repair=False):
    sys.path.insert(0,str(PKG))
    try:
        import video as media
    finally:
        sys.path.pop(0)
    media.install(root,images=images,video=video,source_models=source_models,omni_turbo=omni_turbo,**({"repair":True} if repair else {}))

def companion(root):
    # This is a signed client with no keys. Downloading it never starts a gateway.
    apk=root/"android/Zawty.apk"
    apk.parent.mkdir(mode=0o700,exist_ok=True)
    fetch(apk,"409b1bfe8de323e240539de5d003ff5c4dc9bbb268dcb9ef111bfc21e78c31bf",
          "https://github.com/gwyacnt/Zawty/releases/download/v0.6.0/Zawty.apk")
    print("Verified companion APK:",apk)

def setup_phone(root):
    if not shutil.which("tailscale"):
        print("Phone access requires Tailscale. Its Debian repository, signing key and service will be installed system-wide.")
        if input("Add the official Tailscale repository and install Tailscale? [y/N] ").strip().lower()!="y":
            print("Phone setup skipped. The desktop installation is ready.")
            return
        files=[
            ("trixie.noarmor.gpg","3e03dacf222698c60b8e2f990b809ca1b3e104de127767864284e6c228f1fb39","/usr/share/keyrings/tailscale-archive-keyring.gpg"),
            ("trixie.tailscale-keyring.list","5a1b21b30892bf22fb5d7c4f52fefe9b65efda2100e82abba2e0849da2a2264b","/etc/apt/sources.list.d/tailscale.list")]
        for name,sha,dest in files:
            path=Path(dest)
            if path.is_symlink() or path.exists() and digest(path)!=sha:
                raise SystemExit("Existing Tailscale repository settings differ. Review "+dest)
            fetch(root/"cache"/name,sha,"https://pkgs.tailscale.com/stable/debian/"+name)
        for name,_,dest in files:
            if not Path(dest).exists():run("sudo","install","-o","root","-g","root","-m","644",root/"cache"/name,dest)
        run("sudo","apt-get","update")
        run("sudo","apt-get","install","tailscale")
    if subprocess.run(["systemctl","is-active","--quiet","tailscaled.service"]).returncode:
        run("sudo","systemctl","enable","--now","tailscaled.service")
    run(root/"phone-access.sh")

def check_integration(root,staging):
    # Refuse unrelated installations. Check the NEW templates before replacing the old ones.
    for name in INTEGRATION:
        target=integration_path(name)
        if not (target.exists() or target.is_symlink()):continue
        original=root/name
        expected=templates(root,name)
        matches=(not target.is_symlink() and target.is_file() and not original.is_symlink()
                 and original.is_file() and original.read_bytes() in expected
                 and target.stat().st_uid==os.getuid() and not target.stat().st_mode & 0o022)
        if not matches:
            if staging and not original.exists():continue
            raise SystemExit("Keeping an unrelated or modified launcher or service: "+str(target))
        if target.read_bytes() not in expected:
            raise SystemExit("Integration changed. Close Zawty and run python3 "+str(root/"integration.py")+" remove before updating.")
        if staging:raise SystemExit("Use a separate, empty --prefix for staging or planning.")

# The first desktop release could place just the finished weights on a second
# volume. Never let a preparer write through those links or replace them.
_QWEN_PROFILE = "qwen4-35b-a3b-ud-iq3_xxs"
_QWEN_FILES = {
    "models/qwen4-35b-a3b/trunk40-UD-IQ3_XXS.gguf": "65a93afc97bbe7e478f096e3528b52aa1e3719d4641347bfb87dc5354cb2b775",
    "models/qwen4-35b-a3b/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf": "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4",
    "models/qwen4-35b-a3b/mmproj-BF16.gguf": "db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e",
    "packs/"+_QWEN_PROFILE+"/dense.bin": "c7b4e47c870237806d035cc0829ffa8ecf56684c44ebcfb0f91f3c2effbcae5a",
}

def linked_qwen(root):
    engine=root/"engine"
    models=engine/"models"
    for folder in (models/"models",models/"packs",models/"models/qwen4-35b-a3b",models/"packs"/_QWEN_PROFILE):
        if folder.is_symlink():raise SystemExit("Keeping linked model directory unchanged: "+folder.name)
    dirs={models/Path(name).parent for name in _QWEN_FILES}
    links={str(p.relative_to(models)) for d in dirs for p in d.glob("*") if p.is_symlink()}
    if not links:return False
    print("Checking existing Qwen4 weights on the model drive.",flush=True)
    if not links<=_QWEN_FILES.keys() or not all(checked_file(models/name,sha) for name,sha in _QWEN_FILES.items()):
        raise SystemExit("Incomplete linked Qwen4 installation. Preserving the existing model files.")
    for name in ("qwen4.json","config/qwen4-run.json"):
        path=engine/name
        if path.is_symlink() or not path.is_file():raise SystemExit("Missing local profile for linked Qwen4 weights.")
    client=json.loads((engine/"qwen4.json").read_bytes())
    plan=json.loads((engine/"config/qwen4-run.json").read_bytes())
    args=plan.get("args",[])
    if not (client.get("context")==16384 and client.get("model")==_QWEN_PROFILE==plan.get("model_name")
            and plan.get("host")=="127.0.0.1" and plan.get("port")==18766 and plan.get("offline") is True
            and plan.get("backend")=="hip" and not plan.get("mcp_servers") and not plan.get("before_load")
            and "--max-context" in args and args[args.index("--max-context")+1:][:1]==["16384"]):
        raise SystemExit("Unexpected linked Qwen4 configuration. Existing files were kept.")
    return True

def activate(root):
    migrate_templates(root)
    run("/usr/bin/python3","-B",root/"integration.py","restore")
    run("systemctl","--user","restart","local-ai.service")


def repair_component(root,a):
    target=a.repair
    if target=="tools":tools(root,repair=True)
    elif target=="voice":voice(root,repair=True)
    elif target=="phone":companion(root)
    elif target=="gemma":setup_gemma(root)
    elif target=="chat":
        model=a.model or "qwen4"
        if model=="llama":
            run(root/"fallback.sh","--check")
        else:
            group=("qwen4","gyro") if model=="both" else (model,)
            for name in group:
                if name=="qwen4" and linked_qwen(root):
                    run(root/"engine/strata-start.sh","qwen4","--plan")
                    continue
                run(root/"engine/staging/bootstrap.sh",name)
                run(root/"engine/staging/prepare.sh",name)
    elif target in ("images","video"):
        if target=="images":images(root)
        else:image_runtime(root)
        setup_video(root,images=target=="images",video=target=="video",
                    source_models=a.with_source_models,omni_turbo=a.with_omni_turbo,repair=True)
    print(f"Verified {target}. Conversation data and active model selection kept.")


def main():
    parser=argparse.ArgumentParser(prog="./setup",description=__doc__,allow_abbrev=False)
    parser.add_argument("--prefix",type=Path,help="private installation directory (default: ~/.local/share/qwen-desk-kit)")
    parser.add_argument("--model",choices=["gyro","qwen4","both","llama"],help="primary model (default: Qwen4 High, keeps current selection on upgrade). 'both' also fetches Gyro.")
    gemma=parser.add_mutually_exclusive_group()
    gemma.add_argument("--with-gemma",action="store_true",help="include TrevorJS Gemma 4 12B BF16 and projector (the default)")
    gemma.add_argument("--skip-gemma",action="store_true",help="omit Gemma and the CPU conversion (55 GB of temporary space)")
    for flag,label in (("source-models","Wan 2.2 A14B for image-to-video (20 GB)"),
                       ("omni-turbo","Omni Turbo for noncommercial research and evaluation (13 GB)")):
        group=parser.add_mutually_exclusive_group()
        group.add_argument("--with-"+flag,action="store_true",default=True,help=argparse.SUPPRESS)
        group.add_argument("--skip-"+flag,action="store_false",dest="with_"+flag.replace("-","_"),help="omit "+label)

    parser.add_argument("--skip-images",action="store_true",help="omit the portrait renderer, SD Turbo and both FLUX.2 Klein image models (4B and 9B)")
    parser.add_argument("--skip-video",action="store_true",help="omit FastWan, both LTX 2.3 video profiles and playback plugins, keeping FFmpeg for media input")
    parser.add_argument("--skip-voice",action="store_true",help="omit local Whisper transcription, keeping the microphone test and read-aloud")
    parser.add_argument("--phone",action="store_true",help="open Tailscale pairing and optional wake setup in this terminal")
    parser.add_argument("--import-codex",action="store_true",help="import indexed local Codex chats from this account")
    parser.add_argument("--import-zip",type=Path,help="import a local export without altering its source")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--wizard",action="store_true",help="choose a hardware-sized model set and local drive")
    mode.add_argument("--repair",nargs="?",const="all",choices=("all","app","dependencies","chat","gemma","tools","voice","images","video","phone"),help="repair one component or the full installation")
    mode.add_argument("--backup",type=Path,metavar="FILE",help="save a private offline backup to a new file")
    mode.add_argument("--restore",type=Path,metavar="FILE",help="restore a trusted local backup and retain the prior data")
    mode.add_argument("--validate",action="store_true",help="run local chat, dictation, image and video checks on an installed desktop")
    mode.add_argument("--check",action="store_true",help="check prerequisites without modifying anything")
    mode.add_argument("--plan",action="store_true",help="stage application and signed engines, show plans without fetching weights or integrating")
    mode.add_argument("--stage-only",action="store_true",help="prepare and test a private copy without downloading chat models or registering services")
    a=parser.parse_args()
    if a.check:
        check_system(False,video=not a.skip_video)
        return
    root=prefix_for(a.prefix)
    if a.import_zip and not a.import_zip.expanduser().is_file():parser.error("Export file does not exist.")
    check_prefix(root)
    installed=(root/".qwen-desk-kit").is_file() or legacy_install(root)
    if a.backup or a.restore or a.validate or a.repair:
        if not installed:parser.error("Choose an existing installation with --prefix.")
        if a.backup or a.restore:
            command="backup" if a.backup else "restore"
            run("/usr/bin/python3","-BI",PKG/"maintenance.py",command,root,(a.backup or a.restore).expanduser().absolute())
            return
        if a.validate:
            run("/usr/bin/python3","-BI",PKG/"validate.py",root)
            return
    check_integration(root,a.stage_only or a.plan)
    hardware=check_system(True,video=not a.skip_video)
    if a.repair and a.repair not in ("all","app"):
        repair_component(root,a)
        return
    planning.guide(a,hardware,installed or a.plan or a.stage_only)
    primary=a.model or "qwen4"
    models=("qwen4","gyro") if primary=="both" else (primary,)
    reuse=not (a.plan or a.stage_only) and "qwen4" in models and linked_qwen(root)
    selection=root/"engine/config.json"
    keep_selection=a.model is None and selection.is_symlink() and selection.is_file()
    if keep_selection and os.readlink(selection) not in {"qwen4.json","gyro.json","gemma.json","iq4.json","inkling.json","llama.json"}:
        raise SystemExit("Unrecognized model selection. Existing configuration kept.")
    fresh=not (root/"engine/config.json").exists() and not (root/"engine/models").exists()
    recommended={"qwen4":70,"gyro":110,"both":165,"llama":10}[primary]
    if not a.skip_gemma and not a.stage_only:
        recommended+=55
        print("Including TrevorJS Gemma 4 12B BF16 with its vision projector and Vulkan backend (16,384 tokens).")
    if not a.skip_images:
        recommended+=9+12+2  # Klein 4B, 9B and the CPU portrait renderer
        print("Including SD Turbo and FLUX.2 Klein 4B and 9B image models.")
        print("Including portrait models for noncommercial research only. See CREDITS.md for terms. Use --skip-images to omit image models.")
    with_omni=a.with_omni_turbo and not a.skip_images
    if with_omni:
        recommended+=13
        print("Including Qwen Image 2.1 Omni Turbo for noncommercial research and evaluation. See CREDITS.md for terms.")
    if not a.skip_video:
        recommended+=18+48  # FastWan and both LTX sets
        print("Including FastWan and both LTX 2.3 profiles with their audio decoders.")
    if not a.skip_images and not a.skip_video:
        print("Including full-clip editing with person masks, motion tracking and original audio.")
    with_wan=a.with_source_models and not a.skip_video
    if with_wan:
        recommended+=20
        print("Including Wan 2.2 A14B for image-to-video.")
    if fresh and not installed and not (a.plan or a.stage_only) and a.prefix is None:
        root=planning.choose(root,recommended,a.wizard)
        check_prefix(root)
        check_integration(root,False)
    free=planning.available(root)
    print(f"Available storage {free:.1f} GB. Allow about {recommended} GB for a fresh installation with prepared files.",flush=True)
    if fresh and not (a.plan or a.stage_only) and free<recommended:
        raise SystemExit("Please free enough space or select a private --prefix on a larger disk before downloading models.")
    if not (a.plan or a.stage_only) and free<recommended and not (root/"engine/config.json").exists():
        print("Space is below the fresh-install estimate. The model planner reports download size only.",flush=True)
    progress=planning.Progress(recommended)
    progress.step(f"Installing Zawty in {root}")
    stage(root)
    if a.repair=="app":
        activate(root)
        print("Desktop app repaired. Models and preferences kept.")
        return
    progress.step("Checking chat weights",1)
    prepare=[model for model in models if model!="llama" and not (reuse and model=="qwen4")]
    if prepare and not a.stage_only:
        run(root/"engine/staging/bootstrap.sh","both" if len(prepare)>1 else prepare[0])
        for model in prepare:
            run(root/"engine/staging/prepare.sh",model,env=dict(os.environ,STRATA_PLAN_ONLY="1" if a.plan else "0"))
    if a.plan:return
    if reuse:run(root/"engine/strata-start.sh","qwen4","--plan",stdout=subprocess.DEVNULL)
    progress.step("Checking auxiliary models",{"qwen4":68,"gyro":108,"both":163,"llama":8}[primary])
    auxiliary=not a.skip_gemma and not a.stage_only
    if auxiliary:setup_gemma(root)
    progress.step("Installing local tools and speech",55 if auxiliary else 0)
    repair={"repair":True} if a.repair=="all" else {}
    tools(root,**repair)
    if not a.skip_voice:voice(root,**repair)
    progress.step("Checking media runtimes",1)
    if not a.skip_images:images(root)
    elif not a.skip_video:image_runtime(root)
    if not a.skip_images or not a.skip_video:
        setup_video(root,images=not a.skip_images,video=not a.skip_video,source_models=with_wan,omni_turbo=with_omni,**repair)
    progress.step("Testing the desktop",recommended-progress.done)
    run("/usr/bin/python3","-B","-m","unittest","discover","-q",cwd=root)
    if not a.skip_images and not a.skip_video:
        run(root/"portrait-venv/bin/python","-B","-m","unittest","-q","test_person_matte","test_video_edit_worker",cwd=root)
    if a.stage_only:
        print("Staged and tested. No desktop services registered.")
        return
    companion(root)
    if a.import_zip:run("/usr/bin/python3","-B",root/"sync_history.py","--apply","--export",a.import_zip.expanduser().resolve())
    if a.import_codex:run("/usr/bin/python3","-B",root/"sync_history.py","--codex","--apply")
    if not keep_selection:run(root/"engine/select.sh",models[0])
    activate(root)
    if a.phone:setup_phone(root)
    print("[100%] Installed in",root,"\nOpen Zawty in GNOME or run gtk-launch org.localai.Workspace.")

if __name__=="__main__":
    os.umask(0o077)
    main()
