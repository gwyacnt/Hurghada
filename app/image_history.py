"""Resolve visual follow-ups against local files on the selected chat branch."""
from dataclasses import dataclass
import json
from pathlib import Path

import features as f
import importer
import local_references
import media_profiles


_MISSING = 'The original source images are unavailable. Please attach them again.'


def implicit(trace, text):
    """Recognize v0.4.0 copies, but never confuse a desktop path with a follow-up."""
    if trace.get('uploadCount') != 0 or not trace.get('workflowPlan') or trace.get('unboundPaths'):
        return False
    try:
        return not local_references.scan(text)[1]
    except (ValueError, RuntimeError):
        return False


@dataclass
class History:
    recent: list
    views: dict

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


def branch(c, cid, mid):
    """Latest output and numbered inputs, never a sibling, imported chat or failed turn's copies."""
    parent = c.execute('SELECT parent_id FROM messages WHERE chat_id=? AND id=?', (cid, mid)).fetchone()
    if not parent or not parent[0]:
        return History([], {})
    return recent(c, cid, parent[0])


def recent(c, cid, leaf=None):
    """Scan once in branch order. Each output inherits the inputs of its own parent only."""
    import chat
    groups = {}
    for row in c.execute("""SELECT * FROM attachments WHERE chat_id=? AND source='local'
                            AND message_id IS NOT NULL ORDER BY rowid""", (cid,)):
        if chat._image_candidate(row):
            groups.setdefault(row['message_id'], []).append(row)
    if not groups:
        return History([], {})
    messages = importer.history(c, cid, leaf)
    traces = dict(c.execute("""SELECT mid,data FROM traces JOIN messages ON messages.id=mid
        WHERE messages.chat_id=? AND messages.role='user' AND messages.source='local'""", (cid,)))
    outputs, inputs, by_id, by_path = [], {}, {}, {}
    for msg in messages:
        if msg['source'] != 'local':
            continue
        mid = msg['id']
        rows = groups.get(mid, [])
        if msg['role'] == 'user':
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
    if not outputs:
        return History([], {})
    latest, originals = outputs[-1]
    views = {}
    if originals is not None:
        views['result'] = latest[0]
        for n, row in enumerate(originals[:media_profiles.MAX_IMAGES], 1):
            views['input'+str(n)] = row
        for older, source in reversed(outputs[:-1]):
            if source is not None and older[0]['path'] != latest[0]['path']:
                views['earlier'] = older[0]
                break
    return History([group for group, _ in reversed(outputs[-2:])], views)
