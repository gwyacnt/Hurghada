"""Offline fixtures for the unprivileged hardware overview."""
from contextlib import contextmanager
import io
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import host_specs as host


class PublicFields(io.BytesIO):
    def read(self, size=-1):
        offset = self.tell()
        if (offset, size) not in ((2, 1), (521, 30), (640, 64), (704, 64), (768, 64), (832, 64)):
            raise AssertionError('Unexpected SPD field')
        return super().read(size)


def spd(part, ps, flags=1):
    import binascii
    data = bytearray(1024)
    data[2] = 0x12
    data[517:521] = b'hide'
    data[521:551] = part.encode('ascii').ljust(30)
    data[640:644] = bytes([12, 74, 48, flags])
    data[704] = 48
    data[709:711] = ps.to_bytes(2, 'little')
    for pos in (640, 704):
        checksum = binascii.crc_hqx(data[pos:pos+62], 0)
        data[pos+62:pos+64] = checksum.to_bytes(2, 'little')
    return data


@contextmanager
def fixtures(files, directories=None, filesystem=None):
    """Only allow explicit fixture paths. Never consult real hardware."""
    accesses = []

    def read(path, mode, buffering=-1):
        if mode != 'rb' or not path.startswith(('/sys/', '/proc/', '/run/udev/data/', '/etc/', '/usr/')):
            raise AssertionError((path, mode))
        accesses.append(path)
        if path not in files:
            raise FileNotFoundError
        if path.endswith('/eeprom'):
            if buffering != 0:
                raise AssertionError('Use unbuffered access for individual SPD fields.')
            return PublicFields(files[path])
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

    def test_memory_module_attributes_and_firmware_are_allowlisted(self):
        files = {
            '/run/udev/data/+dmi:id': '\n'.join('E:MEMORY_' + field for field in (
                'ARRAY_NUM_DEVICES=2', 'ARRAY_MAX_CAPACITY=68719476736',
                'DEVICE_0_SIZE=17179869184', 'DEVICE_0_PRESENT=1', 'DEVICE_0_TYPE=DDR-4',
                'DEVICE_0_FORM_FACTOR=SO-DIMM', 'DEVICE_0_PART_NUMBER=DEMO-KIT-3200',
                'DEVICE_0_LOCATOR=Bank 1', 'DEVICE_0_TYPE_DETAIL=Synchronous Unbuffered (Unregistered)',
                'DEVICE_0_RANK=2', 'DEVICE_0_MANUFACTURER=Fixture Corp',
                'DEVICE_0_CONFIGURED_SPEED_MTS=2666', 'DEVICE_0_SPEED_MTS=2933',
                'DEVICE_0_ASSET_TAG=private-marker', 'DEVICE_0_SERIAL_NUMBER=private-marker',
                'DEVICE_0_FIRMWARE_VERSION=private-marker', 'DEVICE_1_PRESENT=0')),
            host._DMI+'board_name': 'Sample board',
            host._DMI+'board_vendor': 'Fixture vendor',
            host._DMI+'board_version': '2.1', host._DMI+'bios_date': '03/25/2024',
            host._DMI+'bios_vendor': 'Firmware vendor', host._DMI+'bios_version': '7.3',
            host._DMI+'product_uuid': 'private-marker', host._DMI+'board_serial': 'private-marker',
        }
        with fixtures(files) as seen:
            inv = host.memory_inventory()
            text = host.snapshot()
        self.assertEqual((inv['slot_count'], inv['populated_count']), (2, 1))
        self.assertEqual(inv['installed_bytes'], 16 * host._GIB)
        self.assertEqual(inv['firmware_max_bytes'], 64 * host._GIB)
        self.assertEqual(inv['board_vendor'], 'Fixture vendor')
        self.assertEqual(inv['board_revision'], '2.1')
        self.assertEqual(inv['bios_date'], '2024-03-25')
        self.assertEqual(inv['bios_version'], '7.3')
        self.assertEqual(inv['modules'], [dict(slot='Bank 1', size_bytes=16 * host._GIB,
            memory_type='DDR4', form_factor='SODIMM', buffered=False, rank=2,
            manufacturer='Fixture Corp', part_number='DEMO-KIT-3200',
            configured_mts=2666, firmware_speed_mts=2933)])
        self.assertIn('2666 MT/s configured', text)
        self.assertIn('2933 MT/s SMBIOS device speed', text)
        self.assertNotIn('3200 MT/s', text)
        self.assertNotIn('private-marker', text + repr(inv))
        self.assertFalse(any('serial' in path or 'uuid' in path or 'eeprom' in path for path in seen))

    def test_unknown_occupancy_and_placeholders_are_not_filled_in(self):
        files = {'/run/udev/data/+dmi:id': 'E:MEMORY_ARRAY_NUM_DEVICES=2\n'
                 'E:MEMORY_DEVICE_0_PRESENT=1\nE:MEMORY_DEVICE_0_MANUFACTURER=Unknown\n'
                 'E:MEMORY_DEVICE_0_TYPE=DDR5\nE:MEMORY_DEVICE_0_FORM_FACTOR=UDIMM\n'
                 'E:MEMORY_DEVICE_0_PART_NUMBER=SN: private-marker\n'
                 'E:MEMORY_DEVICE_0_CONFIGURED_SPEED_MTS=65535\n'
                 'E:MEMORY_DEVICE_0_SPEED_MTS=5600',
                 host._DMI+'bios_date': '02/31/2024',
                 host._DMI+'board_version': 'To be filled by O.E.M.'}
        with fixtures(files):
            inv = host.memory_inventory()
        self.assertIsNone(inv['populated_count'])
        self.assertIsNone(inv['installed_bytes'])
        self.assertIsNone(inv['board_revision'])
        self.assertIsNone(inv['bios_date'])
        m = inv['modules'][0]
        self.assertEqual((m['memory_type'], m['form_factor'], m['buffered']), ('DDR5', 'DIMM', False))
        self.assertIsNone(m['configured_mts'])
        self.assertEqual(m['firmware_speed_mts'], 5600)
        self.assertIsNone(m['manufacturer'])
        self.assertIsNone(m['part_number'])
        self.assertIsNone(m['size_bytes'])
        self.assertNotIn('private-marker', repr(inv))

    def test_validated_spd_profile_is_separate_from_configured_speed(self):
        dev = host._SPD + '/1-0051/eeprom'
        files = {'/run/udev/data/+dmi:id': 'E:MEMORY_ARRAY_NUM_DEVICES=2\n' + '\n'.join(
            f'E:MEMORY_DEVICE_{i}_{field}' for i in range(2) for field in
            ('SIZE=8589934592', 'TYPE=DDR5', 'FORM_FACTOR=DIMM', 'PART_NUMBER=KIT-SAMPLE',
             'CONFIGURED_SPEED_MTS=4800')), dev: spd('KIT-SAMPLE', 333)}
        with fixtures(files, {host._SPD: ['1-0051', '1-0052', '2-0065', '../bad']}) as seen:
            inv = host.memory_inventory()
            text = host.snapshot()
            self.assertEqual(inv['spd_profiles'], [dict(part_number='KIT-SAMPLE', kind='XMP 3.0',
                profile=1, cycle_ps=333, approx_mts=6000)])
            self.assertEqual([m['configured_mts'] for m in inv['modules']], [4800, 4800])
            self.assertEqual(text.count('about 6000 MT/s'), 1)
            self.assertNotIn('hide', text + repr(inv))
            self.assertNotIn('slot', inv['spd_profiles'][0])
            self.assertFalse(any('0065' in path or '..' in path for path in seen))
            files[dev][710] ^= 1
            self.assertEqual(host.memory_inventory()['spd_profiles'], [])
            files[dev] = spd('OTHER-KIT', 333)
            self.assertEqual(host.memory_inventory()['spd_profiles'], [])
            files[dev] = spd('KIT-SAMPLE', 333, flags=0)
            self.assertEqual(host.memory_inventory()['spd_profiles'], [])
            files[dev] = spd('KIT-SAMPLE', 333)
            files[dev][641] ^= 1
            self.assertEqual(host.memory_inventory()['spd_profiles'], [])

    def test_unavailable_inventory_and_slow_worker_return_unknowns(self):
        with fixtures({}):
            self.assertEqual(host.memory_inventory(), host._empty_inventory())
        lock = threading.Lock()
        with lock, patch.object(host, '_BUSY', lock):
            self.assertEqual(host.memory_inventory(), host._empty_inventory())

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
