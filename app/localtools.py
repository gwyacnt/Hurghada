"""Private, offline file tools for this Debian installation.

Only the caller chooses attachment paths and output directories. Never forward a
model-selected host path. All document parsers, synthesis, and arbitrary Python
execute in disposable, offline Bubblewrap sandboxes. There is no host fallback.
"""
from __future__ import annotations

import contextlib
import csv
import ctypes
import errno
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import subprocess
import sys
import textwrap
import threading
import time
import unicodedata
import zipfile

_ROOT = Path(__file__).resolve().parent
_ENV = _ROOT / "tools-venv"
_PACKAGES = _ENV / "lib/python3.13/site-packages"
_OCR = _ENV / "ocr/usr"
_LIBDIR = "/usr/lib/x86_64-linux-gnu"
_PYTHON = "/usr/bin/python3.13"
_FONTDIR = "/usr/share/fonts/truetype/dejavu"
_LANGS = ("eng", "nld", "ara")
_LIMIT = 128 * 1024 * 1024
_SLOTS = threading.BoundedSemaphore(2)
_FORMATS = ("pdf", "docx", "xlsx", "pptx")
_IMAGES = ("png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "pnm")
_TEXT = {"txt", "md", "rst", "mdx", "tex", "json", "jsonl", "ndjson", "csv", "tsv",
         "py", "pyi", "js", "ts", "tsx", "jsx", "html", "htm", "xml", "css", "scss",
         "yaml", "yml", "toml", "ini", "cfg", "conf", "log", "sql", "java", "kt", "rs",
         "go", "c", "cc", "cpp", "h", "hpp", "cs", "lua", "r", "sh", "bash", "zsh",
         "pl", "rb", "php", "ipynb", "svg", "srt", "vtt", "diff", "patch", "env.example"}


def capabilities() -> dict:
    """Quick inventory. The worker refuses to run if sandbox setup fails."""
    enabled = all(Path(p).exists() for p in ("/usr/bin/bwrap", "/usr/bin/prlimit",
                  _PYTHON, _LIBDIR + "/libseccomp.so.2", _PACKAGES))
    languages = [x for x in _LANGS if (_OCR / f"share/tesseract-ocr/5/tessdata/{x}.traineddata").exists()]
    return {"python": enabled,
            "documents": [f for f, lib in zip(_FORMATS, ("reportlab", "docx", "openpyxl", "pptx"))
                          if enabled and (_PACKAGES / lib).exists()],
            "voice": enabled and Path("/usr/bin/espeak-ng").is_file(),
            "ocr": bool(enabled and (_OCR / "bin/tesseract").exists() and languages),
            "ocr_languages": languages,
            "analysis_packages": [p for p in ("numpy", "pandas", "openpyxl", "pypdf", "PIL")
                                  if enabled and (_PACKAGES / p).exists()]}


@contextlib.contextmanager
def _filter(*, media_threads=False):
    """Export a native seccomp policy to an anonymous FD for bwrap."""
    lib = ctypes.CDLL(_LIBDIR + "/libseccomp.so.2")
    ptr, string, uint, integer = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint, ctypes.c_int
    lib.seccomp_init.argtypes, lib.seccomp_init.restype = [uint], ptr
    lib.seccomp_release.argtypes, lib.seccomp_release.restype = [ptr], None
    lib.seccomp_syscall_resolve_name.argtypes = [string]
    lib.seccomp_rule_add.argtypes = [ptr, uint, integer, uint]
    lib.seccomp_export_bpf.argtypes = [ptr, integer]
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("Unable to initialize the syscall filter")
    try:
        # No sockets (including loopback), subprocesses, mounts or nested namespaces.
        # Block process inspection, kernel keyring, and asynchronous syscall paths.
        blocked = """socket socketpair connect bind listen accept accept4 sendto sendmsg
            sendmmsg recvfrom recvmsg recvmmsg fork vfork clone clone3 unshare setns
            mount umount2 pivot_root open_tree move_mount fsopen fsconfig fsmount fspick
            mount_setattr ptrace process_vm_readv process_vm_writev pidfd_getfd bpf
            userfaultfd io_uring_setup io_uring_enter io_uring_register perf_event_open
            keyctl add_key request_key open_by_handle_at name_to_handle_at
            kexec_load reboot swapon swapoff init_module finit_module delete_module
            sethostname setdomainname syslog quotactl fanotify_init memfd_create""".split()
        for name in blocked:
            number = lib.seccomp_syscall_resolve_name(name.encode())
            if number < 0:raise RuntimeError("Unknown syscall " + name)
            if media_threads and name == "clone":
                # FFmpeg uses an I/O thread even with one codec thread. Allow only
                # CLONE_THREAD, never a separate process. clone3 has indirect flags,
                # so return ENOSYS there and let libc use the checked clone syscall.
                class Comparison(ctypes.Structure):
                    _fields_ = [("arg",uint),("op",integer),("mask",ctypes.c_uint64),("value",ctypes.c_uint64)]
                no_thread = Comparison(0, 7, 0x00010000, 0)  # SCMP_CMP_MASKED_EQ
                lib.seccomp_rule_add_array.argtypes = [ptr, uint, integer, uint, ctypes.POINTER(Comparison)]
                result = lib.seccomp_rule_add_array(ctx, 0x50000 | errno.EPERM, number, 1, ctypes.byref(no_thread))
            else:
                error = errno.ENOSYS if media_threads and name == "clone3" else errno.EPERM
                result = lib.seccomp_rule_add(ctx, 0x50000 | error, number, 0)
            if result:
                raise RuntimeError("Unable to install syscall restriction for " + name)
        with os.fdopen(os.memfd_create("sandbox-policy"), "w+b") as output:
            if lib.seccomp_export_bpf(ctx, output.fileno()):
                raise RuntimeError("Unable to build the syscall filter")
            output.seek(0)
            yield output.fileno()
    finally:
        lib.seccomp_release(ctx)


@contextlib.contextmanager
def _attachment(path):
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        attrs = os.fstat(fd)
        if not stat.S_ISREG(attrs.st_mode) or attrs.st_size > _LIMIT:
            raise ValueError("Attachments must be regular files under 128 MiB")
        yield fd, attrs.st_size
    finally:
        os.close(fd)


def _sandbox(mode, stdin=b"", files=None, *, args=(), timeout=12, max_output=1024 * 1024):
    """Run a bounded worker. Only explicit inputs and read-only runtime files are visible."""
    if not _SLOTS.acquire(timeout=10):
        raise RuntimeError("Both tool workers are busy. Please retry.")
    try:
        with contextlib.ExitStack() as stack:
            policy = stack.enter_context(_filter(media_threads=mode=="ffmpeg"))
            fds = [policy]
            media_fd = None
            limit = max(max_output, 512 * 1024)
            cmd = ["/usr/bin/prlimit", "--as=1073741824", f"--cpu={max(1, int(timeout)-1)}",
                   "--nofile=192", "--core=0", f"--fsize={limit}", "--",
                   "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--disable-userns",
                   "--assert-userns-disabled", "--die-with-parent", "--new-session",
                   "--cap-drop", "ALL", "--clearenv", "--hostname", "local-analysis",
                   "--seccomp", str(policy), "--symlink", "usr/lib", "/lib",
                   "--symlink", "usr/lib64", "/lib64", "--dir", "/input",
                   "--size", "33554432", "--tmpfs", "/tmp", "--chdir", "/tmp"]
            env = {"HOME": "/tmp", "PATH": "/usr/bin", "LANG": "C.UTF-8", "TZ": "UTC",
                   "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
                   "OMP_THREAD_LIMIT": "1", "NUMEXPR_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
            mounts = {_LIBDIR: _LIBDIR, "/usr/lib64": "/usr/lib64"}
            if mode in ("python", "worker"):
                mounts.update({_PYTHON: _PYTHON, "/usr/lib/python3.13": "/usr/lib/python3.13",
                               _PACKAGES: "/packages"})
                setup = "import sys; sys.path.insert(0, '/packages'); "
                if mode == "worker":
                    mounts[Path(__file__).resolve()] = "/worker.py"
                    mounts[_FONTDIR] = _FONTDIR
                    setup += "exec(compile(open('/worker.py','rb').read(),'/worker.py','exec'),{'__file__':'/worker.py','__name__':'__main__'})"
                else:
                    setup += "exec(compile(sys.stdin.read(),'<analysis>','exec'),{'__name__':'__main__'})"
                program = [_PYTHON, "-I", "-B", "-S", "-X", "utf8", "-c", setup]
            elif mode == "ocr":
                mounts[_OCR] = "/ocr"
                env.update({"TESSDATA_PREFIX": "/ocr/share/tesseract-ocr/5/tessdata",
                            "LD_LIBRARY_PATH": "/ocr/lib/x86_64-linux-gnu"})
                program = ["/ocr/bin/tesseract", "/input/source" if files else "stdin", "stdout",
                           "-l", "+".join(_LANGS)]
            elif mode == "voice":
                mounts["/usr/bin/espeak-ng"] = "/usr/bin/espeak-ng"
                program = ["/usr/bin/espeak-ng", "--stdout", "--stdin", "-b", "1", "-v"]
            elif mode in ("ffprobe", "ffmpeg"):
                if not files or list(files) != ["source"] or stdin:
                    raise ValueError("Choose one local media input")
                binary = "/usr/bin/" + mode
                mounts[binary] = binary
                # Debian's BLAS/LAPACK linker alternatives live outside the sandbox.
                env["LD_LIBRARY_PATH"] = ":".join(_LIBDIR + "/" + sub for sub in ("blas", "lapack", "pulseaudio"))
                program = [binary]
            elif mode == "pdftext":
                mounts["/usr/bin/pdftotext"] = "/usr/bin/pdftotext"
                mounts["/usr/share/poppler"] = "/usr/share/poppler"
                program = ["/usr/bin/pdftotext", "-f", "1", "-l", "250", "-enc", "UTF-8", "/input/source", "-"]
            elif mode == "pdfimage":
                mounts["/usr/bin/pdftoppm"] = "/usr/bin/pdftoppm"
                mounts["/usr/share/poppler"] = "/usr/share/poppler"
                page, = args
                args = ()
                program = ["/usr/bin/pdftoppm", "-f", page, "-l", page, "-scale-to", "1800",
                           "-singlefile", "-png", "/input/source"]
            else:
                raise ValueError("Unknown tool worker")
            for key, value in env.items():
                cmd += ["--setenv", key, value]
            for src, dst in mounts.items():
                cmd += ["--ro-bind", str(src), dst]
            total = 0
            if len(files or {}) > 24:
                raise ValueError("Choose up to 24 input files")
            for name, path in (files or {}).items():
                if (not isinstance(name, str) or name in ("", ".", "..") or len(name.encode()) > 240
                        or "/" in name or "\\" in name or any(ord(char) < 32 for char in name)):
                    raise ValueError("Use simple input filenames without directories")
                fd, length = stack.enter_context(_attachment(path))
                total += length
                if total > _LIMIT:
                    raise ValueError("Combined attachment size exceeds 128 MiB")
                if mode in ("ffprobe", "ffmpeg"):
                    # Preserve seekability for MP4 without exposing a path or enabling the file protocol.
                    media_fd = fd
                    continue
                fds.append(fd)
                cmd += ["--ro-bind-fd", str(fd), "/input/" + name]
            cmd += ["--remount-ro", "/", "--", *program, *args]
            # Both streams have hard kernel file size limits. No unbounded pipe capture.
            out = stack.enter_context(os.fdopen(os.memfd_create("output"), "w+b"))
            err = stack.enter_context(os.fdopen(os.memfd_create("errors"), "w+b"))
            try:
                result = subprocess.run(cmd, input=stdin if media_fd is None else None, stdin=media_fd,
                                        stdout=out, stderr=err, timeout=timeout,
                                        pass_fds=fds, env={"PATH": "/usr/bin", "LANG": "C.UTF-8"})
            except subprocess.TimeoutExpired:
                raise TimeoutError(f"Local tool exceeded {timeout:g} seconds") from None
            if result.returncode:
                err.seek(0)
                detail = err.read(4096).decode("utf-8", "replace").strip()
                raise RuntimeError(detail or "Local tool stopped at a CPU, memory, or output limit")
            out.seek(0)
            data = out.read(max_output + 1)
            if len(data) > max_output:
                raise ValueError("Tool output too large. Request a shorter result.")
            return data
    finally:
        _SLOTS.release()


def run_python(code: str, files: dict[str, str | Path] | None = None, *, timeout=10) -> str:
    """Execute Python 3.13 offline with selected read-only files under /input."""
    if not isinstance(code, str) or len(code.encode()) > 100_000:
        raise ValueError("Provide up to 100 KB of Python code")
    if not 0.1 <= timeout <= 20:
        raise ValueError("Timeout must be between 0.1 and 20 seconds")
    return _sandbox("python", code.encode(), files, timeout=timeout,
                    max_output=128_000).decode("utf-8", "replace").strip()


def _worker(request, source=None):
    data = json.dumps(request, ensure_ascii=False).encode()
    return _sandbox("worker", data, {"source": source} if source is not None else None,
                    max_output=16 * 1024 * 1024, timeout=20)


def extract_text(path, max_chars=50000, *, filename=None) -> str:
    """Extract plain text from a chosen file. Never follow links embedded in files."""
    if not isinstance(max_chars, int) or not 1 <= max_chars <= 2_000_000:
        raise ValueError("Choose a text limit between 1 and 2,000,000 characters")
    suffix = Path(filename or path).suffix.lower().lstrip(".")
    if suffix in _IMAGES:
        data = _sandbox("ocr", files={"source": path}, timeout=18, max_output=8_000_000)
    elif suffix == "pdf":
        data = _sandbox("pdftext", files={"source": path}, timeout=15, max_output=16_000_000)
        if not data.strip():
            # Scanned PDF preview. Never create an unbounded page queue or shared
            # intermediate files. Each parser sees one read-only input at a time.
            count = max(1, data.count(b"\x0c"))
            pages = []
            deadline = time.monotonic() + 20
            for page in range(1, min(5, count) + 1):
                seconds = deadline - time.monotonic()
                if seconds < 1:
                    break
                try:
                    image = _sandbox("pdfimage", files={"source": path}, args=(str(page),),
                                     timeout=min(6, seconds), max_output=14_000_000)
                    pages.append(_sandbox("ocr", stdin=image,
                                          timeout=max(0.1, deadline - time.monotonic()), max_output=2_000_000))
                except (RuntimeError, TimeoutError, ValueError):
                    if not pages:
                        raise
                    break
                if sum(map(len, pages)) >= max_chars * 4:
                    break
            data = b"\n\n".join(pages)
            if len(pages) < count:
                data = f"[OCR preview of the first {len(pages)} pages]\n".encode() + data
    elif suffix in ("docx", "pptx", "xlsx", "xlsm", "odt", "odp", "ods"):
        data = _worker({"action": "extract", "format": suffix, "length": max_chars}, path)
    else:
        with _attachment(path) as (fd, _):
            with os.fdopen(fd, "rb", closefd=False) as f:
                data = f.read(max_chars * 4 + 8)
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return data.decode("utf-16", "replace")[:max_chars].strip()
        if b"\0" in data or (suffix not in _TEXT and sum(c < 9 or 13 < c < 32 for c in data[:4096]) > 4):
            raise ValueError("This binary format has no local text extractor")
        if suffix not in _TEXT:
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("Unknown attachment format") from None
    return data.decode("utf-8-sig", "replace").replace("\x00", "")[:max_chars].strip()


def _save(output_dir, title, extension, data):
    directory = Path(output_dir)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    label = re.sub(r"[^\w.-]+", "-", unicodedata.normalize("NFC", title))[:48].strip(".-_") or "local"
    path = directory / f"{label}-{secrets.token_hex(6)}.{extension}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def create_document(format: str, title: str, content: str, output_dir) -> Path:
    """Generate an offline artifact. Use # headings and CSV/TSV for spreadsheets."""
    fmt = format.lower().lstrip(".")
    if fmt not in _FORMATS:
        raise ValueError("Choose PDF, DOCX, XLSX or PPTX")
    if not isinstance(content, str) or not content.strip() or len(content) > 250_000:
        raise ValueError("Provide 1 to 250,000 characters of content")
    title = " ".join(str(title).split())[:160] or "Untitled"
    data = _worker({"action": "generate", "format": fmt, "title": title, "content": content})
    if not data.startswith(b"%PDF-" if fmt == "pdf" else b"PK"):
        raise RuntimeError("The document writer produced invalid output")
    return _save(output_dir, title, fmt, data)


def speak(text: str, output_dir, voice="en") -> Path:
    """Synthesize speech locally, returning a WAV file without playing it."""
    if not isinstance(text, str) or not text.strip() or len(text) > 5000:
        raise ValueError("Provide up to 5,000 characters to read aloud")
    if not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{1,10}){0,2}", voice):
        raise ValueError("Use a language code such as en, en-us, nl or ar")
    data = _sandbox("voice", text.encode(), args=(voice,), timeout=15, max_output=32 * 1024 * 1024)
    if len(data) < 46 or data[:4] != b"RIFF" or data[36:40] != b"data":
        raise RuntimeError("No audio returned by the local voice")
    # eSpeak stdout uses synthetic lengths because it is a stream. Finalize the RIFF header.
    data = data[:4] + struct.pack("<I", len(data) - 8) + data[8:40] + struct.pack("<I", len(data) - 44) + data[44:]
    return _save(output_dir, "Speech", "wav", data)


# The rest executes only inside the worker. Use a single bounded parser for ZIP/XML.
def _office_text(fmt, limit):
    from defusedxml.ElementTree import fromstring
    pieces, size = [], 0

    def append(s):
        nonlocal size
        if s and not s.isspace() and size < limit:
            s = s[:limit-size]
            pieces.append(s)
            size += len(s) + 1

    def tag(el):
        return el.tag.rsplit("}", 1)[-1]

    with zipfile.ZipFile("/input/source") as z:
        members = z.infolist()
        if len(members) > 10_000 or sum(x.file_size for x in members) > 256 * 1024 * 1024:
            raise ValueError("Document expands beyond local safety limits")

        def xml(name):
            if z.getinfo(name).file_size > 64 * 1024 * 1024:
                raise ValueError("Document section exceeds 64 MiB")
            return fromstring(z.read(name), forbid_dtd=True)

        def ordered(pattern):
            names = [name for name in z.namelist() if re.fullmatch(pattern, name)]
            return sorted(names, key=lambda x: int(re.search(r"(\d+)\.xml$", x)[1]))

        if fmt in ("xlsx", "xlsm"):
            shared = []
            if "xl/sharedStrings.xml" in z.namelist():
                shared = ["".join(el.itertext()) for el in xml("xl/sharedStrings.xml") if tag(el) == "si"]
            titles = [el.get("name", "") for el in xml("xl/workbook.xml").iter() if tag(el) == "sheet"]
            for idx, name in enumerate(ordered(r"xl/worksheets/sheet\d+\.xml")):
                append(titles[idx] if idx < len(titles) else name)
                for row in xml(name).iter():
                    if size >= limit:
                        break
                    if tag(row) != "row":
                        continue
                    values = []
                    for cell in row:
                        if tag(cell) != "c":
                            continue
                        value = next((el.text for el in cell if tag(el) == "v"), None)
                        if cell.get("t") == "s" and value is not None:
                            value = shared[int(value)]
                        elif cell.get("t") == "inlineStr":
                            value = "".join(el.text or "" for el in cell.iter() if tag(el) == "t")
                        elif value is None:
                            value = next(("=" + (el.text or "") for el in cell if tag(el) == "f"), "")
                        values.append(value or "")
                    append("\t".join(values))
                if size >= limit:
                    break
        else:
            if fmt == "docx":
                names = ["word/document.xml"] + ordered(r"word/(?:header|footer)\d+\.xml")
            elif fmt == "pptx":
                names = ordered(r"ppt/slides/slide\d+\.xml")
            else:
                names = ["content.xml"]
            for name in names:
                for p in xml(name).iter():
                    if tag(p) not in ("p", "h"):
                        continue
                    if fmt in ("docx", "pptx"):
                        append("".join((x.text or "") if tag(x) == "t" else
                                       "\t" if tag(x) == "tab" else "\n" if tag(x) == "br" else ""
                                       for x in p.iter()))
                    else:
                        append("".join(p.itertext()))
                    if size >= limit:
                        break
                if size >= limit:
                    break
    return "\n".join(pieces)[:limit]


def _lines(content):
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            yield "heading", heading[2].strip()
        elif re.match(r"^[-*+]\s+", line):
            yield "list", line[2:].strip()
        else:
            yield "body", line


def _docx(title, content, output):
    from docx import Document
    from docx.shared import Pt, RGBColor, Cm
    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = "Local AI"
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.2)
    section.top_margin = section.bottom_margin = Cm(2)
    for name, size, color in (("Title", 27, "16344A"), ("Heading 1", 16, "006E70"),
                              ("Normal", 11.5, "233746"), ("List Bullet", 11.5, "233746")):
        style = doc.styles[name]
        style.font.name = "Liberation Sans"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_after = Pt(7)
        style.paragraph_format.line_spacing = 1.18
    doc.add_heading(title, level=0)
    for kind, line in _lines(content):
        if kind == "heading":
            doc.add_heading(line, level=1)
        else:
            doc.add_paragraph(line, style="List Bullet" if kind == "list" else "Normal")
    doc.save(output)


def _pdf(title, content, output):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph
    for name, suffix in (("LocalSans", ""), ("LocalBold", "-Bold")):
        pdfmetrics.registerFont(TTFont(name, f"{_FONTDIR}/DejaVuSans{suffix}.ttf"))
    doc = SimpleDocTemplate(output, pagesize=A4, topMargin=50, bottomMargin=60,
                            leftMargin=48, rightMargin=48, title=title, author="Local AI")
    styles = {}
    for kind, size, color, bold in (("title", 24, "#16344A", True), ("heading", 15, "#006E70", True),
                                     ("body", 10.5, "#233746", False), ("list", 10.5, "#233746", False)):
        styles[kind] = ParagraphStyle(kind, fontName="LocalBold" if bold else "LocalSans",
                                       fontSize=size, leading=size * 1.4, spaceAfter=8,
                                       spaceBefore=9 if kind == "heading" else 0,
                                       leftIndent=14 if kind == "list" else 0,
                                       bulletFontName="LocalSans", bulletIndent=1, textColor=colors.HexColor(color),
                                       keepWithNext=bold, splitLongWords=True)
    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#CCDADD"))
        canvas.line(54, 43, A4[0]-54, 43)
        canvas.setFillColor(colors.HexColor("#456477"))
        canvas.setFont("LocalSans", 9)
        canvas.drawRightString(A4[0]-54, 28, str(canvas.getPageNumber()))
        canvas.restoreState()
    items = [Paragraph(escape(title), styles["title"])]
    items.extend(Paragraph(escape(line), styles[kind], bulletText="•" if kind == "list" else None)
                 for kind, line in _lines(content))
    doc.build(items, onFirstPage=footer, onLaterPages=footer)


def _xlsx(title, content, output):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.properties.title = title
    sheet = book.active
    sheet.title = re.sub(r"[\\/*?\[\]:]", "-", title)[:31].strip("'") or "Data"
    sheet.sheet_view.showGridLines = False
    sample = content.strip().splitlines()[0]
    delim = "\t" if "\t" in sample else "|" if "|" in sample and "," not in sample else ";" if ";" in sample and "," not in sample else ","
    rows = csv.reader(io.StringIO(content.strip()), delimiter=delim, skipinitialspace=True)
    widths, n = {}, 0
    for row in rows:
        if delim == "|":
            row = [s.strip() for s in row]
            if row and not row[0]:
                row = row[1:]
            if row and not row[-1]:
                row = row[:-1]
            if all(re.fullmatch(r":?-{2,}:?", s) for s in row):
                continue
        if not row:
            continue
        n += 1
        if len(row) > 256 or n > 20_000:
            raise ValueError("Use a table up to 20,000 rows and 256 columns")
        height = 1
        for col, value in enumerate(row, start=1):
            if len(value) > 32767:
                raise ValueError("A spreadsheet cell exceeds 32,767 characters")
            cell = sheet.cell(n, col)
            if n > 1 and len(value) <= 15 and re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", value):
                cell.value = float(value) if "." in value else int(value)
            else:
                cell.value = value
                cell.data_type = "s"  # Never activate untrusted formulas, links, or DDE.
            widths[col] = min(54, max(widths.get(col, 12), len(value) + 4))
            height = max(height, sum(max(1, (len(part)+45)//46) for part in value.splitlines()))
            cell.font = Font(name="Liberation Sans", size=11, bold=n == 1, color="FFFFFF" if n == 1 else "233746")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if n == 1 or n % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="14546A" if n == 1 else "EDF5F5")
        sheet.row_dimensions[n].height = min(400, max(28 if n == 1 else 22, height * 16 + 6))
    for col, width in widths.items():
        sheet.column_dimensions[get_column_letter(col)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    book.save(output)


def _pptx(title, content, output):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Inches, Pt
    prs = Presentation()
    prs.core_properties.title = title
    prs.core_properties.author = "Local AI"
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    pages, head, body = [], title, []
    for kind, line in _lines(content):
        if kind == "heading":
            if body:
                pages.append((head, body))
                body = []
            elif head != title:
                pages.append((head, []))
            head = line
            continue
        for wrapped in textwrap.wrap(("•  " if kind == "list" else "") + line, width=59):
            if len(body) >= 9:
                pages.append((head, body))
                body = []
            body.append(wrapped)
    if body or not pages or pages[-1][0] != head:
        pages.append((head, body))
    if len(pages) > 160:
        raise ValueError("Reduce the text to 160 slides or fewer")
    def label(slide, left, top, width, height, text, size, color, bold=False):
        frame = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height)).text_frame
        frame.vertical_anchor = MSO_ANCHOR.TOP
        frame.margin_top = frame.margin_left = frame.margin_bottom = frame.margin_right = 0
        frame.word_wrap = False
        for idx, line in enumerate(text.split("\n")):
            p = frame.add_paragraph() if idx else frame.paragraphs[0]
            p.text = line
            p.font.name = "Liberation Sans"
            p.font.size, p.font.bold = Pt(size), bold
            p.font.color.rgb = RGBColor.from_string(color)
            p.space_after, p.line_spacing = Pt(4), Pt(size * 1.22)
    for idx, (heading, lines) in enumerate(pages, 1):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string("F6FAFA")
        stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.18), prs.slide_height)
        stripe.fill.solid()
        stripe.fill.fore_color.rgb = RGBColor.from_string("087D79")
        stripe.line.fill.background()
        label(slide, 0.85, 0.50, 11.9, 0.35, textwrap.shorten(title, width=75, placeholder="…") if title != heading else "", 13, "087D79", True)
        heading_lines = textwrap.wrap(heading, width=47)
        if len(heading_lines) > 2:
            raise ValueError("Shorten slide headings to roughly 90 characters")
        label(slide, 0.82, 0.98, 11.9, 1.3, "\n".join(heading_lines), 30, "16344A", True)
        label(slide, 0.85, 2.37, 11.9, 4.4, "\n".join(lines), 21, "233746")
        label(slide, 11.56, 6.90, 1.3, 0.32, f"{idx:02d} / {len(pages):02d}", 12, "456477")
    prs.save(output)


def _inside_worker():
    request = json.load(sys.stdin)
    fmt = request["format"]
    if request["action"] == "extract":
        sys.stdout.buffer.write(_office_text(fmt, request["length"]).encode())
    else:
        handler = {"pdf": _pdf, "docx": _docx, "xlsx": _xlsx, "pptx": _pptx}[fmt]
        clean = lambda v: re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)
        buf = io.BytesIO()
        handler(clean(request["title"]), clean(request["content"]), buf)
        sys.stdout.buffer.write(buf.getvalue())


if __name__ == "__main__" and __file__ == "/worker.py":
    _inside_worker()
