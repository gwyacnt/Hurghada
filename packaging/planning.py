"""Plan model and storage choices on the supported AMD workstation."""
import os
from pathlib import Path
import re
import shutil
import time


def available(path):
    parent = next(p for p in (path, *path.parents) if p.exists())
    return shutil.disk_usage(parent).free / 1e9


def volumes(required, mountinfo=Path('/proc/self/mountinfo')):
    """Offer only writable local Linux filesystems with private permissions support."""
    paths = {Path.home() / '.local/share/qwen-desk-kit'}
    for line in mountinfo.read_text().splitlines():
        details, _, fs = line.partition(' - ')
        fields = details.split()
        if len(fields) < 6 or not fs.startswith(('ext4 ', 'xfs ', 'btrfs ', 'f2fs ', 'zfs ')):
            continue
        if set(fields[5].split(',')) & {'ro', 'noexec'}:
            continue
        mount = Path(fields[4])
        if not re.fullmatch(r"/[A-Za-z0-9._/-]+", str(mount)):
            continue
        paths.add(mount / ('Hurghada-' + str(os.getuid())))
    choices = []
    for path in paths:
        try:
            if path.exists() or path.is_symlink() or not path.is_absolute():
                continue
            parent = next(p for p in path.parents if p.exists())
            disk = available(parent)
            if (disk >= required and parent.is_dir() and os.access(parent, os.W_OK | os.X_OK)
                    and not os.statvfs(parent).f_flag & (os.ST_NOEXEC | os.ST_RDONLY)):
                choices.append((disk, path))
        except OSError:
            continue
    return sorted(choices, reverse=True)


def profile(ram, vram):
    if ram >= 28 and vram >= 15:
        return 'full'
    return 'chat'


def guide(args, hardware, existing):
    if not isinstance(hardware, tuple):
        return
    ram, vram = hardware
    choice = profile(ram, vram)
    print(f'Recommended profile for {ram:.1f} GiB RAM and {vram:.1f} GiB VRAM is {choice}.')
    if existing or args.model:
        return
    if args.wizard:
        print('full = complete desktop, chat = Qwen4 and voice.')
        choice = input(f'Choose a profile [{choice}] ').strip().lower() or choice
        if choice not in ('full', 'chat'):
            raise SystemExit('Unknown setup profile.')
    elif choice != 'full':
        print('Using a smaller model set for this system. Use --wizard to override.')
    if choice != 'full':
        args.model = 'qwen4'
        args.skip_gemma = args.skip_video = args.skip_images = True


def choose(root, required, wizard):
    free = available(root)
    if not wizard and free >= required:
        return root
    choices = [(disk, path) for disk, path in volumes(required) if path != root]
    if free >= required:
        choices.insert(0, (free, root))
    for number, (disk, path) in enumerate(choices, 1):
        print(f'{number}. --prefix {path} ({disk:.1f} GB free)')
    if wizard and choices:
        n = input('Choose a storage location [1] ').strip() or '1'
        if not n.isdecimal() or not 1 <= int(n) <= len(choices):
            raise SystemExit('Unknown storage location.')
        return choices[int(n)-1][1].resolve()
    return root


class Progress:
    """Rough overall ETA from completed model groups, in addition to curl's per-file ETA."""
    def __init__(self, total):
        self.total, self.done = total, 0
        self.start = time.monotonic()

    def step(self, label, completed=0):
        self.done += completed
        elapsed = time.monotonic() - self.start
        eta = 'estimating remaining time'
        if self.done and elapsed > 1:
            estimate = elapsed * max(0, self.total-self.done) / self.done
            eta = f'about {max(1, round(estimate/60))} min left'
        print(f'\n[{min(99, int(self.done*100/self.total))}% · {eta}] {label}', flush=True)
