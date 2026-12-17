"""Remove only private files owned by a deleted chat, after its transaction commits."""
import contextlib
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat

import features as f


# Exact names minted by the app. Never use an attachment's display name.
_OWNED = {
    'uploads': re.compile(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}|[0-9a-f]{32}|Photo-[0-9a-f]{32}\.(?:png|jpg)'),
    # media_render and portrait mint 10-byte and 16-byte tokens respectively.
    'generated': re.compile(r'Image-(?:[0-9a-f]{20}|[0-9a-f]{32})\.png|Illustration-[0-9a-f]{8}\.png|'
                            r'Video-[0-9a-f]{32}\.mp4|[\w.-]{1,48}-[0-9a-f]{12}\.(?:pdf|docx|xlsx|pptx)'),
    'imported': re.compile(r'[0-9a-f]{64}'),
}
_POSTER = re.compile(r'Video-[0-9a-f]{32}\.jpg')
_FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def init(c):
    # File removal cannot be rolled back by SQLite. Commit the work list with the
    # deletion so a crash after commit leaves a retry, never a broken live chat.
    c.execute("""CREATE TABLE IF NOT EXISTS chat_file_cleanup(
        folder TEXT, name TEXT, device TEXT, inode TEXT, size INTEGER, modified INTEGER,
        PRIMARY KEY(folder,name))""")
    if c.execute('SELECT 1 FROM chat_file_cleanup LIMIT 1').fetchone():
        retry(c)


@contextlib.contextmanager
def _directory(folder):
    if (folder not in _OWNED or f.DATA.resolve(strict=True) != f.DATA or
            (folder == 'generated' and f.GENERATED != f.DATA / folder)):
        yield None
        return
    root = os.open(f.DATA, _FLAGS)
    try:
        try:
            fd = os.open(folder, _FLAGS, dir_fd=root)
        except (FileNotFoundError, NotADirectoryError):
            yield None
            return
        try:
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(root)


def _identity(fd, name):
    try:
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
        return None
    return str(st.st_dev), str(st.st_ino), st.st_size, st.st_mtime_ns


def queue(c, cid):
    """Record verified file identities before the foreign-key cascades run."""
    targets = set()
    for path, size, source in c.execute('SELECT path,size,source FROM attachments WHERE chat_id=?', (cid,)):
        if not isinstance(path, str) or not path or type(size) is not int:
            continue
        p = Path(path)
        folder = p.parent.name
        if folder != 'imported' and source != 'local':
            continue
        if folder not in _OWNED or p.parent != f.DATA / folder or not _OWNED[folder].fullmatch(p.name):
            continue
        targets.add((folder, p.name, size))
        if folder == 'generated' and p.suffix == '.mp4':
            # A missing clip can still have a private preview.
            targets.add((folder, p.with_suffix('.jpg').name, None))
    queued = set()
    for folder, name, size in targets:
        with _directory(folder) as fd:
            identity = _identity(fd, name) if fd is not None else None
            if identity is None or (size is not None and size != identity[2]):
                continue
            c.execute('INSERT OR REPLACE INTO chat_file_cleanup VALUES(?,?,?,?,?,?)',
                      (folder, name, *identity))
            queued.add((folder, name))
    return queued


def _references(c):
    # A library entry, a second chat, or a pending upload can own the same bytes,
    # including via a different spelling of the path or a symlink.
    refs, previews = set(), set()
    for path, in c.execute("""SELECT path FROM attachments UNION ALL
            SELECT path FROM pending UNION ALL SELECT path FROM files"""):
        if not path:
            continue
        p = Path(path)
        if p.suffix == '.mp4' or p.is_symlink():
            resolved = p.resolve()
            if resolved.suffix == '.mp4':
                previews.add(resolved.with_suffix('.jpg'))
        try:
            st = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        refs.add((str(st.st_dev), str(st.st_ino)))
    return refs, previews


def _discard(row, refs, previews):
    folder, name, *identity = row
    if folder not in _OWNED or not isinstance(name, str):
        return
    poster = folder == 'generated' and _POSTER.fullmatch(name)
    if not (_OWNED[folder].fullmatch(name) or poster):
        return
    if tuple(identity[:2]) in refs or (poster and f.GENERATED / name in previews):
        return
    with _directory(folder) as fd:
        if fd is None or _identity(fd, name) != tuple(identity):
            return
        if folder == 'imported':
            # This must be the content-addressed copy, never the source archive.
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd), 'rb') as src:
                if hashlib.file_digest(src, 'sha256').hexdigest() != name:
                    return
            if _identity(fd, name) != tuple(identity):
                return
        os.unlink(name, dir_fd=fd)


def retry(c, queued=None):
    """Report deferred cleanup without misrepresenting an already committed deletion."""
    try:
        with c:
            c.execute('BEGIN IMMEDIATE')
            refs, previews = _references(c)
            deferred = False
            for row in c.execute('SELECT * FROM chat_file_cleanup').fetchall():
                key = tuple(row[:2])
                try:
                    _discard(row, refs, previews)
                except OSError:
                    deferred |= queued is None or key in queued
                    continue
                c.execute('DELETE FROM chat_file_cleanup WHERE folder=? AND name=?', key)
        return deferred
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        return True
