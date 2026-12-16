"""Offline fixtures for the unprivileged hardware overview."""
from contextlib import contextmanager
import io
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import host_specs as host


@contextmanager
def fixtures(files, directories=None, filesystem=None):
    """Only allow explicit fixture paths. Never consult real hardware."""
    accesses = []

    def read(path, mode):
        if mode != 'rb' or not path.startswith(('/sys/', '/proc/', '/run/udev/data/', '/etc/', '/usr/')):
            raise AssertionError((path, mode))
        accesses.append(path)
        if path not in files:
            raise FileNotFoundError
        return io.BytesIO(files[path].encode())

    @contextmanager
    def scan(path):
        accesses.append(path)
        yield iter(SimpleNamespace(name=n) for n in (directories or {}).get(path, []))

    def statvfs(path):
        if path != '/':
            raise AssertionError(path)
        if filesystem is None:
            raise PermissionError
        return filesystem

    with patch('builtins.open', read), patch.object(host.os, 'scandir', scan), \
            patch.object(host.os, 'statvfs', statvfs):
        yield accesses


class HostSpecsTests(unittest.TestCase):
    def test_cpu_uses_unique_socket_core_pairs_and_maximum_policy(self):
        files = {
            '/proc/cpuinfo': '\n\n'.join(
                f'processor : {i}\nmodel name : Test Chip @ 2.00GHz\nphysical id : {i//2}\ncore id : 0'
                for i in range(4)),
            host._CPU + '/cpufreq/policy0/cpuinfo_max_freq': '3000000',
            host._CPU + '/cpufreq/policy2/cpuinfo_max_freq': '3625000',
        }
        with fixtures(files, {host._CPU + '/cpufreq': ['policy0', 'policy2', 'policy../../bad']}) as seen:
            text = host.snapshot()
        for value in ('Test Chip @ 2.00GHz', '2 cores', '4 online threads', '3.625 GHz max'):
            self.assertIn(value, text)
        self.assertFalse(any('..' in path for path in seen))

    def test_topology_fallback_and_no_invented_frequency(self):
        files = {'/proc/cpuinfo': 'processor : 0\nHardware : System Chip\n\nprocessor : 1',
                 host._CPU + '/cpu0/topology/core_cpus_list': '0,1',
                 host._CPU + '/cpu1/topology/core_cpus_list': '0,1'}
        with fixtures(files):
            text = host.snapshot()
        self.assertIn('System Chip', text)
        self.assertIn('1 core', text)
        self.assertNotIn('GHz', text)

    def test_firmware_memory_and_linux_visibility_are_independent(self):
        dmi = '/run/udev/data/+dmi:id'
        files = {
            dmi: 'E:MEMORY_ARRAY_NUM_DEVICES=3\nE:MEMORY_DEVICE_0_SIZE=4294967296\n'
                 'E:MEMORY_DEVICE_1_PRESENT=0\nE:MEMORY_DEVICE_2_SIZE=4294967296\n'
                 'E:MEMORY_DEVICE_0_SERIAL_NUMBER=private-marker',
            '/proc/meminfo': 'MemTotal:  7340032 kB\nMemFree:  3000 kB\nMemAvailable:  204800 kB\n'}
        with fixtures(files):
            text = host.snapshot()
            self.assertIn('8 GiB installed', text)
            self.assertIn('7 GiB visible to Linux', text)
            self.assertIn('200 MiB available now', text)
            self.assertNotIn('private-marker', text)
            files[dmi] = files[dmi].replace('DEVICE_2_SIZE', 'DEVICE_2_UNKNOWN')
            self.assertNotIn('installed', host.snapshot())

    def test_physical_drives_and_root_with_reserved_space(self):
        block = '/sys/class/block'
        dirs = {block: ['sda', 'sda1', 'nvme1n1', 'nvme1n1p2', 'dm-0', 'loop0', 'zram0', 'sr0']}
        files = {
            block + '/sda/size': '1953125000',
            block + '/sda/dev': '8:0',
            block + '/sda/device/model': 'Short',
            '/run/udev/data/b8:0': 'E:ID_MODEL_ENC=Fixture\\x20Drive\\x20Plus\nE:ID_SERIAL=private-marker',
            block + '/nvme1n1/size': '2097152',
            block + '/nvme1n1/device/model': 'Flash Disk',
        }
        fs = SimpleNamespace(f_frsize=host._GIB, f_blocks=100, f_bfree=25, f_bavail=20)
        with fixtures(files, dirs, fs) as seen:
            text = host.snapshot()
        self.assertEqual(text.count('**Whole drive**'), 2)
        self.assertIn('Fixture Drive Plus · 1.00 TB', text)
        self.assertIn('Flash Disk · 1.1 GB (1 GiB)', text)
        self.assertIn('100 GiB total · 75 GiB used · 20 GiB available · 79% used', text)
        self.assertNotIn('private-marker', text)
        self.assertFalse(any('/sda1/' in name or '/nvme1n1p2/' in name for name in seen))

    def test_gpu_variant_requires_an_exact_subsystem_match(self):
        slot = '0000:01:00.0'
        dev = host._PCI + '/' + slot
        ids = '/usr/share/misc/pci.ids'
        files = {
            ids: 'abcd  Test Graphics\n\t1234  Family 90 / 90 Plus\n'
                 '\t\t5678 aaaa  Example 90 Plus\n\t\t5678 bbbb  Example 90 Lite\n'
                 '\t1235  Unrelated\n\t\t5678 cccc  Wrong match\n',
            dev + '/class': '0x030000', dev + '/vendor': '0xabcd', dev + '/device': '0x1234',
            dev + '/subsystem_vendor': '0x5678', dev + '/subsystem_device': '0xaaaa',
            dev + '/mem_info_vram_total': str(3 * host._GIB),
        }
        with fixtures(files, {host._PCI: [slot]}):
            text = host.snapshot()
            self.assertIn('Test Graphics Example 90 Plus · 3 GiB VRAM reported', text)
            files[dev + '/subsystem_device'] = '0xcccc'
            text = host.snapshot()
            self.assertIn('Family 90 / 90 Plus', text)
            self.assertNotIn('Wrong match', text)
            del files[ids]
            del files[dev + '/mem_info_vram_total']
            self.assertIn('PCI graphics abcd:1234 · VRAM unavailable', host.snapshot())

    def test_allowlisted_os_and_board_fields(self):
        files = {'/etc/os-release': 'PRETTY_NAME="Fixture OS"\nHOME_URL=https://private-marker.invalid',
                 '/proc/sys/kernel/osrelease': '1.2.3-example',
                 '/sys/class/dmi/id/board_vendor': 'Maker',
                 '/sys/class/dmi/id/board_name': 'Test Board',
                 '/sys/class/dmi/id/board_serial': 'private-marker',
                 '/proc/sys/kernel/hostname': 'private-marker'}
        with fixtures(files) as seen:
            text = host.snapshot()
        self.assertIn('Maker Test Board', text)
        self.assertIn('Fixture OS · Linux 1.2.3-example', text)
        self.assertNotIn('private-marker', text)
        self.assertFalse(any(s in name for name in seen for s in ('hostname', 'serial', 'uuid', '/net/')))
        for label in ('https://example.invalid', '192.0.2.1', 'user@example.invalid',
                      'a1000000-0000-0000-0000-000000000001'):
            self.assertFalse(host._label(label))
        self.assertNotIn('<img>', host._label('<img>'))

    def test_missing_and_oversized_fields_are_safe(self):
        with fixtures({'/sys/class/dmi/id/board_name': 'oversize' * 5000}):
            text = host.snapshot()
        self.assertNotIn('oversize', text)
        self.assertIn('Unavailable', text)
        self.assertLessEqual(len(text), 4608)

    def test_slow_driver_does_not_block_or_spawn_unbounded_workers(self):
        release = threading.Event()
        busy = threading.Lock()
        with patch.object(host, '_LIMIT', 0.02), patch.object(host, '_BUSY', busy), \
                patch.object(host, '_collect', side_effect=lambda: release.wait(2)) as collect:
            try:
                self.assertIn('temporarily unavailable', host.snapshot())
                self.assertIn('temporarily unavailable', host.snapshot())
                self.assertEqual(collect.call_count, 1)
            finally:
                release.set()
                self.assertTrue(busy.acquire(timeout=1))
                busy.release()


if __name__ == '__main__':
    unittest.main()
