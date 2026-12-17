"""Desktop microphone capture. Only opaque IDs and the final memory WAV leave here."""
from array import array
import atexit
import hashlib
import io
import json
import math
import os
import re
import secrets
import select
import subprocess
import sys
import threading
import time
import wave

_PACTL = '/usr/bin/pactl'
_PAREC = '/usr/bin/parec'
_RATE = 16000
_HEARTBEAT = 4.0
_SCAN = 0.65
_GATE = threading.Lock()
_active = None


def _environment():
    # Keep both the discovery and recording clients on this user's local socket.
    return dict(os.environ, LC_ALL='C.UTF-8', PULSE_SERVER=f'unix:/run/user/{os.getuid()}/pulse/native')


def _query(*args, timeout=0.9):
    try:
        result = subprocess.run([_PACTL, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=_environment(), timeout=timeout, check=True)
        if len(result.stdout) <= 4 * 1024**2:
            return result.stdout.decode('utf-8').strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    raise ValueError('Cannot reach local audio. Check the desktop sound settings.')


def _default():
    try:
        return _query('get-default-source')
    except ValueError:
        return ''


def _unavailable(value):
    return str(value).strip().lower() in {'no', 'not available', 'unavailable', 'disconnected', 'false'}


def _input(source):
    name = source.get('name')
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,255}', name):
        return None
    key = name.lower()
    props = source.get('properties') or {}
    if (key.isdigit() or key == 'null' or key.endswith('.monitor') or key.startswith(
            ('alsa_output.', 'bluez_output.', 'auto_null', 'null_sink', 'null-sink'))
            or 'null-sink' in str(source.get('driver', '')).lower()
            or str(props.get('device.class', '')).lower() == 'monitor'
            or str(props.get('media.class', '')).lower().startswith('audio/sink')
            or str(source.get('monitor_of_sink', '')).lower() not in ('', 'none', 'n/a', '-1', '4294967295')
            or source.get('monitor_source') not in ('', None, 'n/a', -1, 4294967295)
            or str(source.get('state', '')).upper() not in ('', 'IDLE', 'SUSPENDED', 'RUNNING')
            or _unavailable(source.get('availability', source.get('available')))):
        return None
    active = source.get('active_port') or ''
    if isinstance(active, dict):
        if _unavailable(active.get('availability')):
            return None
        active = active.get('name', '')
    ports = source.get('ports') or []
    if isinstance(ports, dict):
        ports = [dict(p, name=k) for k, p in ports.items()]
    if ports and not any((not active or p.get('name') == active)
                         and not _unavailable(p.get('availability')) for p in ports):
        return None
    channels = []
    for channel in (source.get('volume') or {}).values():
        pct = str(channel.get('value_percent', '')).strip().rstrip('%')
        if re.fullmatch(r'\d{1,5}', pct):
            channels.append(int(pct))
        elif isinstance(channel.get('value'), int):
            channels.append(round(channel['value'] * 100 / 65536))
    description = source.get('description') or props.get('device.description') or 'Microphone'
    label = ' '.join(''.join(c if c.isprintable() else ' ' for c in description).split())[:160]
    info = {'id': hashlib.sha256(name.encode()).hexdigest()[:32], 'label': label or 'Microphone',
            'muted': source.get('mute') in (True, 'true', 'yes', '1'), 'volume': max(channels, default=0)}
    return name, (source.get('index'), active), info


def _inputs(timeout=0.9):
    try:
        data = json.loads(_query('-f', 'json', 'list', 'sources', timeout=timeout))
        if not isinstance(data, list):
            raise TypeError
        return [entry for s in data if isinstance(s, dict) and (entry := _input(s))]
    except (AttributeError, TypeError, json.JSONDecodeError, OverflowError, RecursionError):
        raise ValueError('Cannot read desktop audio inputs.') from None


def devices():
    """List selectable inputs without exposing native names, indices or device properties."""
    entries = _inputs()
    default = _default()
    inputs = [dict(info, default=name == default) for name, _, info in entries]
    return {'inputs': inputs, 'default': next((i['id'] for i in inputs if i['default']), '')}


def _resolve(device, timeout=0.9):
    if not isinstance(device, str):
        raise ValueError('Choose an available microphone.')
    default = _default() if not device else ''
    for name, identity, info in _inputs(timeout):
        if (device and info['id'] == device) or (not device and name == default):
            if info['muted']:
                raise ValueError('This microphone is muted. Unmute it in Sound settings.')
            if info['volume'] <= 0:
                raise ValueError('Raise the microphone input volume in Sound settings.')
            return name, identity, info
    raise ValueError('The selected microphone is not available. Choose a connected input.')


def _reap(process):
    try:
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass  # The child exited between poll and signal. Still wait for it.
        try:
            process.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=0.8)
    finally:
        if process.stdout is not None:
            process.stdout.close()


class _Recording:
    def __init__(self, selection, limit, testing):
        self.selection = selection
        self.limit = limit
        self.testing = testing
        self.token = secrets.token_urlsafe(24)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.ended = threading.Event()
        self.started = self.heartbeat = time.monotonic()
        self.peak = 0.0
        self.seconds = 0.0
        self.audio = bytearray()
        self.error = ''
        self.worker = threading.Thread(target=self._run, name='local-microphone', daemon=True)

    def launch(self):
        # Pin the stream to the resolved input, including for the system default.
        args = [_PAREC, '--raw', '--format=s16le', '--channels=1', '--rate=16000',
                '--latency-msec=50', '--property=node.dont-reconnect=true',
                '--property=node.dont-move=true', '--property=node.dont-fallback=true',
                '--device=' + self.selection[0]]
        self.process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, bufsize=0, env=_environment())
        try:
            self.worker.start()
        except BaseException:
            _reap(self.process)
            raise

    def _verify(self, timeout=0.9):
        current = _resolve(self.selection[2]['id'], timeout)
        if current[:2] != self.selection[:2]:
            raise ValueError('The microphone connection changed. Select the input again.')

    def _read(self):
        fd = self.process.stdout.fileno()
        start = last_data = self.started
        next_check = start + _SCAN
        capacity = remaining = int(self.limit * _RATE) * 2
        tail = b''
        while not self.stop.is_set() and remaining > 0:
            now = time.monotonic()
            with self.lock:
                heartbeat_left = self.heartbeat + _HEARTBEAT - now
            if heartbeat_left <= 0:
                raise ValueError('Microphone stopped because the window stopped responding.')
            time_left = min(heartbeat_left, start + self.limit - now)
            if time_left <= 0:
                break
            if now - last_data >= 3:
                raise ValueError('No audio arrived from the microphone.')
            if now >= next_check and time_left >= .15:
                self._verify(timeout=min(.9, time_left))
                next_check = time.monotonic() + _SCAN
                continue
            if not select.select([fd], [], [], min(0.06, time_left))[0]:
                continue
            chunk = os.read(fd, min(4096, remaining - len(tail)))
            if not chunk:
                raise ValueError('The microphone stopped. Check the selected input.')
            last_data = time.monotonic()
            frame = tail + chunk
            tail = frame[len(frame) & ~1:]
            frame = frame[:len(frame) & ~1]
            if not frame:
                continue
            samples = array('h', frame)
            if sys.byteorder == 'big':
                samples.byteswap()
            peak = max(abs(min(samples)), abs(max(samples))) / 32768
            if not self.testing:
                self.audio.extend(frame)
            remaining -= len(frame)
            with self.lock:
                self.peak = max(peak, self.peak)
                self.seconds = (capacity - remaining) / (2 * _RATE)

    def _run(self):
        try:
            self._read()
        except ValueError as exc:
            self.error = str(exc)
        except Exception:
            self.error = 'Microphone capture failed. Check the selected input.'
        finally:
            try:
                _reap(self.process)
            except (OSError, subprocess.SubprocessError):
                self.error = 'Cannot stop the microphone normally.'
            if self.error:
                self.audio.clear()
            self.ended.set()
        # A recording at its time limit is available briefly for the final poll.
        if self.audio and not self.stop.wait(_HEARTBEAT):
            self.audio.clear()
            self.error = 'The recording expired before it was collected.'

    def halt(self):
        self.stop.set()
        self.worker.join()


def start(device='', limit=120, testing=False):
    """Begin one bounded recording. An empty device resolves the current default once."""
    global _active
    if (type(limit) not in (int, float) or not 1 <= limit <= 180 or not math.isfinite(limit)
            or not isinstance(testing, bool)):
        raise ValueError('Use a recording limit between 1 and 180 seconds.')
    with _GATE:
        if _active:
            if not _active.ended.is_set():
                raise ValueError('A microphone session is already running.')
            _active.halt()
            _active.audio.clear()
            _active = None
        session = _Recording(_resolve(device), limit, testing)
        try:
            session.launch()
        except (OSError, RuntimeError, subprocess.SubprocessError):
            raise ValueError('Cannot start the local microphone recorder.') from None
        _active = session
        return {'token': session.token, 'label': session.selection[2]['label']}


def _get(token):
    if not _active or not isinstance(token, str) or not token.isascii() or not secrets.compare_digest(_active.token, token):
        raise ValueError('This microphone session is no longer active.')
    return _active


def level(token):
    with _GATE:
        session = _get(token)
        # Meter sessions are discarded without decoding. Report a disconnect here
        # so the UI cannot mistake a partial signal for a successful test.
        if session.testing and session.ended.is_set() and session.error:
            raise ValueError(session.error)
        with session.lock:
            now = time.monotonic()
            if now - session.heartbeat < _HEARTBEAT:
                session.heartbeat = now
            peak, session.peak = session.peak, 0.0
            return {'level': peak, 'seconds': session.seconds, 'ended': session.ended.is_set()}


def preview(token):
    """Bound a partial transcript to the last 12 seconds without stopping capture."""
    with _GATE:
        session=_get(token)
        if session.testing:raise ValueError('Meter has no recording.')
        audio=bytes(session.audio[-24*_RATE:])
    if len(audio)<_RATE:return b''
    output=io.BytesIO()
    with wave.open(output,'wb') as wav:
        wav.setparams((1,2,_RATE,0,'NONE','not compressed'))
        wav.writeframes(audio)
    return output.getvalue()


def finish(token, discard=False, *, start=0):
    """Stop, reap and consume the session once. Meter tests never retain any PCM."""
    global _active
    with _GATE:
        session = _get(token)
        session.halt()
        _active = None
        try:
            if discard or session.testing:
                return b''
            if session.error:
                raise ValueError(session.error)
            if not session.audio:
                raise ValueError('No audio was captured. Try speaking for a little longer.')
            session._verify()
            output = io.BytesIO()
            with wave.open(output, 'wb') as wav:
                wav.setparams((1, 2, _RATE, 0, 'NONE', 'not compressed'))
                # A spoken interruption includes a short pre-roll without
                # transcribing the entire preceding answer or silent wait.
                offset = int(start * _RATE) * 2
                if offset >= len(session.audio):
                    raise ValueError('No speech was captured after the interruption.')
                wav.writeframes(session.audio[offset:])
            return output.getvalue()
        finally:
            session.audio.clear()


def close():
    """Idempotent cancellation for desktop shutdown or a window closing."""
    global _active
    with _GATE:
        if _active:
            _active.halt()
            _active.audio.clear()
            _active = None


atexit.register(close)
