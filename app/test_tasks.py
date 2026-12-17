"""Isolated task dispatch, restart, and editor checks. No systemd or model calls."""
import contextlib
import datetime as dt
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import chat
import control
import features as f
import importer
import tasks
import workflows
from test_video_api import server


class Tasks(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(f, DATA=self.home, ROOT=self.home, GENERATED=self.home/'generated'))
        self.enterContext(patch.multiple(chat, DB=self.home/'test.sqlite', jobs={}, lock=threading.Lock(),
                                         _chat_change=threading.Lock()))
        self.enterContext(patch.multiple(tasks, _notifications=False, _wake=threading.Event()))
        self.enterContext(patch.multiple(control, REVISION=7))
        self.enterContext(patch.object(f, 'online', return_value=True))
        self.enterContext(patch.object(f, 'config', return_value={'name':'Fake', 'model':'fake'}))
        # Capture jobs; drive their transitions deterministically in the test thread.
        self.work = {}
        def launch(*, target, args, daemon):
            job, data = args
            self.work[job['id']] = (job, data)
            return type('Deferred', (), {'start': lambda self: None})()
        self.enterContext(patch.object(threading, 'Thread', side_effect=launch))
        chat.init()
        self.db = self.enterContext(contextlib.closing(chat.connect()))

    def api(self, key='tasks', desktop=True, **data):
        return server.api(self.db, key, dict(_desktop=desktop, **data))

    def submit(self, text='Start', *, parent=None, desktop=True, **data):
        if parent:
            data.update(id=parent['chat'], leaf=parent['user'])
        return self.api('send', desktop=desktop, text=text, _orchestrate=True,
                        textOnly=True, tools=False, web='off', **data)

    def complete(self, key):
        job, data = self.work[key]
        with self.db:
            reply = importer.append(self.db, job['chat'], 'assistant', 'A reply', job['user'])
            tasks.saved(self.db, job, reply)
        job.update(done=True, reply=reply)
        chat.lock.release()
        tasks.finished(job, True)
        return reply

    def test_fifo_branch_binding_and_no_duplicate_dispatch(self):
        first = self.submit()
        second = self.submit('Two', parent=first)
        third = self.submit('Three', parent=first)
        self.assertTrue(second['queued'] and third['queued'])
        self.assertEqual(self.api('sidebar')['tasks']['queued'], 2)
        self.assertFalse(tasks.dispatch(self.db))
        for before, item in ((first, second), (second, third)):
            reply = self.complete(before['job'])
            self.assertTrue(tasks.dispatch(self.db))
            job, data = self.work[item['job']]
            self.assertEqual(data['leaf'], reply)
            row = self.db.execute("SELECT parent_id FROM messages WHERE id=?", (job['user'],)).fetchone()
            self.assertEqual(row[0], reply)
            self.assertFalse(tasks.dispatch(self.db))
        self.complete(third['job'])
        self.assertFalse(tasks.dispatch(self.db))
        self.assertEqual([r['state'] for r in self.api()], ['complete']*3)
        chat.jobs.clear()
        record = self.api('job', id=third['job'])
        self.assertTrue(record['done'] and record['reply'])
        self.assertEqual(self.api('sidebar', watch=first['chat'])['tasks']['last']['reply'], record['reply'])

    def test_queue_and_paused_upload_survive_age_cleanup(self):
        folder = self.home/'uploads'
        folder.mkdir()
        upload = folder/'staged'
        other = folder/'abandoned'
        with self.db:
            for path in (upload, other):
                path.write_bytes(b'notes')
                self.db.execute("INSERT INTO pending VALUES(?,?,?,?,?,0)",
                                (path.name, 'note.txt', str(path), 'text/plain', 5))
        self.submit()
        item = self.submit(files=[{'kind':'upload','id':'staged'}])
        chat.init()
        self.assertTrue(upload.exists())
        self.assertFalse(other.exists())
        tasks.recover(self.db)
        chat.init()
        self.assertTrue(upload.exists())
        self.api(action='discard', id=item['job'])
        chat.init()
        self.assertFalse(upload.exists())

    def test_stop_with_pending_steering_halts_dependents(self):
        first = self.submit()
        job, data = self.work[first['job']]
        tasks.allow_steering(job)
        self.api(action='steer', id=first['job'], text='One more edit')
        queued = self.submit('Follow-up', parent=first)
        self.api('stop', id=first['job'])
        with self.assertRaises(ValueError):
            self.api(action='steer', id=first['job'], text='After stop')
        job.update(done=True, error='Stopped by user')
        chat.lock.release()
        tasks.finished(job, False)
        self.assertFalse(tasks.dispatch(self.db))
        rows = {r['id']:r for r in self.api()}
        self.assertEqual(rows[queued['job']]['state'], 'paused')
        self.assertEqual(rows[first['job']]['state'], 'cancelled')
        self.assertEqual(rows[first['job']]['directions'], ['One more edit'])
        self.assertNotIn(queued['job'], self.work)

    def test_late_follow_up_uses_saved_reply(self):
        first = self.submit()
        reply = self.complete(first['job'])
        second = self.submit('Follow-up', parent=first, afterJob=first['job'])
        job, data = self.work[second['job']]
        self.assertEqual(data['leaf'], reply)
        self.assertNotIn('afterJob', data)

    def test_thread_start_failure_leaves_recoverable_saved_message(self):
        with patch.object(threading, 'Thread', side_effect=RuntimeError('no slots')):
            ticket = self.submit()
        self.assertFalse(chat.lock.locked())
        self.assertTrue(self.api('job', id=ticket['job'])['done'])
        self.assertEqual(self.api()[0]['state'], 'failed')
        self.assertEqual(self.api()[0]['text'], 'Start')

    def test_native_notification_uses_only_generic_text(self):
        try:
            from gi.repository import Gio
        except ImportError:
            self.skipTest('GLib required')
        with patch.object(tasks, '_notifications', True), patch.object(Gio, 'bus_get_sync') as bus:
            tasks._notify('Reply ready.')
            bus.assert_called_once_with(Gio.BusType.SESSION, None)
            args = bus.return_value.call_sync.call_args.args
            self.assertEqual(args[3], 'Notify')
            payload = args[4].unpack()
            self.assertEqual(payload[3:5], ('Hurghada', 'Reply ready.'))
            self.assertEqual(payload[-2], {'transient':True})

    def test_scheduled_work_occupies_same_inference_slot(self):
        with self.db:
            self.db.execute("INSERT INTO chats VALUES('schedule','Schedule',NULL,1,1,'local',NULL)")
            self.db.execute("INSERT INTO workflow_active VALUES('schedule',?)", (os.getpid(),))
        item = self.submit()
        self.assertTrue(item['queued'])
        self.assertFalse(tasks.dispatch(self.db))
        with self.db:
            self.db.execute("DELETE FROM workflow_active")
        self.assertTrue(tasks.dispatch(self.db))
        self.assertIn(item['job'], self.work)

    def test_interruption_never_replays_current_or_waiting_work(self):
        first = self.submit()
        child = self.submit('Follow-up', parent=first)
        queued = self.submit('Independent')
        chat.lock.release()
        chat.jobs.clear()
        tasks.recover(self.db)
        self.assertFalse(tasks.dispatch(self.db))
        self.assertIn('Interrupted', self.api('job', id=first['job'])['error'])
        self.assertEqual(self.api('sidebar')['tasks']['attention'], 3)
        for key in (first['job'], child['job']):
            with self.assertRaises(ValueError):
                self.api(action='resume', id=key)
        self.api(action='resume', id=queued['job'])
        self.assertTrue(tasks.dispatch(self.db))
        self.assertEqual(self.work[queued['job']][1]['text'], 'Independent')
        self.complete(queued['job'])
        with self.db:
            self.db.execute("DELETE FROM chats WHERE id=?", (first['chat'],))
        self.assertEqual([r['id'] for r in self.api()], [queued['job']])

    def test_window_close_only_revokes_host_capability(self):
        for mode, tools in (('off', False), ('off', True), ('full', False)):
            with self.subTest(mode=mode, tools=tools), self.db:
                self.db.execute("INSERT OR REPLACE INTO desktop_default VALUES(1,?)", (mode,))
                first = self.submit()
                queued = self.api('send', _orchestrate=True, text='Safe', tools=tools, textOnly=True, web='off')
                control.invalidate()
                self.complete(first['job'])
                self.assertTrue(tasks.dispatch(self.db))
                _, data = self.work[queued['job']]
                self.assertFalse(data['_desktop'])
                self.complete(queued['job'])

    def test_no_remote_steering_for_tool_calls(self):
        first = self.submit()
        job, data = self.work[first['job']]
        for body in ({'tools': ['python']}, {'messages': ['draft']}):
            if 'tools' not in body:
                job['_access'] = ('full', 7)
            tasks.allow_steering(job, body)
            self.assertFalse(self.api('job', id=job['id'], desktop=False)['canSteer'])
            with self.assertRaises(ValueError):
                self.api(action='steer', id=job['id'], desktop=False, text='From phone')

    def test_recover_after_tool_never_reissues_a_command_or_duplicates_input(self):
        first = self.submit()
        job, data = self.work[first['job']]
        tasks.allow_steering(job)
        self.api(action='steer', id=job['id'], text='Use metric units')
        job.update(objectives=['Read volume'], assessments=['observed'])
        chat.orchestrator.record(job, 'desktop_command', 'Exit 0\nVolume is 3 l')
        tasks.checkpoint(self.db, job, data, [])
        tasks.checkpoint(self.db, job, data, [], pending=True)
        chat.lock.release()
        chat.jobs.clear()
        tasks.recover(self.db)
        self.assertIn('unknown', self.api()[0]['checkpoint'])
        with self.assertRaises(ValueError):
            self.api(action='resume', id=job['id'], desktop=False)
        self.api(action='resume', id=job['id'])
        self.assertTrue(tasks.dispatch(self.db))
        recovered, data = self.work[first['job']]
        self.assertFalse(data['_desktop'] or data['tools'] or data['_dispatch'])
        self.assertEqual(data['web'], 'off')
        self.assertEqual(job['user'], recovered['user'])
        body = {'messages':[], 'tools':['desktop_command']}
        tasks.restore(recovered, data, body)
        self.assertNotIn('tools', body)
        self.assertIn('Volume is 3 l', body['messages'][-1]['content'])
        self.assertEqual(recovered['objectives'], job['objectives'])
        self.assertEqual(recovered['assessments'], job['assessments'])
        self.assertEqual(recovered['_applied'], ['Use metric units'])
        self.complete(first['job'])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM task_checkpoints").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM messages WHERE role='user'").fetchone()[0], 1)
        self.assertFalse(tasks.dispatch(self.db))

    def test_recovered_reply_is_saved_once_without_running_saved_action(self):
        first = self.submit()
        job, data = self.work[first['job']]
        chat.orchestrator.record(job, 'desktop_command', 'Exit 0\nA recorded result')
        tasks.checkpoint(self.db, job, data, [])
        chat.lock.release()
        chat.jobs.clear()
        tasks.recover(self.db)
        self.api(action='resume', id=job['id'])
        self.assertTrue(tasks.dispatch(self.db))
        recovered, data = self.work[first['job']]
        with self.db:
            self.db.execute("INSERT INTO preferences VALUES('predictions','false')")
        self.enterContext(patch.object(chat, 'build_context', return_value=(
            {'messages':[{'role':'user','content':'Start'}], 'tools':['desktop_command']}, [], None)))
        self.enterContext(patch.object(chat.context_fit, 'fit'))
        self.enterContext(patch.object(chat.number_review, 'review', side_effect=lambda d,answer,j:answer))
        self.enterContext(patch.object(chat, 'reference_checks', return_value=[]))
        execute = self.enterContext(patch.object(chat, 'native_tool'))
        draft = self.enterContext(patch.object(chat, '_draft', return_value=('A recorded result', [])))
        chat.run(recovered, data)
        self.assertFalse(recovered.get('error'), recovered.get('error'))
        execute.assert_not_called()
        self.assertNotIn('tools', draft.call_args.args[0])
        self.assertIn('A recorded result', draft.call_args.args[0]['messages'][-1]['content'])
        self.assertEqual([r[0] for r in self.db.execute('SELECT content FROM messages ORDER BY rowid')],
                         ['Start', 'A recorded result'])
        self.assertTrue(recovered['trace']['recovered'])
        self.assertFalse(tasks.dispatch(self.db))

    def test_voice_review_only_enables_isolated_tools(self):
        for allowed in (False, True):
            first = self.api('send', _orchestrate=True, text='Compute this', voiceTurn=True, voiceTools=allowed, tools=True, web='on')
            job, data = self.work[first['job']]
            self.assertFalse(data['_desktop'] or data['_dispatch'])
            self.assertEqual(data['tools'], allowed)
            self.assertEqual(data['web'], 'off')
            self.complete(first['job'])

    def test_changed_access_and_device_boundaries(self):
        first = self.submit()
        with self.assertRaises(ValueError):
            self.submit('Invalid', retry=first['user'])
        with self.db:
            self.db.execute("INSERT INTO desktop_default VALUES(1,'ask')")
        second = self.api('send', _orchestrate=True, text='Desktop draft', tools=True, web='off')
        mobile = self.submit('Mobile draft', desktop=False, _accessRevision=999, _approvedDraft='forged')
        rows = {r['id']:r for r in self.api(desktop=False)}
        self.assertEqual(list(rows), [first['job'], second['job'], mobile['job']])
        self.assertEqual(rows[second['job']]['text'], '')
        self.assertFalse(rows[second['job']]['owner'])
        self.assertTrue(rows[mobile['job']]['owner'])
        self.assertEqual(self.api('sidebar', desktop=False)['tasks']['queued'], 2)
        with self.assertRaises(ValueError):
            self.api(desktop=False, action='discard', id=second['job'])
        control.invalidate()
        self.complete(first['job'])
        self.assertFalse(tasks.dispatch(self.db))
        self.assertEqual(next(r['state'] for r in self.api() if r['id']==second['job']), 'paused')
        self.assertTrue(tasks.dispatch(self.db))
        _, data = self.work[mobile['job']]
        self.assertFalse(data['_desktop'])
        self.assertNotIn('_approvedDraft', data)
        self.assertNotIn('_accessRevision', data)
        self.complete(mobile['job'])
        with self.db:
            self.db.execute("UPDATE desktop_default SET mode='full'")
        with self.assertRaisesRegex(ValueError, 'access level'):
            self.api(action='resume', id=second['job'])
        self.api(action='discard', id=second['job'])
        self.assertFalse(tasks.dispatch(self.db))

    def test_steering_advances_actual_text_loop_before_stale_tool_call(self):
        ticket = self.submit('Write some notes')
        job, data = self.work[ticket['job']]
        key = job['id']
        with self.db:
            self.db.execute("INSERT INTO preferences VALUES('predictions','false')")
        self.enterContext(patch.object(chat.chat_titles, 'suggest', return_value='Example'))
        self.enterContext(patch.object(chat, 'desktop_access'))
        self.enterContext(patch.object(chat, 'prepare_web', return_value=None))
        self.enterContext(patch.object(chat, 'build_context', return_value=(
            {'messages':[{'role':'user','content':'Write some notes'}]}, [], None)))
        self.enterContext(patch.object(chat.agent_team, 'prepare', return_value=None))
        self.enterContext(patch.object(chat.context_fit, 'fit'))
        self.enterContext(patch.object(chat.number_review, 'review', side_effect=lambda d,answer,j:answer))
        self.enterContext(patch.object(chat, 'reference_checks', return_value=[]))
        seen = []
        def draft(body, stream, current):
            seen.append(body['messages'][-1]['content'])
            if len(seen) == 1:
                self.assertTrue(self.api('job', id=key)['canSteer'])
                self.assertTrue(self.api('job', id=key, desktop=False)['canSteer'])
                self.api(action='steer', id=key, desktop=False, text='Make them short')
                return '', [{'function':{'name':'should_never_run'}}]
            return 'Short reply', []
        self.enterContext(patch.object(chat, '_draft', side_effect=draft))
        chat.run(job, data)
        self.assertFalse(job.get('error'), job.get('error'))
        self.assertEqual(seen, ['Write some notes','Make them short'])
        self.assertEqual(job['tools'], [])
        self.assertEqual([r[0] for r in self.db.execute("SELECT content FROM messages ORDER BY rowid")],
                         [*seen, 'Short reply'])
        with self.assertRaises(ValueError):
            self.api(action='steer', id=key, text='Too late')


class Editor(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(workflows, _STATE=root/'local', _SOURCE=root/'absent.json', _UNITS=root/'units'))
        self.control = self.enterContext(patch.object(workflows, '_control', side_effect=self.fake_control))
        self.enabled = False
        self.sample = {'title':'My schedule', 'prompt':'A local prompt', 'days':[0,2,4], 'time':'12:00'}

    def fake_control(self, command, *args, **kwargs):
        if command in ('is-active','is-enabled'):
            return self.enabled
        if command in ('enable','disable'):
            self.enabled = command == 'enable'
        return True

    def test_local_schedule_requires_consent_for_exact_revision(self):
        first = workflows.edit(self.sample)
        self.assertFalse(first['active'])
        self.assertTrue(first['editable'])
        self.assertEqual(workflows.list_workflows(), [first])
        self.assertIn('Mon,Wed,Fri', first['schedule'])
        revised = workflows.edit(dict(first, time='14:00', days=list(range(7))))
        self.assertIn('Daily', revised['schedule'])
        self.assertEqual(revised['id'], first['id'])
        self.assertNotEqual(first['digest'], revised['digest'])
        with self.assertRaises(ValueError):
            workflows.enable(first['id'], first['digest'])
        with self.assertRaises(ValueError):
            workflows.edit(dict(first, delete=True))
        self.control.assert_not_called()
        self.assertTrue(workflows.enable(revised['id'], revised['digest'])['active'])
        with self.assertRaisesRegex(ValueError, 'Disable'):
            workflows.edit(dict(revised, title='Another title'))
        workflows.disable(revised['id'])
        workflows.edit(dict(revised, delete=True))
        self.assertEqual(workflows.list_workflows(), [])

    def test_zone_and_permissions_authorized_together(self):
        now = dt.datetime(2026, 12, 14, 11, 0, 3, tzinfo=dt.timezone.utc)
        self.enterContext(patch.object(workflows, '_now', return_value=now))
        callback = self.enterContext(patch.object(workflows, '_callback'))
        first = workflows.edit(self.sample)
        revised = workflows.edit(dict(first, zone='Europe/Amsterdam', tools=True, web=True))
        self.assertIn('Europe/Amsterdam', revised['schedule'])
        self.assertNotEqual(first['digest'], revised['digest'])
        key = revised['id']
        with self.assertRaises(ValueError):
            workflows.enable(key, first['digest'])
        workflows.enable(key, revised['digest'])
        self.assertTrue(workflows._run(key))
        self.assertFalse(workflows._run(key))
        callback.assert_called_once_with(first['title'], first['prompt'], web=True, tools=True)

    def test_nonexistent_wall_time_skipped_and_repeated_hour_runs_once(self):
        current = self.enterContext(patch.object(workflows, '_now'))
        self.enterContext(patch.object(workflows, '_callback'))
        current.return_value = dt.datetime(2026, 3, 29, 1, 30, tzinfo=dt.timezone.utc)
        row = workflows.edit(dict(self.sample, time='02:30', zone='Europe/Amsterdam', days=[6]))
        key = row['id']
        workflows.enable(key, row['digest'])
        self.assertFalse(workflows._run(key))
        current.return_value = dt.datetime(2026, 10, 25, 0, 30, tzinfo=dt.timezone.utc)
        self.assertTrue(workflows._run(key))
        current.return_value += dt.timedelta(hours=1)
        self.assertFalse(workflows._run(key))

    def test_bad_schedule_values_and_phone_changes_blocked(self):
        for value in (dict(zone='UTC\nExecStart=foo'), dict(zone='No/Such'), dict(tools='true'),
                      dict(web=1), dict(days=[False]), dict(days=[]), dict(days=[8]),
                      dict(time='00:00\nExecStart=foo'), dict(time='24:00'),
                      dict(title=' '), dict(prompt=''), dict(id='../test')):
            with self.assertRaises(ValueError):
                workflows.edit(dict(self.sample, **value))
        with self.assertRaises(ValueError):
            server.api(None, 'schedule-edit', dict(self.sample, _desktop=False))
        self.control.assert_not_called()
        self.assertEqual(workflows.list_workflows(), [])
