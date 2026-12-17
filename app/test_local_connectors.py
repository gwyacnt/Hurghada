"""Fake services, isolated profiles, synthetic mail/calendar/SQLite, no public sites."""
from contextlib import closing
import os
import sqlite3
import unittest
from unittest.mock import patch

import approvals
import control
import extensions
import interactive_browser
import local_connectors
import test_extensions


class Providers(unittest.TestCase):
    setUp = test_extensions.Extensions.setUp
    api = test_extensions.Extensions.api
    bind = test_extensions.Extensions.bind
    invoke = test_extensions.Extensions.invoke

    def connect(self, kind, folder=None, **kw):
        data = dict(action='register', inlineReview=True, name='Demo', kind=kind,
                    folder=str(folder or self.folder), **kw)
        card = self.api(**data)['permission']
        self.assertIn(kind, card['command'])
        result = self.api(**data, permissionToken=card['token'], allow=True)
        key, profile = next(iter(result['connectors'].items()))
        self.assertEqual(profile['enabled'], [])
        self.api(action='enable', id=key, enabled=list(profile['tools']))
        self.bind()
        return 'mcp_' + key + '_'

    def test_mail_drafts_require_explicit_review_and_never_send(self):
        prefix = self.connect('mail')
        draft = dict(recipient='user@example.org', subject='About a tree', body='Sycamore')
        with patch.object(approvals, 'ask', return_value=False) as ask:
            reply = self.invoke(prefix + 'save_draft', **draft)
            self.assertIn('declined', reply)
            self.assertIn('Sycamore', ask.call_args.kwargs['command'])
            self.assertFalse(list(self.folder.glob('*.eml')))
        with patch.object(approvals, 'ask', return_value=True):
            self.assertIn('"sent": false', self.invoke(prefix + 'save_draft', **draft))
            self.assertIn('Sycamore', self.invoke(prefix + 'search_mail', query='tree'))
            mail = next(self.folder.glob('*.eml'))
            self.assertEqual(mail.stat().st_mode & 0o777, 0o600)
            mail.rename(self.home / 'outside.eml')
            mail.symlink_to(self.home / 'outside.eml')
            self.assertNotIn('Sycamore', self.invoke(prefix + 'search_mail', query='tree'))

    def test_calendar_writes_once_and_validates_fields(self):
        prefix = self.connect('calendar')
        event = dict(title='Review', start='2026-12-18T10:00Z', end='2026-12-18T11:00Z')
        with patch.object(approvals, 'ask', return_value=True):
            self.invoke(prefix + 'add_event', **event)
            self.assertIn('20261218T100000Z', self.invoke(prefix + 'search_events', query='review'))
            with self.assertRaises(ValueError):
                self.invoke(prefix + 'add_event', **dict(event, title='x\r\nORGANIZER:fake'))
            with self.assertRaises(ValueError):
                self.invoke(prefix + 'add_event', **dict(event, path='../example.ics'))
            self.assertEqual(len(list(self.folder.glob('*.ics'))), 1)

    def test_sqlite_read_only_regular_tables_no_free_form_sql(self):
        path = self.folder / 'example.db'
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("CREATE TABLE notes(v); INSERT INTO notes VALUES('Research'); "
                             "CREATE VIEW alias AS SELECT * FROM notes;")
        before = path.read_bytes()
        prefix = self.connect('sqlite', path)
        with patch.object(approvals, 'ask', return_value=True):
            self.assertIn('notes', self.invoke(prefix + 'tables'))
            self.assertIn('Research', self.invoke(prefix + 'read_rows', table='notes'))
            for name in ('alias', 'sqlite_schema', 'notes; DELETE FROM notes'):
                with self.assertRaises(ValueError):
                    self.invoke(prefix + 'read_rows', table=name)
        self.assertEqual(before, path.read_bytes())

    def test_home_light_checked_and_token_never_returned(self):
        for endpoint in ['http://192.168.10.2', 'https://8.8.8.8', 'https://example.org',
                         'http://user@127.0.0.1', 'https://10.0.0.1/path', 'http://[::1]:0']:
            with self.assertRaises(ValueError):
                local_connectors._endpoint(endpoint)
        token = self.home/'token'
        value = 'fixture.' + 'x'*36
        token.write_text(value)
        token.chmod(0o600)
        prefix = self.connect('home', 'http://127.0.0.1:8123', tokenPath=str(token))
        self.assertNotIn(value, str(self.api(action='list')))
        with patch.object(approvals, 'ask', return_value=True) as ask, \
                patch.object(local_connectors.http.client, 'HTTPConnection') as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.side_effect = [b'[]', b'{"entity_id":"light.hall","state":"on"}']
            self.assertIn('verified', self.invoke(prefix + 'set_light', entity='light.hall', state='on'))
            self.assertNotIn(value, ask.call_args.kwargs['command'])
            self.assertEqual(http.return_value.request.call_count, 2)
            with self.assertRaises(ValueError):
                self.invoke(prefix + 'set_light', entity='lock.entry', state='on')
            response.status = 302
            with self.assertRaisesRegex(ValueError, 'Redirects'):
                self.invoke(prefix + 'get_state', entity='light.hall')
            self.assertEqual(http.return_value.request.call_count, 3)

    def test_interactive_requires_review_and_one_time_local_read_only_transfer(self):
        self.enterContext(patch.object(extensions, '_pages', {}))
        self.assertTrue(interactive_browser.allowed('https://example.org/path?token=redacted'))
        for uri in ('file:///tmp/fixture', 'javascript:print()', 'http://localhost', 'https://127.0.0.1/'):
            self.assertFalse(interactive_browser.allowed(uri))
        with patch.object(extensions, '_interactive_window', return_value='Reviewed text') as worker:
            data = dict(action='interactive', url=test_extensions.URL, inlineReview=True, chat='chat')
            with self.assertRaises(ValueError):
                self.api(**dict(data, _desktop=False))
            card = self.api(**data)['permission']
            worker.assert_not_called()
            result = self.api(**data, allow=True, permissionToken=card['token'])
            command = '/page ' + result['page'] + ' Explain'
            body = self.bind(command, id='chat')
            self.assertNotIn('tools', body)
            self.assertIn('Reviewed text', str(body))
            with self.assertRaises(ValueError):
                self.bind(command, id='chat')
            worker.assert_called_once()

    @unittest.skipUnless(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'), 'requires graphical session')
    def test_private_browser_review_offscreen_webkit_no_network(self):
        import gi
        gi.require_version('Gtk', '3.0')
        gi.require_version('WebKit2', '4.1')
        from gi.repository import Gtk, WebKit2, GLib

        document = ('<body><p>Visible</p><form>Form label<input type="password" value="Secret"></form>'
                    '<script>document.body.append("After JS")</script></body>')
        windows = []

        def load(view, url):
            windows.append(view.get_toplevel())
            view.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
            view.load_html(document, url)

        def collect():
            share = windows[0].get_child().get_children()[0].get_children()[-1]
            if share.get_sensitive():
                share.clicked()
                return False
            return True

        with patch.object(Gtk, 'Window', Gtk.OffscreenWindow), \
                patch.object(Gtk.Dialog, 'show_all', lambda *_: None), \
                patch.object(Gtk.Dialog, 'run', return_value=Gtk.ResponseType.OK), \
                patch.object(WebKit2.WebView, 'load_uri', load):
            GLib.timeout_add(100, collect)
            timeout = GLib.timeout_add_seconds(8, lambda: (windows[0].destroy(), False)[1])
            try:
                self.assertEqual(interactive_browser.main(test_extensions.URL), {'text':'Visible\nAfter JS'})
            finally:
                GLib.source_remove(timeout)

    def test_permission_revoked_during_review_prevents_write(self):
        prefix = self.connect('mail')
        with patch.object(approvals, 'ask', side_effect=lambda *a, **k: control.invalidate() or True):
            with self.assertRaises(ValueError):
                self.invoke(prefix + 'save_draft', recipient='user@example.org', subject='Test', body='Body')
            self.assertFalse(list(self.folder.glob('*.eml')))


if __name__ == '__main__':
    unittest.main()
