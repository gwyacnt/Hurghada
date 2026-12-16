"""Offline dictation API checks with temporary SQLite and fully mocked audio."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import call, patch

import dictation


class DictationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'settings.sqlite'
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        dictation.init(self.db)
        self.enterContext(patch.object(dictation, '_session', None))
        self.mic = self.enterContext(patch.object(dictation, 'microphone', autospec=True))
        self.recognize = self.enterContext(patch.object(dictation.features, 'transcribe', autospec=True))
        self.ready = self.enterContext(patch.object(dictation, 'ready', return_value=True))
        self.mic.devices.return_value = {
            'inputs': [dict(id='primary', label='Default mic', default=True, muted=False, volume=75),
                       dict(id='second', label='Other mic', default=False, muted=False, volume=90)],
            'default': 'primary',
        }
        self.mic.start.return_value = {'token': 'fixture-token', 'label': 'Other mic'}
        self.mic.level.return_value = {'level': .45, 'seconds': 1.5, 'ended': False}
        # Even if the capture layer returned bytes on discard, they must never be decoded.
        self.mic.finish.return_value = b'synthetic-audio'
        self.recognize.return_value = 'Fixture transcript'

    def api(self, action='get', desktop=True, **data):
        return dictation.api(self.db, dict(data, action=action, _desktop=desktop))

    def save(self, device='second', language='nl', duration=60, desktop=True):
        return self.api('save', desktop, input=device, language=language, duration=duration)

    def test_initial_defaults_and_description(self):
        expected = dict(input='', language='auto', duration=120)
        self.assertEqual(dictation.preferences(self.db, True), expected)
        self.assertEqual(dictation.preferences(self.db, False), expected)
        data = dictation.api(self.db, {'_desktop': True})
        self.assertEqual(data['settings'], expected)
        self.assertTrue(data['ready'])
        self.assertEqual(data['error'], '')
        self.assertEqual(data['inputs'], self.mic.devices.return_value['inputs'])
        self.assertEqual(data['default'], 'primary')
        self.assertEqual(tuple(data['limits']), (30, 60, 90, 120, 180))
        self.assertTrue({'auto', 'en', 'nl', 'ar'} <= data['languages'].keys())
        self.mic.devices.assert_called_once_with()
        self.mic.start.assert_not_called()

    def test_committed_settings_survive_reopening_and_independent_updates(self):
        desktop = self.save()
        mobile = self.save('', 'ar', 90, desktop=False)
        self.assertEqual(desktop, {'input': 'second', 'language': 'nl', 'duration': 60})
        self.assertEqual(mobile, {'input': '', 'language': 'ar', 'duration': 90})
        self.assertFalse(self.db.in_transaction)
        self.db.close()
        with closing(sqlite3.connect(self.path)) as reopened:
            dictation.init(reopened)
            self.assertEqual(dictation.preferences(reopened, True), desktop)
            self.assertEqual(dictation.preferences(reopened, False), mobile)
            dictation.api(reopened, dict(action='save', language='de', duration=180))
            self.assertEqual(dictation.preferences(reopened, True), desktop)
            self.assertEqual(dictation.preferences(reopened, False)['language'], 'de')
            rows = reopened.execute('SELECT scope,input FROM dictation_settings ORDER BY scope').fetchall()
            self.assertEqual(rows, [('desktop', 'second'), ('mobile', '')])

    def test_mobile_description_and_save_never_enumerate_or_select_pc_devices(self):
        self.save()
        self.mic.reset_mock()
        data = dictation.api(self.db, {})
        self.assertEqual((data['inputs'], data['default'], data['settings']['input']), ([], '', ''))
        self.assertNotIn('Other mic', str(data))
        self.save('', 'en', 30, desktop=False)
        with self.assertRaises(ValueError):
            self.save('second', 'nl', 60, desktop=False)
        self.assertEqual(self.api(desktop=False)['settings']['language'], 'en')
        self.assertEqual(self.mic.mock_calls, [])

    def test_only_literal_desktop_true_can_control_pc_even_with_valid_token(self):
        token = self.api('start')['token']
        self.mic.reset_mock()
        for desktop in (False, None, 1, 'true', [], {}):
            for action in ('start', 'test', 'level', 'stop', 'cancel'):
                with self.subTest(desktop=desktop, action=action), self.assertRaises(ValueError):
                    self.api(action, desktop, token=token)
        with self.assertRaises(ValueError):
            dictation.api(self.db, {'action': 'stop', 'token': token})
        self.assertEqual(self.mic.mock_calls, [])
        self.recognize.assert_not_called()
        self.assertEqual(self.api('level', token=token), self.mic.level.return_value)

    def test_bad_values_do_not_replace_settings_or_start_capture(self):
        saved = self.save()
        for language in (None, '', 'not-a-language', ['auto'], 1, True):
            with self.subTest(language=language), self.assertRaises(ValueError):
                self.save(language=language)
        for limit in (None, False, '60', 60.0, -30, 0, 1, 45, 181, 3600):
            with self.subTest(duration=limit), self.assertRaises(ValueError):
                self.save(duration=limit)
        for device in (None, [], 4, 'missing-input', 'raw-device-name'):
            with self.subTest(device=device), self.assertRaises(ValueError):
                self.save(device)
        for device in (None, 42, 'x' * 257):
            with self.subTest(test_input=device), self.assertRaises(ValueError):
                self.api('test', input=device)
        with self.assertRaises(ValueError):
            self.api('unexpected')
        self.assertEqual(self.api()['settings'], saved)
        self.mic.start.assert_not_called()
        self.recognize.assert_not_called()

    def test_invalid_stored_mobile_values_fall_back_without_exposing_a_device(self):
        with self.db:
            self.db.execute('INSERT INTO dictation_settings VALUES(?,?,?,?)',
                            ('mobile', 'private-input', 'invalid', 700))
        self.assertEqual(self.api(desktop=False)['settings'],
                         dict(input='', language='auto', duration=120))
        self.assertFalse(self.mic.mock_calls)

    def test_device_errors_do_not_erase_saved_choice_or_select_another_mic(self):
        saved = self.save()
        self.mic.devices.return_value['inputs'].pop()
        description = self.api()
        self.assertEqual(description['settings'], saved)
        self.assertEqual(description['default'], 'primary')
        self.mic.start.side_effect = ValueError('Input unavailable')
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.api('start', input='primary')
        self.mic.start.assert_called_once_with('second', limit=60, testing=False)
        with self.assertRaises(ValueError):
            self.save('second', 'de', 30)
        self.assertEqual(dictation.preferences(self.db, True), saved)
        self.recognize.assert_not_called()

    def test_discovery_errors_are_described_without_exposing_system_paths(self):
        saved = self.save()
        for exc, description in ((ValueError('Inputs unavailable'), 'Inputs unavailable'),
                                 (OSError('/private/audio/socket'), 'Could not list audio inputs.')):
            self.mic.devices.side_effect = exc
            data = self.api()
            self.assertEqual(data['error'], description)
            self.assertEqual(data['settings'], saved)
            self.assertEqual((data['inputs'], data['default']), ([], ''))
        self.mic.start.assert_not_called()

    def test_system_default_and_every_configured_limit_flow_to_capture(self):
        for limit in (30, 60, 90, 120, 180):
            with self.subTest(limit=limit):
                self.save('', 'auto', limit)
                started = self.api('start', input='second', duration=999, language='xx')
                self.mic.start.assert_called_with('', limit=limit, testing=False)
                self.assertEqual((started['duration'], started['language']), (limit, 'auto'))
                self.assertEqual(self.api('cancel', token=started['token']), {'discarded': True})
        self.mic.devices.assert_not_called()
        self.recognize.assert_not_called()

    def test_delayed_stop_keeps_language_at_start_and_releases_capture_before_recognition(self):
        self.save('second', 'nl', 60)
        started = self.api('start', input='primary', duration=180, language='fr')
        self.mic.start.assert_called_once_with('second', limit=60, testing=False)
        self.assertEqual(started, dict(token='fixture-token', label='Other mic', duration=60, language='nl'))
        self.save('primary', 'ar', 90)
        self.assertEqual(self.api('level', token=started['token']), self.mic.level.return_value)
        self.recognize.assert_not_called()

        def recognize(audio, language):
            self.assertFalse(dictation._LOCK.locked())
            self.assertIsNone(dictation._session)
            self.mic.finish.assert_called_once_with('fixture-token', discard=False)
            self.assertEqual((audio, language), (b'synthetic-audio', 'nl'))
            return 'Ready for review'

        self.recognize.side_effect = recognize
        self.assertEqual(self.api('stop', token=started['token'], language='de'), {'text': 'Ready for review'})
        self.recognize.assert_called_once()
        with self.assertRaises(ValueError):
            self.api('stop', token=started['token'])
        next_session = self.api('start')
        self.assertEqual((next_session['language'], next_session['duration']), ('ar', 90))
        self.mic.start.assert_called_with('primary', limit=90, testing=False)

    def test_test_mode_uses_unsaved_input_for_ten_seconds_even_without_whisper(self):
        saved = self.save()
        self.ready.return_value = False
        with self.assertRaises(ValueError):
            self.api('start')
        self.mic.start.assert_not_called()
        result = self.api('test', input='primary', duration=180)
        self.assertEqual(result['duration'], 10)
        self.mic.start.assert_called_once_with('primary', limit=10, testing=True)
        self.assertEqual(self.api('stop', token=result['token']), {'discarded': True})
        self.mic.finish.assert_called_once_with(result['token'], discard=True)
        self.assertEqual(dictation.preferences(self.db, True), saved)
        result = self.api('test')
        self.mic.start.assert_called_with('second', limit=10, testing=True)
        self.api('cancel', token=result['token'])
        self.recognize.assert_not_called()

    def test_wrong_token_cancel_and_window_close_never_transcribe(self):
        token = self.api('start')['token']
        for action in ('level', 'cancel', 'stop'):
            for bad in (None, '', 'other-token', 7, []):
                with self.subTest(action=action, token=bad), self.assertRaises(ValueError):
                    self.api(action, token=bad)
        self.mic.level.assert_not_called()
        self.mic.finish.assert_not_called()
        self.assertEqual(self.api('cancel', token=token), {'discarded': True})
        self.mic.finish.assert_called_once_with(token, discard=True)
        self.api('start')
        dictation.close()
        self.mic.close.assert_called_once_with()
        with self.assertRaises(ValueError):
            self.api('stop', token=token)
        self.recognize.assert_not_called()

    def test_failed_second_start_preserves_first_session(self):
        token = self.api('start')['token']
        self.mic.start.side_effect = ValueError('A session is already running.')
        with self.assertRaises(ValueError):
            self.api('test')
        self.api('stop', token=token)
        self.recognize.assert_called_once_with(b'synthetic-audio', 'auto')

    def test_capture_and_decoder_failures_consume_token_exactly_once(self):
        token = self.api('start')['token']
        self.mic.finish.side_effect = ValueError('Input disappeared')
        with self.assertRaisesRegex(ValueError, 'disappeared'):
            self.api('stop', token=token)
        with self.assertRaises(ValueError):
            self.api('stop', token=token)
        self.recognize.assert_not_called()
        self.mic.finish.side_effect = None
        self.recognize.side_effect = ValueError('Speech unavailable')
        token = self.api('start')['token']
        with self.assertRaisesRegex(ValueError, 'Speech unavailable'):
            self.api('stop', token=token)
        with self.assertRaises(ValueError):
            self.api('stop', token=token)
        self.assertEqual(self.mic.finish.call_args_list, [call(token, discard=False)] * 2)
        self.recognize.assert_called_once()


if __name__ == '__main__':
    unittest.main()
