"""Private desktop input selection, scoped mobile settings and local speech recognition."""
import os
import math
import threading

import features
import microphone


LIMITS = (30, 60, 90, 120, 180)
_LOCK = threading.Lock()
_session = None


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS dictation_settings(
        scope TEXT PRIMARY KEY CHECK(scope IN ('desktop','mobile')),
        input TEXT NOT NULL, language TEXT NOT NULL, duration INTEGER NOT NULL
    )""")


def preferences(c, desktop):
    row = c.execute('SELECT input,language,duration FROM dictation_settings WHERE scope=?',
                    ('desktop' if desktop else 'mobile',)).fetchone()
    return dict(input=row[0] if desktop and row else '',
                language=row[1] if row and row[1] in features.DICTATION_LANGUAGES else 'auto',
                duration=row[2] if row and row[2] in LIMITS else 120)


def ready():
    cli, model = features.VOICE / 'whisper-cli', features.VOICE / 'ggml-base.bin'
    return cli.is_file() and os.access(cli, os.X_OK) and model.is_file() and os.access(model, os.R_OK)


def _describe(c, desktop):
    cfg = preferences(c, desktop)
    data = dict(settings=cfg, languages=features.DICTATION_LANGUAGES, limits=LIMITS,
                ready=ready(), inputs=[], default='', error='')
    if desktop:
        try:
            data.update(microphone.devices())
        except (OSError, ValueError) as exc:
            data['error'] = str(exc) if isinstance(exc, ValueError) else 'Could not list audio inputs.'
    return data


def close():
    global _session
    with _LOCK:
        microphone.close()
        _session = None


def api(c, d):
    global _session
    desktop = d.get('_desktop') is True
    action = d.get('action', 'get')
    if action == 'get':
        return _describe(c, desktop)
    if action == 'save':
        device = d.get('input', '')
        language, duration = d.get('language'), d.get('duration')
        if not isinstance(language, str) or language not in features.DICTATION_LANGUAGES:
            raise ValueError('Choose an available spoken language.')
        if type(duration) is not int or duration not in LIMITS:
            raise ValueError('Choose an available recording limit.')
        if not isinstance(device, str) or (not desktop and device):
            raise ValueError('Choose a microphone on the PC.')
        if device and device not in {row['id'] for row in microphone.devices()['inputs']}:
            raise ValueError('The selected input is missing. Reconnect it or refresh the device list.')
        with c:
            c.execute('INSERT OR REPLACE INTO dictation_settings VALUES(?,?,?,?)',
                      ('desktop' if desktop else 'mobile', device, language, duration))
        return preferences(c, desktop)
    if not desktop:
        raise ValueError('Only the desktop can use the PC microphone.')
    if action in ('start', 'test'):
        cfg = preferences(c, True)
        test = action == 'test'
        if not test and not ready():
            raise ValueError('Local speech recognition is unavailable. Check Dictation settings.')
        device = d.get('input', cfg['input']) if test else cfg['input']
        if not isinstance(device, str) or len(device) > 256:
            raise ValueError('Choose a microphone in Dictation settings.')
        duration = 10 if test else cfg['duration']
        with _LOCK:
            result = microphone.start(device, limit=duration, testing=test)
            _session = (result['token'], test, cfg['language'])
            return dict(result, duration=duration, language=cfg['language'])
    if action=='preview':
        token=d.get('token')
        with _LOCK:
            if not _session or token!=_session[0] or _session[1]:raise ValueError('Inactive recording.')
            data,language=microphone.preview(token),_session[2]
        return {'text':features.transcribe(data,language) if data else ''}
    if action not in ('level', 'stop', 'cancel'):
        raise ValueError('Unknown dictation action.')
    token = d.get('token')
    with _LOCK:
        if _session is None or not isinstance(token, str) or token != _session[0]:
            raise ValueError('This recording has ended. Start a new one.')
        if action == 'level':
            return microphone.level(token)
        start = d.get('start', 0)
        if type(start) not in (int, float) or not 0 <= start <= 180 or not math.isfinite(start):
            raise ValueError('Invalid recording offset.')
        _, test, language = _session
        _session = None
        discard = test or action == 'cancel'
        data = microphone.finish(token, discard=discard, **({"start": start} if start else {}))
    # Whisper runs without the input open or the capture lock held.
    if discard:
        return {'discarded': True}
    return {'text': features.transcribe(data, language)}
