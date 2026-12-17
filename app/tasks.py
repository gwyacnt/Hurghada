"""One local inference slot, durable submissions, and explicit crash recovery.

Only the HTTP server owns the queue. Scheduled work runs in separate processes
and never starts another dispatcher or changes an existing queue on startup.
"""
from contextlib import closing
import json
import sqlite3
import threading
import time
import uuid

import control
import importer

_wake = threading.Event()
_steering = threading.Lock()
_notifications = False
_MAX_WAITING = 32


def init(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS local_tasks(
            id TEXT PRIMARY KEY, created REAL NOT NULL, state TEXT NOT NULL,
            desktop INTEGER NOT NULL, revision INTEGER, access TEXT,
            chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
            user_id TEXT REFERENCES messages(id) ON DELETE CASCADE,
            reply_id TEXT REFERENCES messages(id) ON DELETE CASCADE,
            leaf TEXT, predecessor TEXT, request TEXT, error TEXT, directions TEXT);
        CREATE INDEX IF NOT EXISTS local_tasks_state ON local_tasks(state, created);
        CREATE INDEX IF NOT EXISTS local_tasks_chat ON local_tasks(chat_id);
    """)


def recover(c):
    # A command may have completed before the crash. Never replay it, nor a
    # waiting request whose permissions, project, branch or web policy may differ.
    with c:
        c.execute("""UPDATE local_tasks SET state='interrupted',
            error='Interrupted before a reply was saved. Check any external effects before retrying.'
            WHERE state='running'""")
        c.execute("""UPDATE local_tasks SET state='paused',error='Paused after a restart. Review before resuming.'
            WHERE state='queued'""")
        _prune(c)


def _prune(c):
    c.execute("""DELETE FROM local_tasks WHERE state IN ('complete','cancelled','failed')
        AND id NOT IN (SELECT predecessor FROM local_tasks WHERE predecessor IS NOT NULL AND request IS NOT NULL)
        AND created < ?""", (time.time() - 7 * 86400,))


def _notify(message):
    """Send only fixed, content-free text to the local session bus."""
    if not _notifications:
        return
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        args = GLib.Variant('(susssasa{sv}i)', (
            'Local AI', 0, 'dialog-information', 'Local AI', message, [],
            {'transient': GLib.Variant('b', True)}, 6000))
        bus.call_sync('org.freedesktop.Notifications', '/org/freedesktop/Notifications',
                      'org.freedesktop.Notifications', 'Notify', args, None,
                      Gio.DBusCallFlags.NONE, 1500, None)
    except Exception:
        # Headless sessions and missing notification daemons are normal.
        pass


def _background(message):
    if _notifications:
        try:
            threading.Thread(target=_notify, args=(message,), daemon=True).start()
        except RuntimeError:
            pass  # Notifications must not prevent a decision or a saved reply.


def needs_review(job):
    if job.get('_tracked') and job.get('_taskDesktop') and not job.get('cancel'):
        _background('A request is waiting for your review.')


def submit(c, d, begin):
    """Called under chat_change, which also serializes dispatch and disposal."""
    import chat
    key = str(uuid.uuid4())
    desktop = d.get('_desktop') is True
    # The preceding reply may have committed between a client's last poll
    # and pressing Enter. Never accidentally branch off the unanswered turn.
    prior = d.pop('afterJob', None)
    if prior and d.get('id') and d.get('leaf'):
        previous = c.execute('''SELECT state,reply_id FROM local_tasks
            WHERE id=? AND chat_id=? AND user_id=?''', (prior, d['id'], d['leaf'])).fetchone()
        if previous and previous['state'] == 'complete':
            d['leaf'] = previous['reply_id']
        elif previous and previous['state'] != 'running':
            raise ValueError('The preceding request did not finish. Check the chat before sending.')
    if (not chat.lock.locked() and not chat.workflow_chats(c)
            and not c.execute("SELECT 1 FROM local_tasks WHERE state='queued'").fetchone()):
        d.update(_taskId=key, _taskDesktop=desktop)
        return begin(c, d)
    if d.get('desktopDraft') or d.get('retry') or d.get('continue'):
        raise ValueError('Wait for the current request before retrying or using a one-time desktop choice.')
    text = d.get('text', '')
    files = d.get('files', [])
    if (not isinstance(text, str) or len(text.strip()) > 16000 or not isinstance(files, list)
            or len(files) > 8 or not (text.strip() or files)):
        raise ValueError('Queue a message of up to 16,000 characters and up to eight files.')
    if any(not isinstance(item, dict) or item.get('kind') not in ('attachment', 'file', 'upload')
           or not isinstance(item.get('id'), str) for item in files):
        raise ValueError('Choose an available attachment.')
    if c.execute("SELECT count(*) FROM local_tasks WHERE request IS NOT NULL").fetchone()[0] >= _MAX_WAITING:
        raise ValueError('The queue is full. Review pending tasks before adding another.')
    cid, leaf = d.get('id') or None, d.get('leaf') or None
    predecessor = None
    if cid:
        current = chat.getrow(c, "SELECT current_id FROM chats WHERE id=?", (cid,))[0]
        leaf = leaf or current
        if leaf:
            chat.getrow(c, "SELECT id FROM messages WHERE id=? AND chat_id=?", (leaf, cid))
        # Chain only requests on the same branch. Another branch must keep its
        # own parent, even when both branches belong to the same conversation.
        row = c.execute("""SELECT id FROM local_tasks WHERE chat_id=? AND (
            (state='running' AND user_id IS ?) OR (state='queued' AND leaf IS ?))
            ORDER BY rowid DESC LIMIT 1""", (cid, leaf, leaf)).fetchone()
        predecessor = row[0] if row else None
    elif leaf:
        raise ValueError('Choose an existing chat for this branch.')
    access = control.state(c, cid)['mode'] if desktop else 'off'
    transient = {'permissionToken', 'allow', 'desktopDraft', 'inlineReview'}
    payload = json.dumps({k: v for k, v in d.items() if not k.startswith('_') and k not in transient},
                         ensure_ascii=False)
    if len(payload.encode()) > 512 * 1024:
        raise ValueError('This request is too large to queue.')
    with c:
        c.execute("""INSERT INTO local_tasks(id,created,state,desktop,revision,access,chat_id,leaf,predecessor,request)
            VALUES(?,?,'queued',?,?,?,?,?,?,?)""",
            (key, time.time(), desktop, control.revision(), access, cid, leaf, predecessor, payload))
    _wake.set()
    return {'queued': True, 'job': key, 'chat': cid}


def running(c, d, cid, mid):
    """Commit this transition in the same transaction as the user message."""
    key = d.get('_taskId')
    if not key:
        return
    if d.get('_queued'):
        updated = c.execute("""UPDATE local_tasks SET state='running',chat_id=?,user_id=?,request=NULL,
            error=NULL,leaf=? WHERE id=? AND state='queued'""", (cid, mid, d.get("leaf"), key))
        if not updated.rowcount:
            raise ValueError('This task is no longer queued.')
    else:
        c.execute("""INSERT INTO local_tasks(id,created,state,desktop,chat_id,user_id,leaf)
            VALUES(?,?,'running',?,?,?,?)""", (key, time.time(), d['_taskDesktop'], cid, mid, d.get('leaf')))


def save_directions(c, job, parent):
    for text in job.get('_applied', ()):
        parent = importer.append(c, job['chat'], 'user', text, parent)
    return parent


def saved(c, job, reply):
    if job.get('_tracked'):
        c.execute("""UPDATE local_tasks SET state='complete',reply_id=?,directions=NULL
            WHERE id=?""", (reply, job['id']))


def finished(job, saved):
    if not job.get('_tracked'):
        return
    import chat
    try:
        if not saved:
            state = 'cancelled' if job.get('cancel') else 'failed'
            with closing(chat.connect()) as c, c:
                c.execute("""UPDATE local_tasks SET state=?,error=? WHERE id=? AND state='running'""",
                          (state, job.get('error', 'Task stopped before saving a reply.'), job['id']))
    finally:
        _wake.set()
        if not job.get('cancel'):
            _background('Reply ready.' if saved and not job.get('error') else 'A request needs attention.')


def _parent(c, row):
    if not row['predecessor']:
        return row['leaf']
    parent = c.execute("""SELECT reply_id FROM local_tasks WHERE id=? AND chat_id=? AND state='complete'""",
                       (row['predecessor'], row['chat_id'])).fetchone()
    if not parent or not parent[0]:
        raise ValueError('The preceding request did not finish. Open the chat and resend this draft.')
    return parent[0]


def dispatch(c):
    """Start at most one waiting request. No lock is held during generation."""
    import chat
    if chat.lock.locked() or chat.workflow_chats(c):
        return False
    with chat.chat_change():
        if chat.lock.locked():
            return False
        row = c.execute("SELECT * FROM local_tasks WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
        if not row:
            return False
        try:
            if row['desktop'] and (row['revision'] != control.revision()
                                   or row['access'] != control.state(c, row['chat_id'])['mode']):
                raise ValueError('Desktop settings changed. Review access before resuming.')
            d = json.loads(row['request'])
            d.update(_taskId=row['id'], _taskDesktop=bool(row['desktop']), _queued=True,
                     _desktop=bool(row['desktop']), _autoMedia=True, _orchestrate=True,
                     id=row['chat_id'], leaf=_parent(c, row))
            chat._begin(c, d)
        except Exception as exc:
            error = str(exc)[:280] if isinstance(exc, ValueError) else 'Could not start this task. Review the saved draft.'
            with c:
                c.execute("""UPDATE local_tasks SET state='paused',error=? WHERE id=? AND state='queued'""",
                          (error, row['id']))
            _wake.set()
            return False
        return True


def _worker():
    import chat
    while True:
        _wake.wait()
        _wake.clear()
        try:
            with closing(chat.connect()) as c:
                if not dispatch(c) and c.execute("SELECT 1 FROM local_tasks WHERE state='queued'").fetchone():
                    # The inference lock can also be occupied by a model switch,
                    # which has no chat completion signal to wake the dispatcher.
                    _wake.wait(1)
                    _wake.set()
        except (ValueError, sqlite3.Error, OSError):
            # A brief chat edit or an offline index refresh can hold the lock.
            time.sleep(.5)
            _wake.set()


def start():
    import chat
    global _notifications
    with closing(chat.connect()) as c:
        recover(c)
    _notifications = True
    threading.Thread(target=_worker, name='local-task-queue', daemon=True).start()


def snapshot(c, key):
    # Recovery for a poll after a restart or after the live job cache rolls over.
    row = c.execute("""SELECT id,chat_id AS chat,user_id AS user,reply_id AS reply,error
        FROM local_tasks WHERE id=? AND state IN ('complete','interrupted','failed','cancelled')""", (key,)).fetchone()
    if not row:
        raise ValueError('This request has ended. Reopen the chat to see saved messages.')
    return dict(row, done=True)


def listing(c, desktop):
    rows = c.execute("""SELECT t.*,m.content FROM local_tasks t LEFT JOIN messages m ON m.id=t.user_id
        WHERE desktop=? ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'queued' THEN 1 WHEN 'paused' THEN 2
        WHEN 'interrupted' THEN 3 ELSE 4 END, CASE WHEN state='queued' THEN t.rowid ELSE -t.rowid END LIMIT 64""",
        (desktop,)).fetchall()
    result = []
    for row in rows:
        payload = json.loads(row['request']) if row['request'] else {}
        result.append(dict(id=row['id'], state=row['state'], chat=row['chat_id'], user=row['user_id'],
                           reply=row['reply_id'], created=row['created'], error=row['error'],
                           text=payload.get('text') or row['content'] or '', files=len(payload.get('files', [])),
                           directions=json.loads(row['directions'] or '[]'), access=row['access']))
    return result


def manage(c, d):
    import chat
    desktop = d.get('_desktop') is True
    action, key = d.get('action'), d.get('id')
    if not action:
        return listing(c, desktop)
    if action == 'steer':
        return steer(c, chat.jobs.get(key), d)
    with chat.chat_change(), c:
        row = c.execute("SELECT * FROM local_tasks WHERE id=? AND desktop=?", (key, desktop)).fetchone()
        if not row:
            raise ValueError('Task unavailable on this device.')
        if action == 'discard' and row['state'] != 'running':
            if row['state'] == 'complete':
                c.execute("UPDATE local_tasks SET predecessor=NULL,leaf=? WHERE predecessor=? AND request IS NOT NULL",
                          (row['reply_id'], key))
            c.execute("DELETE FROM local_tasks WHERE id=?", (key,))
        elif action == 'resume' and row['state'] == 'paused':
            _parent(c, row)
            if desktop and row['access'] != control.state(c, row['chat_id'])['mode']:
                raise ValueError('The access level changed. Open the chat and resend the draft with the desired access.')
            c.execute("""UPDATE local_tasks SET state='queued',revision=?,error=NULL WHERE id=?""",
                      (control.revision(), key))
        else:
            raise ValueError('This task changed. Refresh the queue before continuing.')
    _wake.set()
    return listing(c, desktop)


def allow_steering(job):
    if job.get('_tracked'):
        with _steering:
            job['canSteer'] = not job.get('cancel') and len(job.get('_applied', ())) < 4


def steer(c, job, d):
    text = d.get('text')
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
        raise ValueError('Enter up to 2,000 characters to adjust the answer.')
    with _steering:
        if (not job or not job.get('canSteer') or job.get('cancel') or job.get('done')
                or job.get('_taskDesktop') != (d.get('_desktop') is True)):
            raise ValueError('This answer cannot take more changes. Send a follow-up instead.')
        pending = [*job.get('_directions', ()), text.strip()]
        directions = [*job.get('_applied', ()), *pending]
        if len(directions) > 4:
            raise ValueError('Send any further changes as a follow-up.')
        with c:
            changed = c.execute("UPDATE local_tasks SET directions=? WHERE id=? AND state='running'",
                                (json.dumps(directions), job['id']))
            if not changed.rowcount:
                raise ValueError('This answer has already finished.')
        job['_directions'] = pending
        return {'ok': True}


def apply_steering(job, body, d):
    """Close the draft checkpoint before a command or final answer can start."""
    if not job.get('_tracked'):
        return False
    with _steering:
        pending = job.pop('_directions', [])
        job['canSteer'] = False
        if not pending:
            return False
        job.setdefault('_applied', []).extend(pending)
        job['text'] = ''
        job.pop('truncated', None)
        for text in pending:
            body['messages'].append({'role': 'user', 'content': text})
            d['text'] = d.get('text', '') + '\n\n' + text
        return True


def summary(c, desktop, watched):
    """Only lightweight counters and branch IDs go in the sidebar heartbeat."""
    counts = dict(c.execute("""SELECT state,count(*) FROM local_tasks
        WHERE desktop=? AND state IN ('queued','paused','interrupted') GROUP BY state""", (desktop,)))
    result = {'queued': counts.get('queued', 0),
              'attention': counts.get('paused', 0) + counts.get('interrupted', 0)}
    if watched:
        last = c.execute("""SELECT id,leaf,user_id AS user,reply_id AS reply FROM local_tasks
            WHERE chat_id=? AND desktop=? AND state IN ('running','complete')
            ORDER BY rowid DESC LIMIT 1""", (watched, desktop)).fetchone()
        if last:
            result['last'] = dict(last)
    return result
