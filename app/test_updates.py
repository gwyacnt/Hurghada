"""Public release checks against synthetic endpoints and private scratch files."""
from contextlib import closing
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import importer
import updates as u


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        import signed_updates
        self.enterContext(patch.object(signed_updates, '_ROOT', self.home/'runtime'))
        self.enterContext(patch.object(u.f, 'DATA', self.home))
        self.db = self.enterContext(closing(importer.connect(self.home/'local.sqlite')))
        self.revision = 'a' * 40
        self.tag = 'v9.0.0'
        self.archive = self.bundle()
        self.requests = []
        self.network = self.enterContext(patch.object(u.requests, 'Session'))
        self.session = self.network.return_value.__enter__.return_value
        self.session.get.side_effect = self.get

    def bundle(self, extra=None, tag=None):
        data = io.BytesIO()
        prefix = 'Hurghada-' + self.revision + '/'
        with zipfile.ZipFile(data, 'w') as archive:
            archive.comment = self.revision.encode()
            archive.writestr(prefix+'setup', 'no code is executed')
            archive.writestr(prefix+'packaging/install.py', '')
            archive.writestr(prefix+'packaging/manifest.txt', 'updates.py')
            archive.writestr(prefix+'app/updates.py', 'VERSION = "' + (tag or self.tag) + '"\n')
            if extra:
                archive.writestr(prefix+extra, 'fixture')
        return data.getvalue()

    def get(self, url, *, headers, allow_redirects, stream, timeout):
        self.assertIs(self.session.trust_env, False)
        self.assertFalse(allow_redirects)
        self.assertNotIn('Authorization', headers)
        self.assertNotIn('Cookie', headers)
        self.assertTrue(stream)
        self.requests.append(url)
        if url == u._API+'/releases/latest':
            body = json.dumps({'tag_name':self.tag, 'draft':False, 'prerelease':False,
                               'zipball_url':'https://example.invalid/untrusted'}).encode()
        elif url == u._API+'/commits/'+self.tag:
            body = self.revision.encode()
        elif url == u._ARCHIVE+self.revision:
            body = self.archive
        else:
            self.fail('unexpected request')
        from unittest.mock import MagicMock
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {}
        response.status_code = 200
        response.iter_content.return_value = [body]
        return response

    def api(self, action, **data):
        return u.api(self.db, dict(action=action, _desktop=True, **data))

    def test_inert_by_default_and_desktop_only(self):
        self.assertFalse(self.api('status')['enabled'])
        self.assertFalse(self.api('auto')['checkedNow'])
        self.assertFalse(u._path().exists())
        for action in ('status','check','stage','remove','configure'):
            with self.assertRaises(ValueError):
                u.api(None, dict(action=action, _desktop=False))
        with self.assertRaises(ValueError):
            self.api('configure', enabled=False, downloads=True)
        self.network.assert_not_called()

    def test_opt_in_and_daily_throttle(self):
        self.api('configure', enabled=True, downloads=True)
        result = self.api('auto')
        self.assertEqual(len(self.requests), 3)
        self.assertFalse(result['error'])
        self.assertEqual(result['staged'], self.tag)
        self.assertEqual(result['digest'], hashlib.sha256(self.archive).hexdigest())
        self.assertEqual(u._path().stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(u._path().parent.iterdir()), [u._path()])
        self.assertFalse(self.api('auto')['checkedNow'])
        self.assertEqual(len(self.requests), 3)
        self.api('configure', enabled=False, downloads=False)
        self.api('remove')
        self.assertFalse(u._path().exists())

    def test_no_downgrades_or_retagging(self):
        original = self.tag
        self.tag = 'v0.0.1'
        self.assertFalse(self.api('check')['available'])
        self.assertTrue(self.api('stage', tag=self.tag)['error'])
        self.assertEqual(len(self.requests), 1)
        self.tag = original
        self.assertTrue(self.api('check')['available'])
        self.tag = 'v8.0.0'
        self.assertTrue(self.api('check')['error'])
        self.tag = original
        self.revision = 'b' * 40
        self.assertTrue(self.api('check')['error'])
        self.assertFalse(u._path().exists())

    def test_malformed_tags_archives_and_unrelated_files(self):
        tag = self.tag
        self.tag = 'v0.0.9/../../example'
        self.assertTrue(self.api('check')['error'])
        self.assertEqual(len(self.requests), 1)
        self.tag = tag
        self.api('check')
        for archive in (b'damaged', self.bundle('../outside'), self.bundle(tag='v0.0.1')):
            self.archive = archive
            self.assertTrue(self.api('stage', tag=tag)['error'])
            self.assertFalse(u._path().exists())
            self.assertEqual(list(u._path().parent.iterdir()), [])
        self.archive = self.bundle()
        self.api('stage', tag=tag)
        self.assertEqual(u._path().read_bytes(), self.archive)
        u._path().write_bytes(b'changed')
        self.assertNotIn('path', self.api('status'))
        with self.assertRaises(ValueError):
            self.api('remove')
        self.assertEqual(u._path().read_bytes(), b'changed')
