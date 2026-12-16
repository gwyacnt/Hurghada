"""Install into a private, version-marked user directory. No weights in the checkout."""
from __future__ import annotations
import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile

PKG = Path(__file__).resolve().parent
SRC = PKG.parent / "app"
DEPENDENCIES = """python3-venv python3-bs4 python3-requests python3-pil python3-markdown-it
python3-cryptography python3-gi gir1.2-webkit2-4.1 python3-gi-cairo cmake ninja-build
bubblewrap libseccomp2 espeak-ng poppler-utils poppler-data fonts-dejavu-core git curl gnome-terminal
librsvg2-common libgtk-3-bin libglib2.0-bin pulseaudio-utils
zenity build-essential mesa-vulkan-drivers libvulkan1 zstd libgomp1 libjpeg62-turbo
libpng16-16t64 libwebp7 libtiff6 libopenjp2-7 libarchive13t64 libgif7 desktop-file-utils
ca-certificates iproute2 libcurl4t64 openssl""".split()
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

def check_system(install):
    if os.getuid()==0:raise SystemExit("Run setup as your desktop user. Only system packages require sudo.")
    if platform.machine()!="x86_64" or sys.version_info[:2]!=(3,13) or platform.freedesktop_os_release().get("VERSION_ID")!="13":
        raise SystemExit("This release targets Debian 13 x86-64 with /usr/bin/python3.13.")
    missing=[]
    for name in DEPENDENCIES:
        p = subprocess.run(["dpkg-query","-W","-f=${db:Status-Status}\\n",name],capture_output=True)
        if b"installed" not in p.stdout.splitlines():missing.append(name)
    if missing:
        if not install: raise SystemExit("Missing Debian packages: "+" ".join(missing)+"\nRun ./setup to review apt's proposed changes.")
        run("sudo","apt-get","install","--no-install-recommends",*missing)
    if not os.access("/dev/kfd",os.R_OK|os.W_OK) or not any(os.access(p,os.R_OK|os.W_OK) for p in Path("/dev/dri").glob("renderD*")):
        raise SystemExit("No access to AMD compute and render devices. Review your render/video groups, sign in again and retry.")
    run("/usr/bin/python3","-I","-c","import requests, bs4, PIL, markdown_it, cryptography, gi; gi.require_version('WebKit2','4.1'); from gi.repository import WebKit2, Gtk")
    print("System dependencies and AMD device access OK.",flush=True)

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def fetch(path,sha,url):
    if path.exists() and digest(path)==sha:return
    tmp=path.with_name(path.name+".part")
    for attempt in range(2):
        try:
            run("curl","-q","-fL","--proto","=https","--proto-redir","=https","--connect-timeout","20","--retry","4",
                "--speed-time","100","--speed-limit","1024","-C","-","-o",tmp,url)
        except subprocess.CalledProcessError as e:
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
    "b1b1ab8ba49558d50750f25932feb535b9413a95d40f9d8132a01ca166245026",
    "e7a65a9ba57d3c5f0a3e316c456ea10e6629efa27b5318183c39b1a082392232",
))

def remove_obsolete(root, manifest):
    for path in root.glob("*.py"):
        if (path.name not in manifest and not path.is_symlink() and path.is_file()
                and path.stat().st_size <= 200_000 and digest(path) in _RETIRED):
            path.unlink()

def stage(root):
    if not re.fullmatch(r"/[A-Za-z0-9._/-]+",str(root)):raise SystemExit("Choose an installation path without whitespace or shell characters.")
    if root.is_relative_to(PKG.parent) or PKG.parent.is_relative_to(root):raise SystemExit("Use a separate, private installation directory outside the source checkout.")
    marker=root/".qwen-desk-kit"
    if root.exists() and any(root.iterdir()) and not marker.is_file():raise SystemExit("This directory contains other files. Select an empty --prefix.")
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:raise SystemExit("Choose a private directory you own with mode 0700.")
    marker.write_text("1\n")
    for name in ("data/generated","data/uploads","data/imported","cache","engine/runtime","engine/logs","voice","pictures"):
        (root/name).mkdir(parents=True,exist_ok=True)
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
            continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        text=p.read_text()
        if rel in INTEGRATION:text=text.replace("@APP_DIR@",str(root))
        with tempfile.NamedTemporaryFile(mode="w",dir=dest.parent,delete=False) as f:
            f.write(text)
        tmp=Path(f.name);tmp.chmod(0o700 if p.stat().st_mode&0o100 else 0o600);tmp.replace(dest)
    remove_obsolete(root, manifest)
    run("desktop-file-validate",root/INTEGRATION[-1])
    run("systemd-analyze","--user","verify",root/INTEGRATION[0],root/INTEGRATION[1])
    run("/usr/bin/python3","-B","-c","import chat;chat.init()",cwd=root)

def tools(root):
    env=root/"tools-venv"
    if not (env/"bin/python").is_file():run("/usr/bin/python3","-m","venv",env)
    pip=(env/"bin/python","-m","pip","--disable-pip-version-check")
    run(*pip,"install","--only-binary=:all:","--require-hashes","-r",PKG/"requirements.txt")
    run(*pip,"check")
    for line in (PKG/"ocr.sha256").read_text().splitlines():
        sha,url=line.split()
        p=root/"cache"/(sha+".deb")
        fetch(p,sha,url)
        run("dpkg-deb","-x",p,env/"ocr")

def voice(root):
    src=root/"cache/whisper.cpp"
    dst=root/"voice"
    if not (dst/"whisper-cli").is_file() or not (dst/"revision").exists() or (dst/"revision").read_text().strip()!=WHISPER:
        if not (src/".git").exists():run("git","init","-q",src)
        run("git","fetch","--depth","1","https://github.com/ggml-org/whisper.cpp.git",WHISPER,cwd=src)
        run("git","checkout","--detach",WHISPER,cwd=src)
        run("cmake","-G","Ninja","-S",src,"-B",src/"build","-DCMAKE_BUILD_TYPE=Release",
            "-DBUILD_SHARED_LIBS=OFF","-DWHISPER_BUILD_TESTS=OFF","-DWHISPER_BUILD_SERVER=OFF","-DGGML_NATIVE=ON")
        run("cmake","--build",src/"build","--target","whisper-cli","-j4")
        shutil.copy2(src/"build/bin/whisper-cli",dst/"whisper-cli")
        shutil.copy2(src/"LICENSE",dst/"LICENSE")
        (dst/"revision").write_text(WHISPER+"\n")
    fetch(dst/"ggml-base.bin",*WHISPER_MODEL)
    run(dst/"whisper-cli","--help",stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def images(root):
    dst=root/"pictures"
    archive=root/"cache/sd-cli.zip"
    fetch(archive,*SD_CLI)
    with zipfile.ZipFile(archive) as z:
        for i in z.infolist():
            name=Path(i.filename).name
            if name=="sd-cli" or ".so" in name or name.startswith("LICENSE"):
                p=dst/name
                with p.open("wb") as out,z.open(i) as data:shutil.copyfileobj(data,out)
                p.chmod(0o700 if name=="sd-cli" else 0o600)
    run(dst/"sd-cli","--help",env=dict(os.environ,LD_LIBRARY_PATH=str(dst)),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    fetch(dst/"sd_turbo.safetensors",*SD_MODEL)


def setup_gemma(root):
    # ./setup uses isolated Python, so resolve the helper from this package only.
    sys.path.insert(0,str(PKG))
    try:
        import gemma
    finally:
        sys.path.pop(0)
    gemma.install(root,run,fetch)

def setup_phone(root):
    # Only the explicit --phone path downloads the public APK or offers a VPN package.
    apk=root/"android/LocalAI.apk"
    fetch(apk,"7192012f1e818b99aa499438d8c25048ae4d683d8164cb338f55c001a074e2ac",
          "https://github.com/gwyacnt/qwen-desk-kit/releases/download/v0.1.0/LocalAI.apk")
    print("Verified companion APK:",apk)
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
        target=Path.home()/(".config/systemd/user" if name.endswith(".service") else ".local/share/applications")/name
        if not (target.exists() or target.is_symlink()):continue
        original=root/name
        expected=(SRC/name).read_text().replace("@APP_DIR@",str(root)).encode()
        matches=not target.is_symlink() and target.is_file() and original.is_file() and original.read_bytes()==target.read_bytes()
        if not matches:
            if staging and not original.exists():continue
            raise SystemExit("Keeping an unrelated or modified launcher or service: "+str(target))
        if expected!=target.read_bytes():
            raise SystemExit("Integration changed. Close Local AI and run python3 "+str(root/"integration.py")+" remove before updating.")
        if staging:raise SystemExit("Use a separate, empty --prefix for staging or planning.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix",type=Path,default=Path.home()/".local/share/qwen-desk-kit")
    parser.add_argument("--model",choices=["gyro","qwen4","both","llama"],default="qwen4")
    parser.add_argument("--with-gemma",action="store_true",help="also install TrevorJS Gemma 4 12B BF16 and its projector for Vulkan (55 GB extra during setup)")
    parser.add_argument("--skip-images",action="store_true",help="omit SD Turbo and its runtime")
    parser.add_argument("--skip-voice",action="store_true",help="omit local Whisper transcription, keeping the microphone test and read-aloud")
    parser.add_argument("--phone",action="store_true",help="open Tailscale pairing and optional wake setup in this terminal")
    parser.add_argument("--import-codex",action="store_true",help="import indexed local Codex chats from this account")
    parser.add_argument("--import-zip",type=Path,help="import a local export without altering its source")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--check",action="store_true",help="check prerequisites without modifying anything")
    mode.add_argument("--plan",action="store_true",help="stage application and signed engines, show plans without fetching weights or integrating")
    mode.add_argument("--stage-only",action="store_true",help="prepare and test a private copy without downloading chat models or registering services")
    a=parser.parse_args()
    root=a.prefix.expanduser().resolve()
    check_system(not a.check)
    if a.check:return
    if a.import_zip and not a.import_zip.expanduser().is_file():parser.error("Export file does not exist.")
    check_integration(root,a.stage_only or a.plan)
    stage(root)
    recommended={"qwen4":70,"gyro":110,"both":165,"llama":10}[a.model]
    if a.with_gemma:
        recommended+=55
        print("Gemma add-on: TrevorJS 12B original BF16, Google processor metadata, CPU conversion and llama.cpp Vulkan. The default model stays unchanged.")
    free=shutil.disk_usage(root).free/1e9
    print(f"Available storage {free:.1f} GB. Allow about {recommended} GB for a fresh installation with prepared files.")
    if not (a.plan or a.stage_only) and free<recommended and not (root/"engine/config.json").exists():
        print("Space is below the fresh-install estimate. The model planner reports download size only.",flush=True)
    models=("qwen4","gyro") if a.model=="both" else (a.model,)
    if not a.stage_only and a.model!="llama":
        run(root/"engine/staging/bootstrap.sh",a.model)
        for model in models:
            run(root/"engine/staging/prepare.sh",model,env=dict(os.environ,STRATA_PLAN_ONLY="1" if a.plan else "0"))
    if a.plan:return
    if a.with_gemma and not a.stage_only:setup_gemma(root)
    tools(root)
    if not a.skip_voice:voice(root)
    if not a.skip_images:images(root)
    run("/usr/bin/python3","-B","-m","unittest","discover","-q",cwd=root)
    if a.stage_only:
        print("Staged and tested. No desktop services registered.")
        return
    if a.import_zip:run("/usr/bin/python3","-B",root/"sync_history.py","--apply","--export",a.import_zip.expanduser().resolve())
    if a.import_codex:run("/usr/bin/python3","-B",root/"sync_history.py","--codex","--apply")
    run(root/"engine/select.sh",models[0])
    run("/usr/bin/python3","-B",root/"integration.py","restore")
    run("systemctl","--user","restart","local-ai.service")
    if a.phone:setup_phone(root)
    print("Installed in",root,"\nOpen Local AI in GNOME or run gtk-launch org.localai.Workspace.")

if __name__=="__main__":
    os.umask(0o077)
    main()
