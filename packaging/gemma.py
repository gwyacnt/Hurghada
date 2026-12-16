"""Local BF16 conversion. No third-party model code or shared Python environment."""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

PKG = Path(__file__).resolve().parent
REV = "159eb7a8a04efb31ed43887e4732ff3edccff8ac"
REPO = "https://huggingface.co/TrevorJS/gemma-4-12B-it-uncensored/resolve/" + REV + "/"
WEIGHTS = "model.safetensors"
SOURCE_BYTES = 23_919_549_408
PARAMETERS = 11_959_730_224
SOURCES = {
    "README.md": "d2994dbe94e6a1c3fce070b0b6efc5fe8e9aa4a7803b41f29c1479713bad352b",
    "chat_template.jinja": "36e3a42e5cf14cd0020e72d92e1fdd9970f59b82170e421f0cbe1bb42bead3f0",
    "config.json": "e2f0ed5be6953ea55699ae059528d8f44b2bcce731ae1b92bba41e900a58ce10",
    "generation_config.json": "a25eb12e10db66bd9d0c0fc2af0c27747c97905a5b7970034886577bd4f118fb",
    "tokenizer_config.json": "2440d3d0e82adc20d849630ff13c008d852b2e41545a785bb1deb449c9cbac68",
    "tokenizer.json": "a2619fe11b50dbed06ac443c51d757b354d0b62d64baa514404d4e84e6713519",
    WEIGHTS: "dd7fcab67274aea3adaf0f29fb6bc120b504f8b1a597124f03c15259e20c6f84",
}
PROCESSOR = ("6b938e76555b3e9946890770e1abcd442a4718f34041a58e8139dc8ad34545c9",
    "https://huggingface.co/google/gemma-4-12B-it/resolve/43c9d014b231474fa7212dbb48a762566c2b255d/processor_config.json")
CONVERTER = "3cf03257f219afbe7334045ff7c6a06ac68c627d"
PY_TREE = "0bfc14aa1385747bacf54032b64baf83b57eb70e9717c473ede7ebf8f60b46be"
WHEELS = "16a6917826a0a3420feb32331369746a6095e5696b7b79343ad0b9d29d9a670c"
VULKAN = ("95a90e0066b3f0b0f498c9466f822cfd9375ff7c8fdc985e1cfccf0d0d01d7d1",
    "https://github.com/ggml-org/llama.cpp/releases/download/b11157/llama-b11157-bin-ubuntu-vulkan-x64.tar.gz")
LICENSE = ("94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    "https://raw.githubusercontent.com/ggml-org/llama.cpp/53ed051ce5e8193652e449f43216ca3859454f49/LICENSE")
MODEL = "gemma-4-12B-it-uncensored-BF16.gguf"
PROJECTOR = "mmproj-BF16.gguf"
REQUIRED = {"llama-server", "libggml-vulkan.so", "libllama-server-impl.so", "libllama.so", "libmtmd.so"}
MARKER = ".gemma-verified.json"
# Exact outputs of the original desktop build, before it used inventory markers.
# Only this pair and its pinned server distribution may be adopted unmarked.
_ORIGINAL = {
    MODEL: "c6559028d2a98f994865103b8721cd06bebedf5b0ad4b7e7b2379341361c6a4c",
    PROJECTOR: "137581a4533544e5f7f153986a88909c6dc051ab71ffc9163d777c3be07042a8",
}
_ORIGINAL_RUNTIME = "b3128335029133234246511147070587ed63d3707a8563062526776a05fa1587"


def require(ok, message):
    if not ok:
        raise SystemExit("Gemma setup: " + message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe(path, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    require(kind and st.st_uid == os.getuid() and not st.st_mode & 0o022,
            "unsafe file or directory: " + path.name)


def folder(path):
    path.mkdir(mode=0o700, exist_ok=True)
    safe(path, True)
    return path


def download(path, sha, url, fetch):
    partial = path.with_name(path.name + ".part")
    for p in (path, partial):
        if os.path.lexists(p):
            safe(p)
    if path.name == WEIGHTS and partial.exists() and partial.stat().st_size >= SOURCE_BYTES:
        # A terminated process can leave a complete file before the atomic rename.
        # A Range request at EOF would then keep failing with HTTP 416.
        if digest(partial) == sha:
            partial.replace(path)
            return
        partial.unlink()
    fetch(path, sha, url)
    safe(path)


def inventory(path, *, linked_weights=False):
    result = {}
    for item in path.iterdir():
        if linked_weights and item.name in _ORIGINAL and item.is_symlink():
            require(item.is_file() and item.lstat().st_uid == os.getuid(),
                    "model drive unavailable or unsafe link for " + item.name)
            safe(item.resolve(strict=True))
        else:
            safe(item)
        if item.name != MARKER:
            result[item.name] = digest(item)
    return result


def prepared(path, pin, needed):
    """Reuse only an intact, completed installation. Leave all other files alone."""
    if not os.path.lexists(path):
        return False
    safe(path, True)
    marker = path/MARKER
    require(os.path.lexists(marker), "keeping unrecognized directory " + path.name)
    safe(marker)
    record = json.loads(marker.read_text())
    require(record.get("pin") == pin and needed <= record.get("files", {}).keys()
            and record["files"] == inventory(path, linked_weights=pin == REV), "existing files changed in " + path.name)
    return True


def original_install(dest, runtime):
    """Verify a mounted first-release installation without writing to either folder."""
    if not os.path.lexists(dest) or os.path.lexists(dest/MARKER):
        return False
    safe(dest, True)
    require({p.name for p in dest.iterdir()} == set(_ORIGINAL) and runtime.is_dir(),
            "keeping unrecognized model directory")
    safe(runtime, True)
    require(inventory(dest, linked_weights=True) == _ORIGINAL, "existing model files differ. Keeping them unchanged")
    # This release used hard links for the versioned library aliases. Never
    # write to them. Validate the complete mapping of filenames to digests.
    hashes = {}
    for path in runtime.iterdir():
        st = path.lstat()
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022,
                "unsafe runtime entry: " + path.name)
        hashes[path.name] = digest(path)
    require(hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest() == _ORIGINAL_RUNTIME
            and os.access(runtime/"llama-server", os.X_OK), "unrecognized original Vulkan runtime")
    return True


def publish(src, dest, pin):
    require(not os.path.lexists(dest), "destination already exists: " + dest.name)
    record = {"pin": pin, "files": inventory(src)}
    with (src/MARKER).open("x") as stream:
        json.dump(record, stream, sort_keys=True)
    src.rename(dest)


def unpack(archive, dest):
    """Select server and libraries only. Never extract paths or create archive links."""
    links, seen = {}, set()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            path = Path(member.name)
            require(not path.is_absolute() and ".." not in path.parts, "invalid archive path")
            name = path.name
            if name != "llama-server" and not re.fullmatch(r"lib[\w.+-]+\.so(?:\.\d+)*", name):
                continue
            require(name not in seen, "duplicate runtime file")
            seen.add(name)
            if member.issym() or member.islnk():
                target = Path(member.linkname)
                require(not target.is_absolute() and ".." not in target.parts, "unsafe library link")
                links[name] = target.name
                continue
            require(member.isfile() and 0 < member.size <= 256 * 2**20, "invalid binary")
            with tar.extractfile(member) as source, (dest/name).open("xb") as out:
                shutil.copyfileobj(source, out)
            (dest/name).chmod(0o700 if name == "llama-server" else 0o600)
    for name, target in links.items():
        chain = {name}
        while target in links:
            require(target not in chain, "cyclic library alias")
            chain.add(target)
            target = links[target]
        require(target in seen and (dest/target).is_file(), "missing library target")
        shutil.copyfile(dest/target, dest/name)
    require(REQUIRED <= seen, "incomplete Vulkan runtime")


def environment(build):
    # No inherited Git configuration, model tokens, plugin paths or GPU selection.
    return dict(PATH="/usr/bin:/bin", HOME=str(build), TMPDIR=str(build), LANG="C.UTF-8",
                GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0",
                HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                CUDA_VISIBLE_DEVICES="", HIP_VISIBLE_DEVICES="", ROCR_VISIBLE_DEVICES="",
                OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2",
                RAYON_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false")


def check_tree(repo):
    tree = hashlib.sha256()
    for path in sorted(repo.rglob("*.py"), key=lambda p: p.relative_to(repo).as_posix()):
        safe(path)
        tree.update(f"{digest(path)} {path.relative_to(repo).as_posix()}\n".encode())
    require(tree.hexdigest() == PY_TREE, "unexpected converter source files")


def converter(build, run):
    lock = PKG/"gemma-requirements.lock"
    require(digest(lock) == WHEELS, "unexpected converter wheel manifest")
    repo, venv = build/"llama.cpp", build/"venv"
    env = environment(build)
    run("git", "init", "-q", "--template=", repo, env=env)
    run("git", "fetch", "--depth=1", "--no-tags", "https://github.com/ggml-org/llama.cpp.git",
        CONVERTER, cwd=repo, env=env)
    run("git", "checkout", "-q", CONVERTER, "--", "convert_hf_to_gguf.py", "conversion", "gguf-py/gguf",
        cwd=repo, env=env)
    check_tree(repo)
    run("/usr/bin/python3", "-I", "-m", "venv", venv, env=env)
    python = venv/"bin/python"
    pip = (python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check")
    run(*pip, "install", "--no-index", "--no-deps", "--no-cache-dir", "--only-binary=:all:",
        "--require-hashes", "-r", lock, env=env)
    run(*pip, "check", env=env)
    return python, repo


def processor_compatible(model, processor):
    image = processor["image_processor"]
    vision = model["vision_config"]
    require(model["architectures"] == ["Gemma4UnifiedForConditionalGeneration"]
            and processor["processor_class"] == "Gemma4UnifiedProcessor"
            and image["max_soft_tokens"] == vision["num_soft_tokens"]
            and all(image[k] == vision[k] for k in ("patch_size", "pooling_kernel_size"))
            and processor["feature_extractor"]["feature_size"] == model["audio_config"]["audio_embed_dim"],
            "incompatible processor metadata")


def header(path):
    with path.open("rb") as stream:
        size = int.from_bytes(stream.read(8), "little")
        require(0 < size < 4 * 2**20, "invalid safetensors header")
        tensors = json.loads(stream.read(size))
    tensors.pop("__metadata__", None)
    require(tensors and all(t["dtype"] == "BF16" for t in tensors.values()),
            "expected exclusively BF16 source tensors")
    return size + 8, tensors


def compare(source, output, projector):
    """Compare every original tensor after the converter's layout changes. No inference."""
    import gguf
    import numpy as np

    reader = gguf.GGUFReader(output)
    def expect(name, value):
        field = reader.get_field(name)
        require(field is not None and field.contents() == value, "wrong GGUF field " + name)
    expect("general.file_type", int(gguf.LlamaFileType.MOSTLY_BF16))
    expect("general.architecture", "clip" if projector else "gemma4")
    expect("general.type", "mmproj" if projector else "model")
    if projector:
        expect("clip.vision.projector_type", "gemma4uv")
        expect("clip.audio.projector_type", "gemma4ua")
    else:
        expect("gemma4.block_count", 48)
        expect("tokenizer.chat_template", (source/"chat_template.jinja").read_text())
        expect("tokenizer.ggml.model", "gemma4")
    index = {t.name: t for t in reader.tensors}
    require(len(index) == len(reader.tensors), "duplicate output tensors")
    names = gguf.get_tensor_name_map(gguf.MODEL_ARCH.MMPROJ if projector else gguf.MODEL_ARCH.GEMMA4, 48)
    checkpoint = source/WEIGHTS
    offset, records = header(checkpoint)
    vision = json.loads((source/"config.json").read_text())["vision_config"]
    stride = vision["patch_size"] * vision["pooling_kernel_size"]
    count = 0
    for original, record in records.items():
        if ("language_model." in original) == projector:
            continue
        key = original.replace("language_model.", "")
        if key.endswith(("per_dim_scale", "layer_scalar", "pos_embedding")):
            key += ".weight"
        key = key.replace(".pos_norm.", ".patch_ln3.").replace("model.audio_tower.", "conformer.").replace(".linear.weight", ".weight")
        tensor = index.pop(names.get_name(key=key, try_suffixes=(".weight", ".bias")), None)
        start, stop = record["data_offsets"]
        numel = math.prod(record["shape"])
        require(tensor is not None and tensor.tensor_type.name in ("BF16", "F32") and
                2 * numel == stop - start == 2 * tensor.n_elements, "invalid tensor " + original)
        src = np.memmap(checkpoint, dtype="<u2", mode="r", offset=offset + start, shape=tuple(record["shape"]) or (1,))
        if original.endswith("pos_embedding"):
            src = src.transpose(1, 0, 2)
        if original.endswith(("patch_dense.weight", "patch_ln1.weight", "patch_ln1.bias")):
            src = src.reshape(*src.shape[:-1], stride**2, 3).swapaxes(-2, -1)
        src = src.reshape(-1)
        widened = tensor.tensor_type.name == "F32"
        dest = tensor.data.view("<u4" if widened else "<u2").reshape(-1)
        for pos in range(0, numel, 2**21):
            values = src[pos:pos + 2**21]
            if widened:
                values = values.astype("<u4") << 16
            require(np.array_equal(values, dest[pos:pos + 2**21]), "changed values in " + original)
        count += numel
    if not projector:
        rope = index.pop("rope_freqs.weight", None)
        require(rope is not None and np.array_equal(rope.data.reshape(-1),
                np.array([1.] * 64 + [1e30] * 192, dtype=np.float32)), "unexpected rotary scaling")
    require(count and not index, "missing or extra GGUF tensors")
    return count


def convert(cache, build, output, run, fetch):
    python, repo = converter(build, run)
    env = environment(build)
    source = folder(cache/"source")
    processor = cache/"processor_config.json"
    download(processor, *PROCESSOR, fetch)
    for name, sha in SOURCES.items():
        if name != WEIGHTS:
            download(source/name, sha, REPO + name, fetch)
    processor_compatible(json.loads((source/"config.json").read_text()), json.loads(processor.read_text()))
    print("Downloading the original 23.92 GB BF16 checkpoint. Interrupted transfers can resume.", flush=True)
    download(source/WEIGHTS, SOURCES[WEIGHTS], REPO + WEIGHTS, fetch)
    require({p.name for p in source.iterdir()} == set(SOURCES), "unexpected files in source cache")
    _, records = header(source/WEIGHTS)
    require(sum(math.prod(v["shape"]) for v in records.values()) == PARAMETERS, "unexpected model size")
    # The projector has separate processor metadata and exactly the same weights.
    projection = folder(build/"projection")
    for p in (processor, source/"config.json", source/"README.md", source/"generation_config.json", source/WEIGHTS):
        (projection/p.name).symlink_to(p)
    for src, name, flags in ((source, MODEL, ()), (projection, PROJECTOR, ("--mmproj",))):
        print("Converting", name, "on the CPU", flush=True)
        run(python, "-B", "-E", "-s", repo/"convert_hf_to_gguf.py", src, *flags, "--outtype", "bf16",
            "--model-name", "TrevorJS Gemma 4 12B it uncensored", "--outfile", output/name, cwd=build, env=env)
        safe(output/name)
    run(python, "-I", "-B", PKG/"gemma.py", "--verify", repo, source, output, cwd=build, env=env)


def install(root, run, fetch):
    """Add the model without selecting it or touching the default profile."""
    require(root.is_absolute() and root.resolve() == root, "expected a resolved installation path")
    safe(root, True)
    require(not root.stat().st_mode & 0o077, "use a private installation directory")
    engine = folder(root/"engine")
    models = folder(engine/"models")
    dest = models/"gemma4-12b"
    runtime = engine/"llama-vulkan"
    if original_install(dest, runtime):
        print("Verified existing TrevorJS BF16 weights, projector and Vulkan runtime.", flush=True)
        return
    cache = folder(folder(root/"cache")/"gemma-bf16-v1")
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another Gemma installation is running.") from None
        marker = cache/".managed"
        if not os.path.lexists(marker):
            require(not any(cache.iterdir()), "keeping an unrecognized cache directory")
            with marker.open("x") as stream:
                stream.write(REV + "\n")
        safe(marker)
        require(marker.read_text().strip() == REV, "different source already in cache")
        have_model = prepared(dest, REV, {MODEL, PROJECTOR})
        have_runtime = prepared(runtime, VULKAN[0], REQUIRED)
        if not have_model:
            # Account for an existing partial download without counting sparse holes.
            saved = 0
            source = folder(cache/"source")
            for name in (WEIGHTS, WEIGHTS + ".part"):
                if os.path.lexists(source/name):
                    safe(source/name)
                    saved = max(saved, (source/name).stat().st_blocks * 512)
            require(shutil.disk_usage(cache).free + min(saved, SOURCE_BYTES) >= 55_000_000_000,
                    "allow 55 GB of additional space for the original checkpoint, converter and outputs")
            require(shutil.disk_usage(models).free >= 26_000_000_000, "allow 26 GB on the model volume")
            mem = re.search(r"^MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)
            if mem and int(mem[1]) < 13 * 2**20:
                print("Conversion may need 13 GiB of available RAM. Consider closing other applications.", flush=True)
        if not have_runtime:
            archive = cache/"llama-b11157.tar.gz"
            download(archive, *VULKAN, fetch)
            with tempfile.TemporaryDirectory(dir=engine) as td:
                files = folder(Path(td)/"runtime")
                unpack(archive, files)
                download(files/"LICENSE", *LICENSE, fetch)
                run(files/"llama-server", "--version", cwd=files,
                    env=dict(environment(Path(td)), LD_LIBRARY_PATH=str(files)),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                publish(files, runtime, VULKAN[0])
        if not have_model:
            with tempfile.TemporaryDirectory(dir=cache) as build, tempfile.TemporaryDirectory(dir=models) as td:
                output = folder(Path(td)/"outputs")
                convert(cache, Path(build), output, run, fetch)
                publish(output, dest, REV)
            # Only the verified, installer-owned duplicate checkpoint is removed.
            (source/WEIGHTS).unlink()
        print("Gemma 4 BF16 and its projector are ready in Model settings.", flush=True)
    finally:
        os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[1] != "--verify":
        raise SystemExit("Use ./setup to install Gemma.")
    repo, source, output = map(Path, sys.argv[2:])
    check_tree(repo)
    sys.path.insert(0, str(repo/"gguf-py"))
    values = compare(source, output/MODEL, False) + compare(source, output/PROJECTOR, True)
    require(values == PARAMETERS, "some source parameters were not converted")
    print(f"Verified all {values:,} original parameter values.", flush=True)
