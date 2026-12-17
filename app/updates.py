"""Desktop-only release discovery and local source ZIP staging.

The default boot path has no network access. The only online inputs are a public
release, its tag and its commit ID. No release script is extracted or executed.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
import zipfile

import requests

import features as f


VERSION = "v0.5.0"
_REPOSITORY = "gwyacnt/Hurghada"
_API = "https://api.github.com/repos/" + _REPOSITORY
_ARCHIVE = "https://codeload.github.com/" + _REPOSITORY + "/zip/"
_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
_SHA = re.compile(r"[0-9a-f]{40}")
_MAX = 32 * 1024**2
_DAY = 86400
_guard = threading.Lock()


def _version(tag):
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        raise ValueError("The release tag is invalid.")
    return tuple(int(part) for part in tag[1:].split("."))


def _get(url, accept, limit, destination=None):
    """Fixed public endpoints only. Never forward cookies, .netrc or local headers."""
    started = time.monotonic()
    size = 0
    digest = hashlib.sha256()
    data = bytearray()
    with requests.Session() as session:
        session.trust_env = False
        headers = {"Accept": accept, "User-Agent": "Hurghada-update-check", "Accept-Encoding": "identity"}
        with session.get(url, headers=headers, allow_redirects=False, stream=True, timeout=(5, 15)) as response:
            if response.status_code != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("GitHub could not provide this release. Try again later.")
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > limit or time.monotonic() - started > 90:
                    raise ValueError("The update exceeded the download limits.")
                if destination is None:
                    data.extend(chunk)
                else:
                    destination.write(chunk)
                    digest.update(chunk)
    return bytes(data) if destination is None else digest.hexdigest()


def _latest(c):
    try:
        info = json.loads(_get(_API + "/releases/latest", "application/vnd.github+json", 1024**2))
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError("Invalid release metadata.") from None
    if not isinstance(info, dict) or info.get("draft") is not False or info.get("prerelease") is not False:
        raise ValueError("Only a published stable release can be staged.")
    tag = info.get("tag_name")
    current = _read(c)
    version = _version(tag)
    if current["latest"] and version < _version(current["latest"]):
        raise ValueError("GitHub reported an older release. The previous record was retained.")
    sha = None
    if version > _version(VERSION):
        sha = _get(_API + "/commits/" + tag, "application/vnd.github.sha", 128).decode("ascii", "replace").strip()
        if not _SHA.fullmatch(sha):
            raise ValueError("The release commit could not be resolved.")
        if current["latest"] == tag and current["revision"] and current["revision"] != sha:
            raise ValueError("The release tag now points to a different commit. Review it manually.")
    with c:
        c.execute("UPDATE release_state SET latest=?,revision=? WHERE id=1", (tag, sha))


def _check_archive(path, tag, sha):
    # GitHub's generated source ZIP is unsigned. Structural checks are an
    # integrity screen only. Installing requires a separately approved signature.
    prefix = "Hurghada-" + sha + "/"
    with zipfile.ZipFile(path, "r") as bundle:
        items = bundle.infolist()
        if (len(items) > 4000 or sum(i.file_size for i in items) > 128 * 1024**2
                or bundle.comment != sha.encode("ascii")):
            raise ValueError("The archive does not match the requested commit or exceeds the size limit.")
        names = set()
        for item in items:
            name = item.filename
            parts = name.rstrip("/").split("/")
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (not name.startswith(prefix) or name in names or "\\" in name
                    or any(part in ("", ".", "..") for part in parts)
                    or name != item.orig_filename or kind not in (0, stat.S_IFREG, stat.S_IFDIR)
                    or item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                raise ValueError("Unexpected files in the release archive.")
            names.add(name)
        required = ("setup", "packaging/install.py", "packaging/manifest.txt", "app/updates.py")
        if not all(prefix + rel in names for rel in required) or bundle.testzip() is not None:
            raise ValueError("The release is incomplete or damaged.")
        info = bundle.getinfo(prefix + "app/updates.py")
        if info.file_size > 512 * 1024:
            raise ValueError("Invalid release version record.")
        match = re.search(rb"""^VERSION\s*=\s*['"](v[0-9.]+)['"]\s*$""", bundle.read(info), re.M)
        if not match or match[1].decode("ascii") != tag:
            raise ValueError("The app version in the archive does not match the release.")


def _path():
    return f.DATA / "updates" / "source.zip"


def _existing(row):
    path = _path()
    if not os.path.lexists(path):
        return False
    if (path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX
            or not row["digest"] or path.parent.is_symlink()):
        raise ValueError("The update location contains an unrecognized file. Review it manually.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != row["digest"]:
            raise ValueError("The staged ZIP changed. Review it manually.")
    return True


def _stage(c, tag):
    row = _read(c)
    sha = row["revision"]
    if (tag != row["latest"] or _version(tag) <= _version(VERSION)
            or not isinstance(sha, str) or not _SHA.fullmatch(sha)):
        raise ValueError("Check for a newer release before downloading.")
    path = _path()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    directory = path.parent.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or directory.st_mode & 0o077:
        raise ValueError("The updates directory must be private.")
    if _existing(row) and row["staged"] == tag:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        partial = Path(stream.name)
        try:
            digest = _get(_ARCHIVE + sha, "application/zip", _MAX, stream)
            stream.flush()
            os.fsync(stream.fileno())
            _check_archive(partial, tag, sha)
            os.replace(partial, path)
            with c:
                c.execute("UPDATE release_state SET staged=?,digest=? WHERE id=1", (tag, digest))
        finally:
            partial.unlink(missing_ok=True)


def _read(c):
    return dict(c.execute("SELECT * FROM release_state WHERE id=1").fetchone())


def _status(c):
    row = _read(c)
    latest = row["latest"]
    available = bool(latest and _version(latest) > _version(VERSION))
    result = dict(installed=VERSION, enabled=bool(row["enabled"]), downloads=bool(row["downloads"]),
                  checked=row["checked"], latest=latest, available=available, error=row["error"])
    import signed_updates
    try:
        key = signed_updates.trust()
    except Exception:
        key = ''
        result['error'] = 'Check the signing key and permissions.'
    result.update(publisher=key, automatic=bool(key and row['publisher'] == key))
    if row["staged"]:
        try:
            if _existing(row):
                result.update(path=str(_path()), digest=row["digest"], staged=row["staged"])
        except (ValueError, OSError):
            result["error"] = "The staged ZIP could not be verified. Review the updates directory manually."
    return result


def api(c, d):
    if d.get("_desktop") is not True:
        raise ValueError("Manage updates on the PC.")
    action = d.get("action", "status")
    if action not in ("status", "auto", "configure", "check", "stage", "remove"):
        raise ValueError("Unknown update action.")
    if not _guard.acquire(False):
        raise ValueError("Another update check is running. Please try again shortly.")
    try:
        with c:
            c.execute("""CREATE TABLE IF NOT EXISTS release_state(
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER DEFAULT 0, downloads INTEGER DEFAULT 0,
                checked REAL, latest TEXT, revision TEXT, staged TEXT, digest TEXT, error TEXT)""")
            if 'publisher' not in {r[1] for r in c.execute('PRAGMA table_info(release_state)')}:
                c.execute("ALTER TABLE release_state ADD COLUMN publisher TEXT DEFAULT ''")
            c.execute("INSERT OR IGNORE INTO release_state(id) VALUES(1)")
        row = _read(c)
        if action == "configure":
            enabled, downloads = d.get("enabled"), d.get("downloads")
            if type(enabled) is not bool or type(downloads) is not bool or downloads and not enabled:
                raise ValueError("Choose valid update preferences.")
            import signed_updates
            publisher = d.get('publisher','')
            if not isinstance(publisher, str) or publisher and (not downloads or publisher != signed_updates.trust()):
                raise ValueError('Verify the local publisher before enabling automatic installation.')
            if row['publisher'] and publisher != row['publisher']:
                signed_updates.api(c, dict(_desktop=True, action='cancel', _autoOnly=True))
            with c:
                c.execute("UPDATE release_state SET enabled=?,downloads=?,publisher=? WHERE id=1",
                          (enabled, downloads, publisher))
        if action == "remove":
            if _existing(row):
                import signed_updates
                signed_updates.api(c, dict(_desktop=True, action='cancel'))
                _path().unlink()
            with c:
                c.execute("UPDATE release_state SET staged=NULL,digest=NULL,error=NULL WHERE id=1")
        automatic = action == "auto"
        if automatic and (not row["enabled"] or row["checked"] and time.time() - row["checked"] < _DAY):
            return {"checkedNow": False}
        if action in ("auto", "check", "stage"):
            with c:
                if action != "stage":
                    c.execute("UPDATE release_state SET checked=? WHERE id=1", (time.time(),))
                c.execute("UPDATE release_state SET error=NULL WHERE id=1")
            try:
                if action == "stage":
                    _stage(c, d.get("tag"))
                else:
                    _latest(c)
                    latest = _read(c)
                    if automatic and latest["downloads"] and latest["revision"]:
                        _stage(c, latest["latest"])
                        if latest['publisher']:
                            import signed_updates
                            signed_updates.api(c,dict(_desktop=True, action='arm', _automatic=True,
                                tag=latest['latest'], digest=_read(c)['digest']))
            except (OSError, requests.RequestException, zipfile.BadZipFile, RuntimeError, EOFError):
                with c:
                    c.execute("UPDATE release_state SET error=? WHERE id=1",
                              ("Could not retrieve or validate the update. Check your connection and free space.",))
            except ValueError as exc:
                with c:
                    c.execute("UPDATE release_state SET error=? WHERE id=1", (str(exc)[:180],))
        return dict(_status(c), checkedNow=action in ("auto", "check"))
    finally:
        _guard.release()
