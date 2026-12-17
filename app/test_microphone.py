"""Offline microphone tests. Every process is mocked, and PCM comes from a pipe."""
import io
import json
import os
import struct
import subprocess
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import microphone as mic


def source(name='alsa_input.mock', index=5, **overrides):
    data = dict(name=name, index=index, description='Fixture microphone', mute=False,
                state='SUSPENDED', volume={'mono': {'value_percent': '75%'}},
                active_port='mic', ports=[dict(name='mic', availability='availability unknown')],
                properties={'device.class': 'sound', 'media.class': 'Audio/Source'})
    return dict(data, **overrides)


class FakeRecorder:
    def __init__(self):
        rd, self.writer = os.pipe()
        self.stdout = os.fdopen(rd, 'rb', buffering=0)
        self.returncode = None
        self.stubborn = False
        self.reaped = self.killed = False

    def send(self, payload):
        while payload:
            payload = payload[os.write(self.writer, payload):]

    def poll(self):
        return self.returncode

    def terminate(self):
        if not self.stubborn:
            self.exit()

    def exit(self):
        self.returncode = 0
        writer, self.writer = self.writer, None
        if writer is not None:
            os.close(writer)

    def kill(self):
        self.killed = True
        self.exit()

    def wait(self, timeout):
        if self.returncode is None:
            raise subprocess.TimeoutExpired('fixture', timeout)
        self.reaped = True
        return self.returncode


class MicrophoneTests(unittest.TestCase):
    def setUp(self):
        self.sources = [source(), source('usb.input', 7, description='Second mic')]
        self.default = self.sources[0]['name']
        self.recorders = []
        self.commands = []
        # Install both guards before invoking any application code.
        for obj, key, fn in ((mic.subprocess, 'Popen', self.spawn), (mic.subprocess, 'run', self.query)):
            p = patch.object(obj, key, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.cleanup_recorders)

    def cleanup_recorders(self):
        mic.close()
        for p in self.recorders:
            self.assertTrue(p.reaped and p.stdout.closed and p.writer is None)

    def query(self, args, **kw):
        self.assertNotIn('shell', kw)
        self.assertTrue(kw['env']['PULSE_SERVER'].startswith('unix:'))
        self.assertLessEqual(kw['timeout'], 1)
        if args == ['/usr/bin/pactl', '-f', 'json', 'list', 'sources']:
            data = json.dumps(self.sources)
        elif args == ['/usr/bin/pactl', 'get-default-source']:
            data = self.default
        else:
            raise AssertionError('Unexpected command')
        return SimpleNamespace(stdout=data.encode())

    def spawn(self, args, **kw):
        self.assertEqual(args[0], '/usr/bin/parec')
        self.assertEqual(kw['stdin'], subprocess.DEVNULL)
        self.assertEqual(kw['stderr'], subprocess.DEVNULL)
        self.assertEqual(kw['stdout'], subprocess.PIPE)
        self.assertNotIn('shell', kw)
        self.commands.append(args)
        p = FakeRecorder()
        self.recorders.append(p)
        return p

    def wait_for(self, check):
        deadline = time.monotonic() + 2
        while not check() and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertTrue(check())

    def test_device_list_excludes_monitors_sinks_and_disconnected_ports(self):
        self.sources.extend([
            source('speaker.monitor'), source('auto_null'), source('alsa_output.test'),
            source('invalid', monitor_of_sink=0), source('other', monitor_source='speaker'),
            source('bad', properties={'device.class': 'monitor'}),
            source('bad2', properties={'media.class': 'Audio/Sink'}),
            source('disconnected', ports=[dict(name='mic', availability='not available'),
                                          dict(name='line', availability='available')]),
            source('off', state='UNLINKED'), source('@DEFAULT_SOURCE@'), source('--help'),
        ])
        self.sources[1].update(mute=True, volume={'mono': {'value': 32768}})
        result = mic.devices()
        self.assertEqual(len(result['inputs']), 2)
        first, second = result['inputs']
        self.assertEqual(set(first), {'id', 'label', 'muted', 'volume', 'default'})
        self.assertEqual(first['id'], result['default'])
        self.assertTrue(first['default'] and not second['default'])
        self.assertTrue(second['muted'])
        self.assertEqual((first['volume'], second['volume']), (75, 50))
        self.assertNotIn(self.default, str(result))
        self.sources[0]['index'] += 1
        self.assertEqual(mic.devices()['default'], result['default'])
        self.default = 'speaker.monitor'
        self.assertEqual(mic.devices()['default'], '')
        with self.assertRaises(ValueError):
            mic.start()
        self.assertFalse(self.recorders)

    def test_reject_unavailable_muted_zero_volume_and_raw_names(self):
        chosen = mic.devices()['inputs'][1]['id']
        with self.assertRaises(ValueError):
            mic.start(self.default)
        self.sources[1]['mute'] = True
        with self.assertRaisesRegex(ValueError, 'muted'):
            mic.start(chosen)
        self.sources[1].update(mute=False, volume={'mono': {'value': 0}})
        with self.assertRaisesRegex(ValueError, 'volume'):
            mic.start(chosen)
        self.sources.pop()
        with self.assertRaises(ValueError):
            mic.start(chosen)
        self.assertFalse(self.recorders)

    def test_transcript_snapshot_does_not_consume_audio(self):
        token=mic.start()['token']
        raw=struct.pack('<h',123)*16000
        self.recorders[-1].send(raw)
        self.wait_for(lambda:len(mic._active.audio)==len(raw))
        preview=mic.preview(token)
        self.assertEqual(preview,mic.finish(token))
        with self.assertRaises(ValueError):mic.preview(token)

    def test_spoken_interruption_transcribes_only_recent_audio(self):
        token = mic.start()['token']
        playback = struct.pack('<h', 1024) * 1600
        user = struct.pack('<h', 256) * 3200
        self.recorders[-1].send(playback + user)
        self.wait_for(lambda: len(mic._active.audio) == len(playback + user))
        with wave.open(io.BytesIO(mic.finish(token, start=.1)), 'rb') as wav:
            self.assertEqual(wav.readframes(4800), user)

    def test_limit_validation(self):
        for limit in (None, '10', False, 0, -1, 180.1, float('nan'), float('inf')):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                mic.start(limit=limit)
        with self.assertRaises(ValueError):
            mic.start(testing='true')
        self.assertFalse(self.recorders)

    def test_default_is_pinned_and_wav_matches_pcm(self):
        token = mic.start()['token']
        self.default = 'usb.input'
        args = self.commands[-1]
        for arg in ('--raw', '--rate=16000', '--channels=1', '--format=s16le', '--device=alsa_input.mock'):
            self.assertIn(arg, args)
        raw = struct.pack('<hhhh', -32768, 0, 16384, -2) * 80
        self.recorders[-1].send(raw[:3])
        self.recorders[-1].send(raw[3:])
        self.wait_for(lambda: len(mic._active.audio) == len(raw))
        progress = mic.level(token)
        self.assertEqual(progress, {'seconds': .02, 'level': 1., 'ended': False})
        self.assertEqual(mic.level(token)['level'], 0)
        data = mic.finish(token)
        with wave.open(io.BytesIO(data), 'rb') as wav:
            self.assertEqual((wav.getnchannels(), wav.getframerate(), wav.getsampwidth()), (1, 16000, 2))
            self.assertEqual(wav.readframes(320), raw)
        with self.assertRaises(ValueError):
            mic.finish(token)

    def test_test_mode_never_buffers_audio_and_explicit_device_is_pinned(self):
        chosen = mic.devices()['inputs'][1]['id']
        rec = mic.start(chosen, testing=True)
        self.assertEqual(rec['label'], 'Second mic')
        self.assertIn('--device=usb.input', self.commands[-1])
        self.recorders[-1].send(struct.pack('<h', -16384) * 160)
        self.wait_for(lambda: mic._active.seconds > 0)
        self.assertEqual(mic.level(rec['token'])['level'], .5)
        self.assertFalse(mic._active.audio)
        self.assertEqual(mic.finish(rec['token']), b'')

    def test_cancel_reaps_even_a_stubborn_process(self):
        token = mic.start()['token']
        p = self.recorders[-1]
        p.stubborn = True
        p.send(b'\x01\x00' * 64)
        self.wait_for(lambda: bool(mic._active.audio))
        session = mic._active
        self.assertEqual(mic.finish(token, discard=True), b'')
        self.assertFalse(session.audio)
        self.assertTrue(p.killed and p.reaped)

    def test_single_session_wrong_token_and_close(self):
        token = mic.start()['token']
        with self.assertRaises(ValueError):
            mic.start()
        for bad in (None, '', 'not-the-token', 'ø'):
            with self.assertRaises(ValueError):
                mic.finish(bad, discard=True)
            with self.assertRaises(ValueError):
                mic.level(bad)
        self.assertFalse(mic.level(token)['ended'])
        mic.close()
        mic.close()
        self.assertEqual(len(self.recorders), 1)
        self.assertTrue(self.recorders[0].reaped)
        self.assertNotEqual(token, mic.start()['token'])

    def test_heartbeat_expiry_reaps_and_discards(self):
        with patch.object(mic, '_HEARTBEAT', .12):
            token = mic.start()['token']
            p = self.recorders[-1]
            p.send(b'\x02\x00' * 64)
            self.assertTrue(mic._active.ended.wait(1))
            self.assertTrue(mic.level(token)['ended'])
            self.assertTrue(p.reaped)
            self.assertFalse(mic._active.audio)
            with self.assertRaisesRegex(ValueError, 'responding'):
                mic.finish(token)

    def test_disappearance_replacement_mute_or_input_change_abort(self):
        with patch.object(mic, '_SCAN', .03):
            for change in ('gone', 'replaced', 'muted', 'port'):
                with self.subTest(change=change):
                    self.sources = [source(), source('fallback', 7)]
                    token = mic.start()['token']
                    self.recorders[-1].send(b'\x03\x00' * 64)
                    if change == 'gone':
                        self.sources.pop(0)
                    elif change == 'replaced':
                        self.sources[0]['index'] += 1
                    elif change == 'port':
                        self.sources[0].update(active_port='line', ports=[dict(name='line')])
                    else:
                        self.sources[0]['mute'] = True
                    self.assertTrue(mic._active.ended.wait(1))
                    self.assertFalse(mic._active.audio)
                    with self.assertRaises(ValueError):
                        mic.finish(token)
            self.assertEqual(len(self.commands), 4)

    def test_pcm_size_limit_stops_stream_before_finish(self):
        token = mic.start(limit=1)['token']
        raw = b'\x05\x00' * 16000
        self.recorders[-1].send(raw)
        self.assertTrue(mic._active.ended.wait(1))
        self.assertTrue(self.recorders[-1].reaped)
        self.assertEqual(mic.level(token)['seconds'], 1)
        with wave.open(io.BytesIO(mic.finish(token)), 'rb') as wav:
            self.assertEqual(wav.getnframes(), 16000)

    def test_wall_limit_stops_even_when_no_bytes_arrive(self):
        token = mic.start(limit=1, testing=True)['token']
        self.assertTrue(mic._active.ended.wait(1.5))
        self.assertTrue(self.recorders[-1].reaped)
        self.assertEqual(mic.finish(token), b'')

    def test_unplug_just_before_finish_never_returns_audio(self):
        token = mic.start()['token']
        self.recorders[-1].send(b'\x05\x00' * 160)
        self.wait_for(lambda: bool(mic._active.audio))
        session = mic._active
        self.sources.clear()
        with self.assertRaises(ValueError):
            mic.finish(token)
        self.assertFalse(session.audio)

    def test_meter_polls_keep_the_session_alive(self):
        with patch.object(mic, '_HEARTBEAT', .17):
            token = mic.start(testing=True)['token']
            for _ in range(5):
                time.sleep(.05)
                self.assertFalse(mic.level(token)['ended'])
            self.assertEqual(mic.finish(token), b'')

    def test_meter_surfaces_a_disconnected_source_after_signal(self):
        token = mic.start(testing=True)['token']
        self.recorders[-1].send(b'\x00\x40' * 32)
        self.recorders[-1].exit()
        self.assertTrue(mic._active.ended.wait(1))
        with self.assertRaisesRegex(ValueError, 'stopped'):
            mic.level(token)
        self.assertEqual(mic.finish(token, discard=True), b'')
        self.assertIsNone(mic._active)

    def test_audio_process_failure_discards_partial_recording(self):
        token = mic.start()['token']
        self.recorders[-1].send(b'\x01\x00' * 32)
        self.recorders[-1].exit()
        self.assertTrue(mic._active.ended.wait(1))
        with self.assertRaisesRegex(ValueError, 'stopped'):
            mic.finish(token)
        self.assertIsNone(mic._active)

    def test_missing_audio_commands_do_not_leak_details(self):
        with patch.object(mic.subprocess, 'run', side_effect=FileNotFoundError('private detail')):
            with self.assertRaisesRegex(ValueError, 'local audio'):
                mic.devices()
        with patch.object(mic.subprocess, 'Popen', side_effect=FileNotFoundError('private detail')):
            with self.assertRaisesRegex(ValueError, 'local microphone'):
                mic.start()
        self.assertIsNone(mic._active)

    def test_concurrent_cancels_only_consume_the_token_once(self):
        token = mic.start()['token']
        outcomes = []
        def cancel():
            try:
                outcomes.append(mic.finish(token, discard=True))
            except ValueError:
                outcomes.append(None)
        workers = [threading.Thread(target=cancel) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=2)
        self.assertCountEqual(outcomes, [b'', None])


if __name__ == '__main__':
    unittest.main()
