"""Read a small Linux hardware summary locally. No commands, arguments or network."""
import itertools
import math
import os
import re
import threading

_MIB = 1024**2
_GIB = 1024**3
_CPU = '/sys/devices/system/cpu'
_PCI = '/sys/bus/pci/devices'
_LIMIT = 2.0
_BUSY = threading.Lock()
_MISSING = 'Unavailable'


def _read(path, cap=4096):
    try:
        with open(path, 'rb') as f:
            raw = f.read(cap + 1)
        if len(raw) <= cap:
            return raw.decode('utf-8', 'replace').strip()
    except OSError:
        pass
    return ''


def _names(path, pattern, cap):
    try:
        with os.scandir(path) as entries:
            return sorted(entry.name for entry in itertools.islice(entries, cap)
                          if re.fullmatch(pattern, entry.name, re.ASCII))
    except OSError:
        return []


def _number(value):
    return int(value) if re.fullmatch(r'[0-9]{1,20}', value) else 0


def _label(raw):
    # The only free-form fields are human-readable model and OS names.
    value = ' '.join(''.join(c if c.isprintable() else ' ' for c in raw).split())[:110]
    if re.search(r'(?i)\b(?:uuid|serial|wwn)\b|\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b'
                 r'|\b(?:\d{1,3}\.){3}\d{1,3}\b|://|\S+@\S+', value):
        return ''
    return re.sub(r'([\\`*\[\]<>|])', r'\\\1', value)


def _size(n):
    if n < _GIB:
        return f'{n / _MIB:g} MiB'
    return f'{n / _GIB:.2f}'.rstrip('0').rstrip('.') + ' GiB'


def _cpu():
    data = _read('/proc/cpuinfo', 2 * _MIB)
    blocks = [dict(re.findall(r'^([^:\n]+?)[ \t]*:[ \t]*([^\n]*)$', block, re.M))
              for block in re.split(r'\n\s*\n', data) if block]
    cpus = [c for c in blocks if 'processor' in c]
    model = next((_label(c[k]) for k in ('model name', 'Hardware', 'Processor')
                  for c in blocks if c.get(k)), '')
    fields = [model] if model else []
    if cpus:
        cores = {(c.get('physical id'), c.get('core id')) for c in cpus}
        core_count = 0
        if all(socket and core for socket, core in cores):
            core_count = len(cores)
        else:
            siblings = {_read(f'{_CPU}/cpu{c["processor"]}/topology/core_cpus_list')
                        for c in cpus[:512] if re.fullmatch(r'[0-9]{1,6}', c['processor'])}
            if siblings and '' not in siblings and len(cpus) <= 512:
                core_count = len(siblings)
        if core_count:
            fields.append('1 core' if core_count == 1 else f'{core_count} cores')
        fields.append('1 online thread' if len(cpus) == 1 else f'{len(cpus)} online threads')
    freq = max((_number(_read(f'{_CPU}/cpufreq/{p}/cpuinfo_max_freq'))
                for p in _names(_CPU + '/cpufreq', r'policy\d+', 512)), default=0)
    if not freq:
        freq = _number(_read(_CPU + '/cpu0/cpufreq/cpuinfo_max_freq'))
    if freq:
        fields.append(f'{freq / 1e6:.3f} GHz max reported by Linux')
    return ' · '.join(fields) or _MISSING


def _memory():
    firmware = _read('/run/udev/data/+dmi:id', 512 * 1024)
    dmi = dict(re.findall(r'^E:MEMORY_(ARRAY_NUM_DEVICES|DEVICE_\d+_(?:SIZE|PRESENT))=(\d+)$',
                          firmware, re.M))
    count = _number(dmi.get('ARRAY_NUM_DEVICES', ''))
    fields = []
    if 0 < count <= 1024:
        sizes = [_number(dmi.get(f'DEVICE_{i}_SIZE', '')) for i in range(count)
                 if dmi.get(f'DEVICE_{i}_PRESENT') != '0']
        if sizes and all(sizes):
            fields.append(f'{_size(sum(sizes))} installed')
    memory = dict(re.findall(r'^(MemTotal|MemAvailable): +([0-9]+) kB$', _read('/proc/meminfo', 65536), re.M))
    for key, desc in (('MemTotal', 'visible to Linux'), ('MemAvailable', 'available now')):
        if key in memory:
            fields.append(f'{_size(_number(memory[key]) * 1024)} {desc}')
    return ' · '.join(fields) or _MISSING


def _drives():
    drives = []
    for name in _names('/sys/class/block', r'(?:sd|hd|vd|xvd)[a-z]+|nvme\d+n\d+|mmcblk\d+|pmem\d+', 512):
        base = f'/sys/class/block/{name}'
        size = 512 * _number(_read(base + '/size'))  # sysfs always counts 512-byte sectors.
        if not size:
            continue
        # SCSI inquiry can truncate the model to 16 bytes or split it
        # between vendor and model. Prefer the decoded udev model only.
        dev = _read(base + '/dev')
        model = ''
        if re.fullmatch(r'[0-9]{1,8}:[0-9]{1,8}', dev):
            entry = _read('/run/udev/data/b' + dev, 65536)
            match = re.search(r'^E:ID_MODEL_ENC=(.*)$', entry, re.M)
            if match:
                model = _label(match[1].replace(r'\x20', ' '))
        model = model or _label(_read(base + '/device/model') or _read(base + '/device/name')) or name
        capacity = f'{size/1e12:.2f} TB' if size >= 10**12 else f'{size/1e9:.1f} GB'
        drives.append(f'{model} · {capacity} ({_size(size)})')
        if len(drives) == 8:
            break
    return drives


def _root():
    try:
        fs = os.statvfs('/')
    except OSError:
        return _MISSING
    unit = fs.f_frsize or fs.f_bsize
    total = fs.f_blocks * unit
    used = (fs.f_blocks - fs.f_bfree) * unit
    avail = max(0, fs.f_bavail) * unit
    if not total or used + avail <= 0:
        return _MISSING
    # Match df. Space reserved for root is excluded from user-available space.
    pct = math.ceil(100 * used / (used + avail))
    return f'{_size(total)} total · {_size(used)} used · {_size(avail)} available · {pct}% used (df)'


def _pci_id(base, field):
    value = _read(base + '/' + field).lower()
    return value[2:] if re.fullmatch(r'0x[0-9a-f]{4}', value) else ''


def _pci_names(database, ids):
    vendor, device, subvendor, subdevice = ids
    if not vendor or not device:
        return '', '', ''
    # A device ID can cover multiple retail models. Prefer only an exact
    # vendor/device *and* subsystem match, never a guess about a variant.
    section = re.search(r'(?m)^' + vendor + r'  ([^\n]+)', database)
    if not section:
        return '', '', ''
    make, model, board = section[1], '', ''
    for line in database[section.end():].splitlines():
        if not line or line.startswith('#'):
            continue
        if not line.startswith('\t'):
            break
        if line.startswith('\t\t'):
            tag = f'\t\t{subvendor} {subdevice}  '
            if model and subvendor and subdevice and line.startswith(tag):
                board = line[len(tag):]
                break
        elif model:
            break
        elif line.startswith(f'\t{device}  '):
            model = line[7:]
    return make, model, board


def _gpus():
    database = _read('/usr/share/misc/pci.ids', 4 * _MIB) or _read('/usr/share/hwdata/pci.ids', 4 * _MIB)
    graphics = []
    for slot in _names(_PCI, r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]', 1024):
        base = _PCI + '/' + slot
        if not _read(base + '/class').startswith('0x03'):
            continue
        ids = [_pci_id(base, field) for field in ('vendor', 'device', 'subsystem_vendor', 'subsystem_device')]
        make, model, board = _pci_names(database, ids)
        if board and not re.fullmatch(r'(?i)(?:device\s+)?[0-9a-f]{4}', board):
            model = board
        else:
            model = _read(base + '/product_name') or model
        label = ' '.join(filter(None, (_label(make), _label(model))))
        if not model and all(ids[:2]):
            label = f'{label or "PCI graphics"} {ids[0]}:{ids[1]}'
        vram = _number(_read(base + '/mem_info_vram_total'))
        memory = _size(vram) + ' VRAM reported' if vram else 'VRAM unavailable'
        graphics.append(f'{label or _MISSING} · {memory}')
        if len(graphics) == 8:
            break
    return graphics


def _system():
    release = _read('/etc/os-release', 65536) or _read('/usr/lib/os-release', 65536)
    name = re.search(r'^PRETTY_NAME=(.*)$', release, re.M)
    os_name = _label(name[1].strip('"\'')) if name else ''
    kernel = _label(_read('/proc/sys/kernel/osrelease'))
    return ' · '.join(filter(None, (os_name, 'Linux ' + kernel if kernel else ''))) or _MISSING


def _collect():
    board = ' '.join(filter(None, (_label(_read('/sys/class/dmi/id/' + key))
                                   for key in ('board_vendor', 'board_name'))))
    lines = ['**This computer**', '', f'- **CPU**  {_cpu()}', f'- **Memory**  {_memory()}']
    lines.extend(f'- **GPU**  {g}' for g in _gpus() or [_MISSING])
    lines.extend(f'- **Whole drive**  {d}' for d in _drives() or [_MISSING])
    lines.extend((f'- **Root filesystem `/`**  {_root()}', f'- **Motherboard**  {board or _MISSING}',
                  f'- **System**  {_system()}'))
    return '\n'.join(lines)[:4608]


def snapshot() -> str:
    """Return bounded Markdown, even if a kernel driver stalls during a sysfs read."""
    fallback = 'The hardware overview is temporarily unavailable.'
    if not _BUSY.acquire(blocking=False):
        return fallback
    result = []
    def collect():
        try:
            result.append(_collect())
        except (OSError, ValueError, OverflowError):
            pass
        finally:
            _BUSY.release()
    worker = threading.Thread(target=collect, name='hardware-overview', daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _BUSY.release()
        return fallback
    worker.join(_LIMIT)
    return result[0] if result else fallback
