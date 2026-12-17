"""Only synthetic releases, an isolated installation and deterministic test keys."""
from contextlib import closing
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import signed_updates as s
import updates


class PowerLoss(BaseException):
    pass


class SignedRelease(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.home/'runtime'
        self.root.mkdir(mode=0o700)
        self.enterContext(patch.object(s, '_ROOT', self.root))
        self.enterContext(patch.dict(os.environ, {}))
        self.enterContext(patch.object(s, '_trial', None))
        self.timer = self.enterContext(patch.object(s, '_deadline'))
        self.enterContext(patch.object(updates.f, 'DATA', self.root/'data'))
        self.enterContext(patch.object(updates, 'VERSION', 'v1.0.0'))
        self.enterContext(patch.object(updates, '_get', side_effect=AssertionError('unexpected network')))
        self.store = s._store()
        self.store.parent.mkdir(mode=0o700)
        self.store.mkdir(mode=0o700)
        (self.root/'.qwen-desk-kit').write_bytes(b'1\n')
        (self.root/'.qwen-desk-kit').chmod(0o600)
        self.db = self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.row_factory = sqlite3.Row
        updates.api(self.db, {'_desktop': True})
        self.key = Ed25519PrivateKey.from_private_bytes(b'\x01' * 32)
        self.write_public(self.key)
        self.tag = 'v1.0.1'
        self.sha = 'b' * 40
        self.old = {'server.py': b'# server\n', 'signed_updates.py': b'# policy\n',
                    'updates.py': b'VERSION = "v1.0.0"\n', 'ui.js': b'old\n',
                    'logic.py': b'# original\n'}
        for name, data in self.old.items():
            (self.root/name).write_bytes(data)
            (self.root/name).chmod(0o600)
        self.files = {'app/'+n: data for n, data in self.old.items()}
        self.files.update({'app/updates.py': b'VERSION = "v1.0.1"\n',
                           'app/ui.js': b'new\n', 'app/logic.py': b'raise Exception("never execute")\n',
                           'packaging/manifest.txt': '\n'.join(self.old).encode(),
                           'packaging/install.py': b'raise Exception("never run setup")\n', 'setup': b'exit 1\n'})
        self.stage()

    def write_public(self, key):
        data = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        (self.store/'publisher.pem').write_bytes(data)
        (self.store/'publisher.pem').chmod(0o600)

    def proof(self):
        payload = dict(format=s._FORMAT, base='v1.0.0', version=self.tag,
                       before={n: s.digest(data) for n, data in self.old.items()},
                       files={n: s.digest(data) for n, data in self.files.items()})
        return s.canonical(dict(payload=payload, signature=self.key.sign(s.canonical(payload)).hex()))

    def stage(self, proof=None, extra=None):
        data = io.BytesIO()
        prefix = 'Hurghada-' + self.sha + '/'
        with zipfile.ZipFile(data, 'w') as archive:
            archive.comment = self.sha.encode()
            for n, blob in self.files.items():
                archive.writestr(prefix+n, blob)
            if proof is not False:
                archive.writestr(prefix+s.SIGNATURE, self.proof() if proof is None else proof)
            if extra:
                archive.writestr(prefix+extra, 'fixture')
        (self.store/'source.zip').write_bytes(data.getvalue())
        (self.store/'source.zip').chmod(0o600)
        self.hash = s.digest(data.getvalue())
        with self.db:
            self.db.execute('UPDATE release_state SET latest=?,revision=?,staged=?,digest=? WHERE id=1',
                            (self.tag, self.sha, self.tag, self.hash))

    def api(self, action='status', **args):
        return s.api(self.db, {'action': action, '_desktop': True, 'tag': self.tag, 'digest': self.hash, **args})

    def assert_original(self):
        for name, data in self.old.items():
            self.assertEqual((self.root/name).read_bytes(), data)

    def test_explicit_one_time_desktop_authorization(self):
        self.assertTrue(self.api()['trusted'])
        self.assertFalse(s.startup())
        with self.assertRaises(ValueError):
            self.api('arm', _desktop=False)
        with self.assertRaises(ValueError):
            self.api('arm', digest='0'*64)
        self.assertTrue(self.api('arm')['armed'])
        self.assertFalse(self.api('cancel')['armed'])
        self.assertFalse(s.startup())
        self.assert_original()
        self.api('arm')
        self.assertTrue(s.startup())
        self.assertFalse(self.api()['armed'])
        self.assertFalse(s.startup())
        self.assertEqual((self.root/'ui.js').read_bytes(), b'new\n')
        self.assertTrue((self.store/'rollback.pending').is_dir())
        with (patch.object(s, '_probe', return_value=True) as probe, patch.object(s.time, 'sleep'),
              patch.object(s.threading, 'Thread', side_effect=lambda target, **kw: type('Sync', (), {'start': staticmethod(target)})()),
              patch.object(os, '_exit') as stop):
            s.ready(None)
            stop.assert_not_called()
            self.assertEqual(probe.call_count, 3)
            self.timer.return_value.cancel.assert_called_once()
        self.assertEqual((self.store/'backup-v1.0.0'/'ui.js').read_bytes(), b'old\n')
        self.assertFalse((self.root/'setup').exists())

    def test_reject_unsigned_tampered_extra_and_unsafe_files(self):
        proof = self.proof()
        for version in (False, b'{}'):
            self.stage(version)
            with self.assertRaises(ValueError):
                self.api('arm')
        for path in ('app/other.py', '../outside', 'extra.md'):
            self.stage(extra=path)
            with self.assertRaises(ValueError):
                self.api('arm')
        self.files['app/ui.js'] = b'different'
        self.stage(proof)
        with self.assertRaises(ValueError):
            self.api('arm')
        self.files['app/server.py'] = b'changed trusted bootstrap'
        self.stage()
        with self.assertRaises(ValueError):
            self.api('arm')
        self.assert_original()

    def test_reject_key_changes_after_authorization(self):
        self.api('arm')
        self.write_public(Ed25519PrivateKey.from_private_bytes(b'\x02' * 32))
        self.assertFalse(s.startup())
        self.assertTrue(self.api()['error'])
        self.assert_original()
        (self.store/'publisher.pem').unlink()
        self.assertFalse(self.api()['trusted'])
        with self.assertRaises(ValueError):
            self.api('arm')

    def test_recheck_bytes_at_boot(self):
        self.api('arm')
        (self.store/'source.zip').write_bytes(b'invalid')
        self.assertFalse(s.startup())
        self.assert_original()

    def test_preserve_local_changes_and_block_older_releases(self):
        with patch.object(updates, 'VERSION', self.tag):
            with self.assertRaises(ValueError):
                self.api('arm')
        (self.root/'ui.js').write_bytes(b'personal edits')
        with self.assertRaises(ValueError):
            self.api('arm')
        self.assertEqual((self.root/'ui.js').read_bytes(), b'personal edits')

    def test_reject_symlink_before_update(self):
        other = self.home/'outside'
        other.write_bytes(b'old\n')
        (self.root/'ui.js').unlink()
        (self.root/'ui.js').symlink_to(other)
        with self.assertRaises(ValueError):
            self.api('arm')
        self.assertEqual(other.read_bytes(), b'old\n')

    def test_interruption_restores_before_app_import(self):
        self.api('arm')
        write = s._put

        def interrupt(path, data, *args):
            write(path, data, *args)
            if path.parent == self.root:
                raise PowerLoss()

        with patch.object(s, '_put', side_effect=interrupt), self.assertRaises(PowerLoss):
            s.startup()
        self.assertTrue((self.store/'rollback.pending').is_dir())
        self.assertFalse(s.startup())
        self.assertFalse((self.store/'rollback.pending').exists())
        self.assertTrue(self.api()['error'])
        self.assert_original()

    def test_corrupted_journal_blocks_import_and_never_restores_untrusted_bytes(self):
        self.api('arm')
        self.assertTrue(s.startup())
        self.assertFalse(s.startup())
        pending = self.store/'rollback.pending'
        self.assertTrue(pending.is_dir())
        (pending/'logic.py').write_bytes(b'untrusted')
        with self.assertRaises(ValueError):
            s.startup()
        self.assertTrue(pending.is_dir())
        self.assertEqual((self.root/'logic.py').read_bytes(), self.files['app/logic.py'])
        (pending/'logic.py').write_bytes(self.old['logic.py'])
        self.assertFalse(s.startup())
        self.assert_original()

    def test_unstable_health_check_does_not_commit_new_release(self):
        self.api('arm')
        self.assertTrue(s.startup())
        self.assertFalse(s.startup())
        with (patch.object(s, '_probe', side_effect=(True, False)) as probe,
              patch.object(s.time, 'sleep'),
              patch.object(s.threading, 'Thread', side_effect=lambda target, **kw: type('Sync', (), {'start': staticmethod(target)})()),
              patch.object(os, '_exit') as stop):
            s.ready(None)
            stop.assert_called_once_with(1)
            self.assertEqual(probe.call_count, 2)
        self.assertFalse(s.startup())
        self.assert_original()
        self.assertTrue(self.api()['error'])

    def test_failed_runtime_trial_restores_on_restart(self):
        self.api('arm')
        self.assertTrue(s.startup())
        self.assertFalse(s.startup())
        self.assertTrue((self.store/'rollback.pending').is_dir())
        self.assertFalse(s.startup())  # failed backend restarts without token
        self.assert_original()
        self.assertTrue(self.api()['error'])

    def test_automatic_install_requires_a_pinned_key_and_joint_opt_in(self):
        configure = dict(action='configure', _desktop=True, enabled=True, downloads=True)
        for key in ('0'*64, True):
            with self.assertRaises(ValueError):
                updates.api(self.db, dict(configure, publisher=key))
        with self.assertRaises(ValueError):
            self.api('arm', _automatic=True)
        opt = dict(configure, publisher=self.api()['fingerprint'])
        self.assertTrue(updates.api(self.db, opt)['automatic'])
        with patch.object(updates,'_latest'), patch.object(updates, '_stage'):
            updates.api(self.db, dict(_desktop=True, action='auto'))
        self.assertTrue(self.api()['armed'])
        self.assertFalse(updates.api(self.db, configure)['automatic'])
        self.assertFalse(self.api()['armed'])
        updates.api(self.db, opt)
        self.stage(False)
        with self.assertRaises(ValueError):
            self.api('arm', _automatic=True)
        self.assert_original()

    def test_write_failure_rolls_back_immediately(self):
        self.api('arm')
        write = s._put

        def fail(path, data, *args):
            if path == self.root/'updates.py' and data != self.old['updates.py']:
                raise OSError('synthetic failure')
            write(path, data, *args)

        with patch.object(s, '_put', side_effect=fail):
            self.assertFalse(s.startup())
        self.assertTrue(self.api()['error'])
        self.assert_original()

    def test_publisher_matches_verifier(self):
        source = Path(__file__).resolve().parents[1]/'packaging/sign_update.py'
        if not source.is_file():
            self.skipTest('Publisher resides only in the source checkout.')
        spec = importlib.util.spec_from_file_location('release_signer', source)
        publisher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(publisher)
        base, target = self.home/'base', self.home/'target'
        for root in (base, target):
            for name, data in self.files.items():
                dest = root/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
        for name, data in self.old.items():
            (base/'app'/name).write_bytes(data)
        signature = publisher.sign(base, target, self.files, self.key)
        self.stage(signature)
        self.api('arm')
        self.assertTrue(s.startup())
        (target/'packaging/install.py').write_bytes(b'new dependency')
        with self.assertRaises(ValueError):
            publisher.sign(base, target, self.files, self.key)


if __name__ == '__main__':
    unittest.main()
