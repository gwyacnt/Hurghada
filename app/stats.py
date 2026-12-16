"""Read-only, allowlisted telemetry from the local inference service and Linux."""
import math
import os
from pathlib import Path
import re

import features


def _number(value, *, integer=False):
    if type(value) is int or (not integer and type(value) is float):
        if 0 <= value < 2**53 and math.isfinite(value):
            return value


def _count(value):
    return _number(value, integer=True)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _label(value):
    # No paths, URLs, query strings, commands, or opaque key-like strings.
    if (isinstance(value, str) and re.fullmatch(r'[\w][\w .+·()\-]{0,95}', value)
            and not re.search(r'[a-zA-Z0-9]{32}|(?i:\b(?:bearer |sk-|api[_-]?key))', value)):
        return value


def _read(path):
    try:
        return path.read_text('ascii').strip()
    except (OSError, UnicodeError):
        return ''


def _memory(used, total):
    if _count(used) is not None and _count(total) and used <= total:
        return {'used': used, 'total': total}


def _host(proc=Path('/proc'), sys=Path('/sys')):
    mem = dict(re.findall(r'^(MemTotal|MemAvailable):\s+(\d+) kB$', _read(proc/'meminfo'), re.M))
    total, avail = (int(mem.get(k, 0)) * 1024 for k in ('MemTotal', 'MemAvailable'))
    ram = _memory(total - avail, total) if 'MemAvailable' in mem else None
    cards = []
    for card in (sys/'class/drm').glob('card[0-9]*'):
        if not re.fullmatch(r'card\d+', card.name):
            continue
        def value(name):
            raw = _read(card/'device'/name)
            return int(raw) if raw.isdigit() and len(raw) < 20 else None
        gpu = _memory(value('mem_info_vram_used'), value('mem_info_vram_total'))
        if gpu:
            busy = value('gpu_busy_percent')
            if busy is not None and busy <= 100:
                gpu['busy'] = busy
            cards.append(gpu)
    # The discrete GPU is normally the largest. Prefer the actual device
    # reported by the running engine when it provides memory counters.
    return {'ram': ram, 'gpu': max(cards, key=lambda g: g['total'], default=None)}


def _process(proc=Path('/proc'), sys=Path('/sys')):
    """Oldest process in this user's fixed engine unit. Never read argv or env."""
    uid = os.getuid()
    group = sys/f'fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/local-ai-engine.service'
    try:
        uptime = float(_read(proc/'uptime').split()[0])
        ticks = os.sysconf('SC_CLK_TCK')
    except (ValueError, IndexError, OSError):
        return None
    oldest = None
    for pid in _read(group/'cgroup.procs').split()[:64]:
        if not pid.isdigit():
            continue
        try:
            base = proc/pid
            if base.stat().st_uid != uid:
                continue
            fields = _read(base/'stat').rsplit(')', 1)[1].split()
            age = int(uptime - int(fields[19])/ticks)
            rss = int(fields[21]) * os.sysconf('SC_PAGE_SIZE')
            if 0 <= age <= uptime and rss >= 0 and (oldest is None or age > oldest['uptime']):
                oldest = {'pid': int(pid), 'uptime': age, 'rss': rss}
        except (ValueError, IndexError, OSError):
            continue
    # Strata can launch a separate inference worker. The unit measurement
    # includes all processes and charged page cache, unlike one process's RSS.
    current = _read(group/'memory.current')
    if oldest and current.isdigit() and len(current) < 16:
        oldest['serviceMemory'] = int(current)
    return oldest


def _get(path, *, prometheus=False):
    # features pins the listener to this UID and loopback. The paths here
    # are constants, and are relative to the engine's /v1/ prefix.
    try:
        with features.engine_request(path, timeout=1.2) as response:
            if response.status_code != 200 or len(response.content) > 2**20:
                return {}
            if prometheus:
                return response.text
            raw = response.json()
            if path == '../slots':
                if not isinstance(raw, list):
                    return {}
                # Discard request parameters, text, media, identifiers and token IDs.
                for slot in raw[:8]:
                    if _mapping(slot).get('is_processing') is True:
                        token = slot.get('next_token')
                        if isinstance(token, list):
                            token = token[0] if len(token) == 1 else {}
                        result = {'live': True, 'output': _count(_mapping(token).get('n_decoded'))}
                        # In b11157 n_prompt_tokens grows during decoding. Count
                        # only the processed and reused prompt prefixes, never
                        # add the generated tokens a second time.
                        fresh = _count(slot.get('n_prompt_tokens_processed'))
                        cached = _count(slot.get('n_prompt_tokens_cache'))
                        if (fresh is not None and cached is not None and
                                result['output'] and 0 < fresh + cached < 2**53):
                            result['input'] = fresh + cached
                        return result
                return {}
            return _mapping(raw)
    except (features.requests.RequestException, OSError, ValueError, RecursionError):
        return {}


def _strata(data, result):
    live = _mapping(data.get('live'))
    hardware = _mapping(data.get('hardware'))
    gpu = _memory(hardware.get('gpu_mem_used'), hardware.get('gpu_mem_total'))
    if gpu:
        busy = _number(hardware.get('gpu_util'))
        if busy is not None and busy <= 100:
            gpu['busy'] = busy
        result['gpu'] = gpu
    if not result['ram']:
        result['ram'] = _memory(hardware.get('ram_used'), hardware.get('ram_total'))
    if live.get('state') in ('unloaded', 'sleeping'):
        result['loaded'] = False
    if live.get('state') in ('running', 'busy', 'generating', 'prefill', 'decoding', 'processing') or (
            live.get('state') not in ('idle', 'unloaded', 'sleeping') and
            _number(live.get('elapsed_s')) is not None and _count(live.get('prompt_tokens')) is not None):
        result['request'] = {
            'live': True, 'input': _count(live.get('prompt_total')) or _count(live.get('prompt_tokens')),
            'output': _count(live.get('generated')), 'seconds': _number(live.get('elapsed_s')),
            'speed': _number(live.get('tok_s')) or _number(live.get('tok_s_mean'))}
        return
    rows = data.get('requests')
    if isinstance(rows, list) and rows:
        last = max((_mapping(r) for r in rows), key=lambda r: _number(r.get('time')) or 0)
        if _count(last.get('prompt_tokens')) is not None or _count(last.get('output_tokens')) is not None:
            result['request'] = {
                'live': False, 'input': _count(last.get('prompt_tokens')),
                'output': _count(last.get('output_tokens')), 'seconds': _number(last.get('duration_s')),
                'speed': _number(last.get('decode_tok_s'))}


def _llama(result):
    props = _get('../props')
    settings = _mapping(props.get('default_generation_settings'))
    context = _count(settings.get('n_ctx'))
    if context:
        result.update(context=context, configured=False)
    if type(props.get('is_sleeping')) is bool:
        result['loaded'] = not props['is_sleeping']
    if result['loaded'] is False:
        return
    current = _get('../slots')
    if current.get('live') and current.get('output') is not None:
        result['request'] = current
    metrics = _get('../metrics', prometheus=True)
    if isinstance(metrics, str):
        match = re.search(r'^llamacpp:predicted_tokens_seconds\s+([0-9.eE+\-]+)\s*$', metrics, re.M)
        if match:
            try:
                result['averageSpeed'] = _number(float(match[1]))
            except ValueError:
                pass


def snapshot():
    """Only public model labels and measured counters. Never return engine payloads."""
    try:
        cfg = _mapping(features.config())
    except (OSError, ValueError):
        cfg = {}
    selected = _label(cfg.get('name')) or 'Local model'
    result = dict(_host(), process=_process(), selected=selected, online=False, loaded=None,
                  backend=None, model=None, context=_count(cfg.get('context')), configured=True)
    rows = _get('models').get('data')
    if not isinstance(rows, list) or not rows:
        return result
    models = [r for r in rows if isinstance(r, dict)]
    if not models:
        return result
    def status(row):
        return _mapping(row.get('status')).get('value') or row.get('status')
    entry = next((r for r in models if status(r) == 'loaded'), None)
    if not entry:
        entry = next((r for r in models if r.get('id') == cfg.get('model')), models[0])
    health = _get('../health')
    service = health.get('service') or entry.get('owned_by')
    strata = service == 'strata'
    llama = service in ('llamacpp', 'llama.cpp', 'llama-server') or (
        not strata and ('Vulkan' in selected or entry.get('id') == 'qwen-local'))
    result.update(online=True, model=_label(entry.get('id')),
                  backend='Strata' if strata else 'llama.cpp' if llama else 'Local engine')
    context = (_count(health.get('max_context')) or _count(entry.get('context_length'))
               or _count(entry.get('max_model_len')) or _count(_mapping(entry.get('limit')).get('context')))
    if context:
        result.update(context=context, configured=False)
    if status(entry) == 'loading':
        result['loading'] = True
    if type(health.get('loaded')) is bool:
        result['loaded'] = health['loaded']
    elif status(entry) in ('loaded', 'ready', 'unloaded', 'sleeping', 'loading'):
        result['loaded'] = status(entry) in ('loaded', 'ready')
    if strata:
        _strata(_get('../metrics'), result)
    elif llama:
        _llama(result)
    return result
