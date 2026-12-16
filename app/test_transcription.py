"""Private, headless dictation tests. Never capture live audio or use a playback device."""
import array
import io
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import features as f


def wav(pcm, rate=16000, channels=1, width=2):
    out = io.BytesIO()
    with wave.open(out, 'wb') as writer:
        writer.setparams((channels, width, rate, 0, 'NONE', 'not compressed'))
        writer.writeframes(pcm)
    return out.getvalue()


def chunk(original, kind, extra):
    contents = original[8:] + struct.pack('<4sI', kind, len(extra)) + extra + b'\0' * (len(extra) % 2)
    return struct.pack('<4sI', b'RIFF', len(contents)) + contents


PCM = struct.pack('<hh', -800, 800) * 8000
RECORDING = wav(PCM)


class Dictation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.voice = Path(directory.name)
        (self.voice/'whisper-cli').touch(mode=0o700)
        (self.voice/'ggml-base.bin').write_bytes(b'model fixture')
        self.enterContext(patch.object(f, 'VOICE', self.voice))
        self.run = self.enterContext(patch.object(f.subprocess, 'run'))
        self.run.return_value = subprocess.CompletedProcess([], 0, ' A short\ntranscript.\n'.encode())

    def test_languages_and_plain_text(self):
        self.assertEqual(len(f.DICTATION_LANGUAGES), 100)
        self.assertTrue({'auto', 'en', 'nl', 'de', 'ar', 'fr', 'es', 'it', 'haw', 'ja'} <= f.DICTATION_LANGUAGES.keys())
        self.assertNotIn('yue', f.DICTATION_LANGUAGES)  # Requires a different vocabulary.
        self.assertEqual(f.transcribe(RECORDING), 'A short transcript.')
        argv = self.run.call_args.args[0]
        self.assertEqual(argv[argv.index('-l') + 1], 'auto')
        self.run.return_value.stdout = '  مرحباً بالعالم.  '.encode()
        self.assertEqual(f.transcribe(RECORDING, 'ar'), 'مرحباً بالعالم.')
        argv = self.run.call_args.args[0]
        self.assertEqual(argv[argv.index('-l') + 1], 'ar')
        self.assertNotIn('-tr', argv)
        for option in ('-ng', '-nt', '-np', '-sns', '-otxt'):
            self.assertIn(option, argv)
        for invalid in ('', 'english', 'en-US', '-tr', None, [], {}, 0):
            with self.assertRaisesRegex(ValueError, 'language'):
                f.transcribe(RECORDING, invalid)
        self.assertEqual(self.run.call_count, 2)

    def test_only_canonical_audio_sent_over_stdin(self):
        original = chunk(RECORDING, b'LIST', b'synthetic metadata only')
        with patch.object(f.tempfile, 'TemporaryDirectory', side_effect=AssertionError('unexpected disk write')):
            f.transcribe(original)
        argv = self.run.call_args.args[0]
        self.assertEqual(argv[argv.index('-f') + 1], '-')
        self.assertEqual(argv[argv.index('-of') + 1], '-')
        self.assertEqual(self.run.call_args.kwargs['input'], RECORDING)
        self.assertIs(self.run.call_args.kwargs['stderr'], subprocess.DEVNULL)
        self.assertEqual(set(p.name for p in self.voice.iterdir()), {'whisper-cli', 'ggml-base.bin'})

    def test_invalid_container(self):
        for bad in (None, '', b'', b'not a wave' * 8, RECORDING[:-1], RECORDING + b'trailing',
                    wav(PCM, rate=48000), wav(PCM, width=1), wav(PCM, channels=2),
                    chunk(RECORDING, b'data', PCM), chunk(RECORDING, b'fmt ', bytes(16)),
                    RECORDING[:20] + b'\x03\x00' + RECORDING[22:],
                    RECORDING[:34] + b'\x0f\x00' + RECORDING[36:],
                    RECORDING[:40] + struct.pack('<I', len(PCM) - 1) + PCM,
                    RECORDING[:40] + struct.pack('<I', 0xffffffff) + PCM):
            with self.assertRaisesRegex(ValueError, '16 kHz'):
                f.transcribe(bad)
        self.run.assert_not_called()

    def test_valid_extensible_pcm(self):
        ext = struct.pack('<HHI', 22, 16, 4) + bytes.fromhex('0100000000001000800000aa00389b71')
        body = RECORDING[8:16] + struct.pack('<IH', 40, 65534) + RECORDING[22:36] + ext + RECORDING[36:]
        f.transcribe(struct.pack('<4sI', b'RIFF', len(body)) + body)
        self.assertEqual(self.run.call_args.kwargs['input'], RECORDING)

    def test_length_bounds(self):
        with self.assertRaisesRegex(ValueError, 'too short'):
            f.transcribe(wav(PCM[:15998]))
        with self.assertRaisesRegex(ValueError, '3 minutes'):
            f.transcribe(wav(PCM * 180 + b'\x00\x00'))
        self.run.assert_not_called()
        f.transcribe(wav(PCM[:16000]))
        f.transcribe(wav(PCM * 180))
        self.assertEqual(self.run.call_count, 2)

    def test_silence_dc_quiet_noise_click_and_empty_transcript(self):
        for samples in (bytes(len(PCM)), struct.pack('<h', 4000) * 16000,
                        struct.pack('<hh', -15, 15) * 8000, PCM[:640] + bytes(33000)):
            with self.assertRaisesRegex(ValueError, 'No clear speech'):
                f.transcribe(wav(samples))
        self.run.assert_not_called()
        for transcript in ('', '  ... ', '[BLANK_AUDIO]', '(music) [silence]', '♫'):
            self.run.return_value.stdout = transcript.encode()
            with self.assertRaisesRegex(ValueError, 'No clear speech'):
                f.transcribe(RECORDING)

    def test_failures_and_release_after_timeout(self):
        for error, message in [(subprocess.TimeoutExpired('fixture', 120), 'timed out'),
                               (subprocess.CalledProcessError(1, 'fixture'), 'could not transcribe'),
                               (OSError('private details'), 'unavailable')]:
            self.run.side_effect = error
            with self.assertRaisesRegex(ValueError, message):
                f.transcribe(RECORDING)
        self.run.side_effect = None
        self.assertEqual(f.transcribe(RECORDING), 'A short transcript.')
        (self.voice/'ggml-base.bin').unlink()
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            f.transcribe(RECORDING)

    def test_overlap_is_rejected(self):
        def transcribe_again(*args, **kwargs):
            with self.assertRaisesRegex(ValueError, 'Another recording'):
                f.transcribe(RECORDING)
            return subprocess.CompletedProcess([], 0, b'Welcome.')
        self.run.side_effect = transcribe_again
        self.assertEqual(f.transcribe(RECORDING), 'Welcome.')
        self.assertEqual(self.run.call_count, 1)


class InstalledWhisper(unittest.TestCase):
    @unittest.skipUnless((f.VOICE/'whisper-cli').is_file() and (f.VOICE/'ggml-base.bin').is_file(),
                         'Whisper was omitted from this installation')
    def test_sample(self):
        sample = f.ROOT/'cache/whisper.cpp/samples/jfk.wav'
        if sample.is_file():
            self.assertIn('country', f.transcribe(sample.read_bytes()).lower())
            return
        if not Path('/usr/bin/espeak-ng').is_file():
            self.skipTest('No test speech source installed')
        # --stdout is mandatory. Capture every audio byte in memory, never play it.
        speech = subprocess.run(['/usr/bin/espeak-ng', '--stdout', '-v', 'en', '-s', '135',
                                 'This is a simple test of local speech recognition. The sky is blue and the grass is green.'],
                                check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12).stdout
        with wave.open(io.BytesIO(speech), 'rb') as clip:
            samples = array.array('h', clip.readframes(clip.getnframes()))
            rate = clip.getframerate()
        converted = array.array('h', (samples[i*rate//16000] for i in range(len(samples)*16000//rate)))
        transcript = f.transcribe(wav(converted.tobytes()), 'en').casefold()
        self.assertGreaterEqual(sum(word in transcript for word in ('simple', 'test', 'speech', 'blue', 'green')), 3)
