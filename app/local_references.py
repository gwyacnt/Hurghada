"""Turn desktop image paths in the current user turn into private chat attachments."""

from contextlib import ExitStack
import os
from pathlib import Path
import re
import stat
from urllib.parse import unquote

from PIL import Image, ImageOps

import approvals
import control
import features as f
import media_profiles


# Match a complete literal path, never a suffix inside an HTTP URL, a relative
# path, or a file://other-host URI. Quotes are optional, including with spaces.
_PATH = re.compile(
    # Skip complete non-local URLs before looking for a path after punctuation.
    r'''(?P<remote>\b(?!file://(?:localhost)?/)[a-z][a-z0-9+.\-]*://[^\s<>"'`]+)'''
    r'''|(?<![^\s'"`“‘(\[<,;:])'''
    r'(?P<uri>file:(?://(?:localhost)?)?)?'
    r'''(?P<path>~?/(?!/)(?:(?!://|(?<=[\s'"`“‘(\[<,;:])(?:~?/|file:/))[^\r\n\x00])*?'''
    r'\.(?:jpe?g|jfif|png|gif|webp))'
    r'''(?=$|[\s'"`”’)\]>,;]|[.!?:](?:\s|$)|\\\r?\n)''', re.I)
_MAX_BYTES = 128 * 1024**2
_FORMATS = ('JPEG', 'PNG', 'GIF', 'WEBP')


def scan(text, *, offset=0):
    """Number references in reading order, without checking whether they exist."""
    positions = {}

    def replace(match):
        if match['remote']:
            return match[0]
        value = match['path']
        if match['uri']:
            try:
                value = unquote(value, errors='strict')
            except UnicodeError:
                raise ValueError('Choose a valid local image file URL.') from None
            if not value.startswith('/') or value.startswith('//'):
                raise ValueError('Choose a local image file URL.')
        else:
            value = value.replace('\\ ', ' ')
        if not value.isprintable():
            raise ValueError('Choose an image path without control characters.')
        path = Path(value).expanduser()
        number = positions.setdefault(path, offset + len(positions) + 1)
        return 'Image ' + str(number)

    return _PATH.sub(replace, text), list(positions)


def _copy(path, dest, cleanup, seen):
    """Decode only a regular file. Save a clean first frame with no original metadata."""
    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('Select a regular image file, not a link or directory.')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(path, flags), 'rb') as src:
        info = os.fstat(src.fileno())
        if not os.path.samestat(before, info) or not stat.S_ISREG(info.st_mode):
            raise ValueError('The selected image changed. Choose it again.')
        if info.st_size > _MAX_BYTES:
            raise ValueError('Choose an image under 128 MiB.')
        identity = info.st_dev, info.st_ino
        if identity in seen:
            raise ValueError('Choose distinct image files.')
        seen.add(identity)
        with Image.open(src, formats=_FORMATS) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError('Image exceeds 40 megapixels.')
            frame = ImageOps.exif_transpose(image)
            alpha = 'A' in frame.getbands() or 'transparency' in frame.info
            frame = frame.convert('RGBA' if alpha else 'RGB')
            frame.info.clear()
            with dest.open('xb') as output:
                cleanup.callback(dest.unlink, missing_ok=True)
                os.fchmod(output.fileno(), 0o600)
                frame.save(output, 'PNG', compress_level=2)
                if output.tell() > _MAX_BYTES:
                    raise ValueError('The decoded image is too large. Attach a smaller copy.')


def import_images(c, cid, mid, d, refs, job):
    """Import only literal, approved references. Retry uses the saved attachments."""
    import chat

    if not refs:
        return ()
    retry = bool(d.get('retry'))
    if (d.get('_desktop') is not True or d.get('_workflow') or d.get('_resume') or d.get('continue')
            or retry and (not d.get('_reviewPathRetry') or d.get('retry') != mid)
            or job.get('chat', cid) != cid or job.get('user', mid) != mid):
        raise ValueError('Attach the images directly or use a new desktop request.')
    if d.get('tools',chat.preferences(c)['tools']) is not True:
        raise ValueError('Attach the images directly or enable local tools before using desktop paths.')
    epoch = d.get('_accessRevision')
    mode = control.state(c, cid)['mode']
    if mode not in ('ask', 'full'):
        raise ValueError('Attach the images directly or enable desktop access for this chat.')

    def check():
        if job.get('cancel'):
            raise InterruptedError()
        if type(epoch) is not int or control.revision() != epoch or control.state(c, cid)['mode'] != mode:
            raise ValueError('Desktop access changed. Please retry.')

    check()
    # The planner may provide image numbers, never filenames. Check the original
    # local user message independently before opening anything on the desktop.
    row = c.execute("""SELECT content FROM messages WHERE chat_id=? AND id=?
                       AND role='user' AND source='local'""", (cid, mid)).fetchone()
    originals = scan(row[0])[1] if row else None
    if originals != list(refs):
        raise ValueError('Choose images explicitly in the current message.')
    refs = originals
    count, images = c.execute("""SELECT count(*), count(*) FILTER (WHERE mime LIKE 'image/%')
                                 FROM attachments WHERE chat_id=? AND message_id=?""", (cid, mid)).fetchone()
    if images + len(refs) > media_profiles.MAX_IMAGES or count + len(refs) > 8:
        raise ValueError('Use up to four images and eight files in one message.')
    if retry or mode == 'ask':
        message = ('Copy these images into this chat for local processing? The originals stay unchanged.\n\n'
                   + '\n'.join(str(p) for p in refs))
        if not approvals.ask(job, epoch, 'Review image files', message, 'Import images'):
            raise ValueError('Image import was declined.')

    check()
    uploads = f.DATA / 'uploads'
    copies, seen = [], set()
    with ExitStack() as cleanup:
        try:
            if uploads.resolve(strict=True) != uploads:
                raise ValueError('The private upload folder is unavailable.')
            for source in refs:
                check()
                dest = uploads / chat.uid()
                _copy(source, dest, cleanup, seen)
                copies.append(dest)
        except InterruptedError:
            raise
        except FileNotFoundError:
            raise ValueError('That image was not found. Check the path and that the drive is connected, then retry.') from None
        except PermissionError:
            raise ValueError('The operating system denied access to that image. Check file permissions or attach it directly.') from None
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise ValueError('Could not import a local image. Check the drive, file permissions and image format.') from None
        with c:
            check()
            for index, copy in enumerate(copies, images + 1):
                chat.add_file(c, cid, mid, copy, f'Image {index}.png', 'image/png')
            check()
        cleanup.pop_all()
    return tuple(copies)
