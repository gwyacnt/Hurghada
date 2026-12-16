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


_SPD = '/sys/bus/i2c/drivers/spd5118'
_DMI = '/sys/class/dmi/id/'
_DEVICE = re.compile(
    r'^E:MEMORY_DEVICE_(\d{1,3})_(SIZE|PRESENT|TYPE|FORM_FACTOR|LOCATOR|TYPE_DETAIL|'
    r'MANUFACTURER|PART_NUMBER|CONFIGURED_SPEED_MTS|SPEED_MTS|RANK)=([^\r\n]{1,160})$', re.M)


def _firmware_label(raw):
    value = ' '.join(raw.split())
    if (not value or len(value) > 85 or not _label(value)
            or re.fullmatch(r'(?i)unknown|none|empty|default string|not (?:available|specified|provided)|'
                            r'n/?a|other|undefined|to be filled by o[.]?e[.]?m[.]?|no module installed|0+', value)
            or not re.fullmatch(r'[\w .,+/()#:\-]+', value)
            or re.search(r'(?i)\b(?:s/n|sn|serial|asset|uuid|wwn)\b|(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', value)):
        return None
    return value


def _bios_date(raw):
    import datetime
    fields = re.fullmatch(r'(\d\d?)/(\d\d?)/(\d{4})', raw)
    try:
        if fields:
            month, day, year = map(int, fields.groups())
            return datetime.date(year, month, day).isoformat()
        return datetime.date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


def _spd_profiles(parts):
    """Read only fixed DDR5 type, part and factory XMP fields. No slot inference."""
    import binascii
    profiles = []
    if not parts:
        return profiles

    def valid(block):
        return len(block) == 64 and binascii.crc_hqx(block[:62], 0) == int.from_bytes(block[62:], 'little')

    for device in _names(_SPD, r'\d{1,6}-005[0-7]', 32)[:8]:
        try:
            # Unbuffered reads skip the module serial field at bytes 517–520.
            with open(f'{_SPD}/{device}/eeprom', 'rb', buffering=0) as chip:
                chip.seek(2)
                if chip.read(1) != b'\x12':
                    continue
                chip.seek(521)
                part = chip.read(30).strip(b' \0').decode('ascii')
                if part not in parts:
                    continue
                chip.seek(640)
                header = chip.read(64)
                if not valid(header) or header[:3] != b'\x0c\x4a\x30':
                    continue
                for index in range(3):
                    if not header[3] & (1 << index):
                        continue
                    chip.seek(704 + 64 * index)
                    profile = chip.read(64)
                    if not valid(profile) or profile[0] != 0x30:
                        continue
                    ps = int.from_bytes(profile[5:7], 'little')
                    if 100 <= ps <= 1000:
                        # Two transfers per cycle. The SPD cycle period is rounded to whole ps.
                        profiles.append(dict(part_number=part, kind='XMP 3.0', profile=index+1,
                                             cycle_ps=ps, approx_mts=100 * round(20000 / ps)))
        except (OSError, UnicodeError):
            continue
    return profiles


def _empty_inventory():
    return dict(board=None, board_vendor=None, board_revision=None, bios_vendor=None,
                bios_version=None, bios_date=None, slot_count=None, populated_count=None,
                installed_bytes=None, firmware_max_bytes=None, modules=[], spd_profiles=[])


def _inventory():
    result = _empty_inventory()
    for field, attr in (('board', 'board_name'), ('board_vendor', 'board_vendor'),
                        ('board_revision', 'board_version'), ('bios_vendor', 'bios_vendor'),
                        ('bios_version', 'bios_version')):
        result[field] = _firmware_label(_read(_DMI + attr))
    result['bios_date'] = _bios_date(_read(_DMI + 'bios_date'))
    # systemd's udev DMI cache already exposes these SMBIOS values to desktop users.
    raw = _read('/run/udev/data/+dmi:id', 512 * 1024)
    array = dict(re.findall(r'^E:MEMORY_ARRAY_(NUM_DEVICES|MAX_CAPACITY)=(\d{1,20})$', raw, re.M))
    count = _number(array.get('NUM_DEVICES', ''))
    maximum = _number(array.get('MAX_CAPACITY', ''))
    if _MIB <= maximum <= 2**60:
        result['firmware_max_bytes'] = maximum
    devices = {}
    for index, key, value in _DEVICE.findall(raw):
        devices.setdefault(int(index), {})[key] = value.strip()
    if 0 < count <= 512 and all(i < count for i in devices):
        result['slot_count'] = count
    modules = result['modules']
    empty = 0
    for i, d in sorted(devices.items()):
        size = _number(d.get('SIZE', ''))
        if d.get('PRESENT') == '0' and not size:
            empty += 1
            continue
        if d.get('PRESENT') == '0' or not (size or d.get('PRESENT') == '1'):
            continue
        memory_type = d.get('TYPE', '').upper().replace(' ', '').replace('-', '')
        form = d.get('FORM_FACTOR', '').upper().replace(' ', '').replace('-', '')
        detail = d.get('TYPE_DETAIL', '').lower()
        buffered = None
        if 'unbuffered' in detail or 'unregistered' in detail or form == 'UDIMM':
            buffered = False
        elif 'registered' in detail or 'buffered' in detail or form in ('RDIMM', 'LRDIMM'):
            buffered = True
        if form in ('UDIMM', 'RDIMM', 'LRDIMM'):
            form = 'DIMM'
        rank = _number(d.get('RANK', ''))
        configured = _number(d.get('CONFIGURED_SPEED_MTS', ''))
        speed = _number(d.get('SPEED_MTS', ''))
        modules.append(dict(slot=_firmware_label(d.get('LOCATOR', '')),
                            size_bytes=size if _MIB <= size <= 2**60 else None,
                            memory_type=memory_type if re.fullmatch(r'(?:LP)?DDR[2-6]X?', memory_type) else None,
                            form_factor=form if form in ('DIMM', 'SODIMM', 'CAMM', 'CAMM2', 'BGA') else None,
                            buffered=buffered, rank=rank if 1 <= rank <= 16 else None,
                            manufacturer=_firmware_label(d.get('MANUFACTURER', '')),
                            part_number=_firmware_label(d.get('PART_NUMBER', '')),
                            configured_mts=configured if 100 <= configured <= 50000 else None,
                            firmware_speed_mts=speed if 100 <= speed <= 50000 else None))
    if result['slot_count'] == len(modules) + empty:
        result['populated_count'] = len(modules)
        if modules and all(m['size_bytes'] for m in modules):
            result['installed_bytes'] = sum(m['size_bytes'] for m in modules)
    result['spd_profiles'] = _spd_profiles({m['part_number'] for m in modules
                                           if m['memory_type'] == 'DDR5' and m['part_number']})
    return result


def _memory(inventory=None):
    if inventory is None:
        inventory = _inventory()
    fields = []
    if inventory['installed_bytes']:
        fields.append(f"{_size(inventory['installed_bytes'])} installed")
    memory = dict(re.findall(r'^(MemTotal|MemAvailable): +([0-9]+) kB$', _read('/proc/meminfo', 65536), re.M))
    for key, desc in (('MemTotal', 'visible to Linux'), ('MemAvailable', 'available now')):
        if key in memory:
            fields.append(f'{_size(_number(memory[key]) * 1024)} {desc}')
    return ' · '.join(fields) or _MISSING


def _memory_lines(inv):
    count, used = inv['slot_count'], inv['populated_count']
    info = []
    if count:
        info.append(f'{used} of {count} positions populated' if used is not None else f'{count} positions, occupancy unknown')
    if inv['firmware_max_bytes']:
        info.append(_size(inv['firmware_max_bytes']) + ' reported array maximum')
    if info:
        yield '- **Memory firmware**  ' + ' · '.join(info)
    for m in inv['modules'][:8]:
        shape = ' '.join(s for s in (m['memory_type'], {True: 'buffered', False: 'unbuffered'}.get(m['buffered']),
                                     m['form_factor']) if s)
        fields = [m['slot'], _size(m['size_bytes']) if m['size_bytes'] else None, shape,
                  m['manufacturer'], m['part_number'] or 'part number unknown']
        if m['configured_mts']:
            fields.append(f"{m['configured_mts']} MT/s configured")
        if m['firmware_speed_mts']:
            fields.append(f"{m['firmware_speed_mts']} MT/s SMBIOS device speed")
        if m['rank']:
            fields.append(f"{m['rank']} rank" + ('s' if m['rank'] > 1 else ''))
        yield '- **Memory module**  ' + ' · '.join(filter(None, fields))
    if inv['spd_profiles']:
        for p in inv['spd_profiles'][:6]:
            yield (f"- **Stored memory profile**  {p['part_number']} · {p['kind']} #{p['profile']} · "
                   f"about {p['approx_mts']} MT/s · activation and slot unknown")
    elif inv['modules']:
        yield '- **Stored memory profile**  Unverified. Configured speed comes from firmware.'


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
    inv = _inventory()
    board = ' '.join(filter(None, (inv['board_vendor'], inv['board'])))
    if board and inv['board_revision']:
        board += ' · revision ' + inv['board_revision']
    bios = ' · '.join(filter(None, (inv['bios_vendor'], inv['bios_version'], inv['bios_date'])))
    lines = ['**This computer**', '', f'- **CPU**  {_cpu()}', f'- **Memory**  {_memory(inv)}']
    lines.extend(_memory_lines(inv))
    lines.extend((f'- **Motherboard**  {board or _MISSING}', f'- **BIOS**  {bios or _MISSING}'))
    lines.extend(f'- **GPU**  {g}' for g in _gpus() or [_MISSING])
    lines.extend(f'- **Whole drive**  {d}' for d in _drives() or [_MISSING])
    lines.extend((f'- **Root filesystem `/`**  {_root()}', f'- **System**  {_system()}'))
    return '\n'.join(lines)[:4608]


def _bounded(reader, fallback):
    if not _BUSY.acquire(blocking=False):
        return fallback
    result = []
    def collect():
        try:
            result.append(reader())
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


def snapshot() -> str:
    """Return bounded Markdown, even if a kernel driver stalls during a sysfs read."""
    return _bounded(_collect, 'The hardware overview is temporarily unavailable.')


def memory_inventory() -> dict:
    """Return a local, allowlisted firmware inventory. None denotes unavailable evidence."""
    return _bounded(_inventory, _empty_inventory())
