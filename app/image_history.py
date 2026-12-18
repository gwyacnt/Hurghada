"""Resolve visual follow-ups against local files on the selected chat branch."""
from dataclasses import dataclass, field
import json
import mimetypes
from pathlib import Path
import re

import chat_titles
import features as f
import importer
import local_references
import media_profiles
import media_render


_MISSING = 'The original source images are unavailable. Please attach them again.'


def implicit(trace, text):
    """Recognize v0.4.0 copies, but never confuse a desktop path with a follow-up."""
    if trace.get('uploadCount') != 0 or not trace.get('workflowPlan') or trace.get('unboundPaths'):
        return False
    try:
        return not local_references.scan(text)[1]
    except (ValueError, RuntimeError):
        return False


@dataclass(frozen=True)
class Video:
    """A local clip, separate from the numbered image inputs."""
    id: str
    motion: str
    settings: dict
    _clip: Path = field(repr=False)
    pending: bool = False
    uploaded: bool = False

    def source(self):
        path = self._clip
        folder = f.DATA/'uploads' if self.uploaded else f.GENERATED
        if (self.pending or path.parent != folder or path.is_symlink()
                or (not self.uploaded and path.suffix != '.mp4')
                or f.allowed_file(path) != path or not 0 < path.stat().st_size <= 512*1024**2):
            raise ValueError('The selected video is unavailable. Attach its MP4 again.')
        return path

    def frame(self):
        """Check the MP4 and its private first frame only when selected for rendering."""
        import chat
        poster = self._clip.with_suffix('.jpg')
        try:
            if self.pending:
                if self._clip.parent != f.GENERATED or self._clip.is_symlink():
                    raise ValueError
                return chat._source_image({'path': str(self._clip)})[0]
            if (self._clip.parent != f.GENERATED or self._clip.suffix != '.mp4'
                    or self._clip.is_symlink() or poster.is_symlink()
                    or f.allowed_file(self._clip) != self._clip or not self._clip.stat().st_size
                    or f.allowed_file(poster) != poster):
                raise ValueError
            return chat._source_image({'path': str(poster)})[0]
        except (ValueError, OSError, RuntimeError):
            raise ValueError('The previous video or its preview is unavailable. Attach a frame or regenerate the video.') from None

    @property
    def poster(self):
        return self.frame()


def _motion(text):
    """Treat the old visual instruction as context, never a path or tool request."""
    if not isinstance(text, str) or not text:
        return ''
    try:
        media_render.validate_prompt(text)
        clean, _ = local_references.scan(f.validate_model_text(text))
    except (ValueError, RuntimeError):
        return ''
    if re.search(r"""(?i)://|(?:^|[\s"'‘“(<:])(?:~?/|\\|[a-z]:[\\/])""", clean):
        return ''
    clean = chat_titles._clean(clean)
    # Keep both the initial scene and the most recent changes across revisions.
    return clean if len(clean) <= 2000 else clean[:700] + ' … ' + clean[-1297:]


def _video(c, row):
    # Only the selected clip's own turn can supply its motion and settings.
    pair = c.execute("""SELECT a.data,u.content,t.data FROM messages m
        JOIN messages u ON u.id=m.parent_id AND u.chat_id=m.chat_id
        LEFT JOIN traces a ON a.mid=m.id LEFT JOIN traces t ON t.mid=u.id
        WHERE m.id=? AND m.chat_id=? AND m.role='assistant' AND m.source='local'
            AND u.role='user' AND u.source='local'""", (row['message_id'],row['chat_id'])).fetchone()
    if not pair:
        return None
    trace = json.loads(pair[0] or '{}')
    original = json.loads(pair[2] or '{}')
    plan = original.get('workflowPlan') or {}
    pending = row['mime'] != 'video/mp4'
    if pending:
        # Only a successfully reviewed still from an interrupted animation is
        # a resumable clip. An ordinary image supersedes the older video.
        if (not any(item.get('id') == row['id'] and item.get('kind') in ('draw','edit')
                    for item in trace.get('checkpoints', []))
                or not any(step.get('kind') == 'animate' and step.get('status') == 'failed'
                           for step in trace.get('workflow', {}).get('steps', []))):
            return None
        trace = dict(original.get('renderSettings', {}).get('animate', {}), video=True)
        if 'shape' in plan:
            trace['videoShape'] = plan['shape']
    settings = {}
    if type(trace.get('videoSeconds')) is int and trace['videoSeconds'] in media_profiles.DURATIONS:
        settings['videoSeconds'] = trace['videoSeconds']
    if trace.get('videoShape') in ('landscape','portrait','square'):
        settings['videoShape'] = trace['videoShape']
    if trace.get('videoSound') in media_profiles.SOUNDS:
        settings['videoSound'] = trace['videoSound']
    motion = _motion(trace.get('resolvedMotion'))
    if not motion and trace.get('video') and trace.get('promptMode') in ('enhanced','review'):
        motion = _motion(trace.get('renderPrompt'))
    if not motion and (trace.get('video') or original.get('video')):
        motion = _motion(plan.get('motion')) or _motion(pair[1])
    return Video(row['id'], motion, settings, Path(row['path']), pending)


@dataclass
class History:
    recent: list
    views: dict
    video: Video | None = None
    video_error: str = ''

    def use_uploads(self, rows):
        """A newer video selection always supersedes the older clip, even on error.

        Defer errors until the user actually requests a clip operation. A question
        about two videos, or a request to transcribe a WebM, is still valid.
        """
        if not rows:
            return
        self.video = None
        if len(rows) != 1:
            self.video_error = 'Attach a single MP4 to choose which video to edit.'
            return
        row = rows[0]
        if _video_type(row) != 'video/mp4':
            self.video_error = 'To edit this video, attach an H.264 MP4 with optional AAC audio.'
            return
        path = Path(row['path'] or '')
        # A previous generation can also be explicitly reattached from the chat.
        generated = path.parent == f.GENERATED and path.suffix == '.mp4'
        if not generated and path.parent != f.DATA/'uploads':
            self.video_error = 'The selected video is unavailable. Attach its MP4 again.'
            return
        self.video_error = ''
        self.video = Video(row['id'], '', {}, path, uploaded=not generated)

    def labels(self):
        names = {'result': 'Latest edited or generated image', 'earlier': 'Previous result'}
        return {key: names.get(key, 'Original Image '+key[5:]) for key in self.views}

    def can_repair(self, saved, rows, text):
        # The old runner could add aliases before binding failed. Never grant
        # access to new paths, reinterpret a rendered job, or replace uploads.
        plan = saved.get('workflowPlan', {})
        paths = {v['path'] for v in self.views.values()}
        return bool(self.views and implicit(saved, text) and plan.get('steps') == ['edit']
                    and not saved.get('renderSettings') and not saved.get('historyIds')
                    and rows and all(row['path'] in paths for row in rows))

    def select(self, plan, saved):
        keys = plan.get('history') or ['result']
        if not all(key in self.views for key in keys):
            raise ValueError(_MISSING)
        rows = [self.views[key] for key in keys]
        if len({row['path'] for row in rows}) != len(rows):
            raise ValueError('Choose distinct images from this conversation.')
        ids = [row['id'] for row in rows]
        if 'historyIds' in saved and (ids != saved['historyIds'] or saved.get('sourceImageCount') != len(ids)):
            raise ValueError(_MISSING)
        plan['history'] = keys
        plan.pop('previous', None)
        if 'edit' in plan['steps'] and len(rows) == 1:
            plan['base'] = 1
            plan.pop('portraitTransfer', None)
        return rows


def _video_type(row):
    mime = (row['mime'] or '').partition(';')[0].strip().lower()
    if not mime or mime == 'application/octet-stream':
        mime = mimetypes.guess_type(row['name'] or '')[0] or ''
    return mime if mime.startswith('video/') else ''


def video_uploads(c, cid, mid):
    return [row for row in c.execute("""SELECT id,path,name,mime FROM attachments
        WHERE chat_id=? AND message_id=? AND source='local'""", (cid, mid)) if _video_type(row)]


def branch(c, cid, mid):
    """Latest output and numbered inputs, never a sibling, imported chat or failed turn's copies."""
    parent = c.execute('SELECT parent_id FROM messages WHERE chat_id=? AND id=?', (cid, mid)).fetchone()
    if not parent or not parent[0]:
        return History([], {})
    return recent(c, cid, parent[0])


def recent(c, cid, leaf=None):
    """Scan once in branch order. Each output inherits the inputs of its own parent only."""
    import chat
    groups, clips, uploads = {}, {}, {}
    for row in c.execute("""SELECT * FROM attachments WHERE chat_id=? AND source='local'
                            AND message_id IS NOT NULL ORDER BY rowid""", (cid,)):
        if chat._image_candidate(row):
            groups.setdefault(row['message_id'], []).append(row)
        elif _video_type(row):
            uploads.setdefault(row['message_id'], []).append(row)
            path = Path(row['path'] or '')
            if row['mime'] == 'video/mp4' and path.parent == f.GENERATED and path.suffix == '.mp4':
                clips[row['message_id']] = row
    if not groups and not uploads:
        return History([], {})
    messages = importer.history(c, cid, leaf)
    traces = dict(c.execute("""SELECT mid,data FROM traces JOIN messages ON messages.id=mid
        WHERE messages.chat_id=? AND messages.role='user' AND messages.source='local'""", (cid,)))
    guides = {r[0] for r in c.execute("""SELECT mid FROM traces JOIN messages ON messages.id=mid
        WHERE messages.chat_id=? AND messages.role='assistant' AND messages.source='local'
            AND json_extract(data,'$.videoEdit')='propagate'""", (cid,))}
    outputs, inputs, by_id, by_path = [], {}, {}, {}
    latest_clip, selected = None, []
    for msg in messages:
        if msg['source'] != 'local':
            continue
        mid = msg['id']
        rows = groups.get(mid, [])
        if msg['role'] == 'assistant' and (mid in clips or rows):
            # A checked guide that survived a failed full-clip edit is a retry
            # checkpoint, never an unfinished animation or a replacement clip.
            if mid in guides and mid not in clips:
                continue
            # An edit followed by animation has both. A later still replaces
            # the clip, but text replies and failed turns without results do not.
            latest_clip = clips.get(mid) or rows[-1]
            selected = []
        if msg['role'] == 'user':
            if mid in uploads:
                latest_clip, selected = None, uploads[mid]
            trace = json.loads(traces.get(mid) or '{}')
            if implicit(trace, msg['content']):
                # No new attachments. Keep the numbered originals across edits,
                # while ignoring aliases created by the old history copier.
                if 'edit' in trace['workflowPlan'].get('steps', []):
                    ids = trace.get('historyIds', [])
                    parent = next((by_id[k] for k in ids if k in by_id), None)
                    if parent is None and not ids:
                        parent = next((by_path[r['path']] for r in reversed(rows)
                                       if r['path'] in by_path), None)
                    if parent is not None:
                        inputs[mid] = parent
                continue
            if rows:
                inputs[mid] = rows
                # A refinement may target an original directly. Its siblings
                # keep their numbers on the subsequent turn as well.
                for row in rows:
                    by_id[row['id']] = rows
                outputs.append((rows, None))
        elif msg['role'] == 'assistant' and rows:
            # A compound answer may include a retrieved photo and its edited version.
            generated = [r for r in rows if r['path'] and Path(r['path']).parent == f.GENERATED]
            result = (generated or rows)[-1]
            originals = inputs.get(msg['parent_id'], [])
            by_id[result['id']] = by_path[result['path']] = originals
            outputs.append(([result], originals))
    history = History([group for group, _ in reversed(outputs[-2:])], {})
    if latest_clip is not None:
        history.video = _video(c, latest_clip)
    history.use_uploads(selected)
    if not outputs:
        return history
    latest, originals = outputs[-1]
    views = history.views
    if originals is not None:
        views['result'] = latest[0]
        for n, row in enumerate(originals[:media_profiles.MAX_IMAGES], 1):
            views['input'+str(n)] = row
        for older, source in reversed(outputs[:-1]):
            if source is not None and older[0]['path'] != latest[0]['path']:
                views['earlier'] = older[0]
                break
    return history
