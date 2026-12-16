"""Offline regression tests for manufacturer identity and published memory limits."""
import unittest
from unittest.mock import patch

from product_specs import board_reference


MODEL = 'MAG B650 TOMAHAWK WIFI'
URL = 'https://www.msi.com/Motherboard/MAG-B650-TOMAHAWK-WIFI/Specification'
INVENTORY = {'board_vendor': 'Micro-Star International Co., Ltd.',
             'board': 'MSI ' + MODEL + ' (MS-1234)', 'slot_count': 99,
             'bios_version': 'PRIVATE', 'modules': [{'part_number': 'PRIVATE'}]}
MEMORY = '''4x DDR5, Maximum Memory Capacity 256GB<br>
    DDR5 7600+(OC)/ 4800(JEDEC) MHz<br>
    Max. overclocking frequency:<br>
    1DPC 1R Max speed up to 7600+ MHz<br>
    2DPC 2R Max speed up to 5400+ MHz<br>
    Supports Dual-Channel mode, non-ECC, un-buffered memory, AMD EXPO.'''


def row(contents, label='Memory'):
    return (f'<div class="content__row"><div class="cellTitle">{label}</div>'
            f'<div class="cellContent">{contents}</div></div>')


def page(contents=MEMORY, model=MODEL, canonical=URL):
    return (f'<link rel="canonical" href="{canonical}"><h1>{model}</h1>'
            + row('8x DDR4, Maximum Memory Capacity 64GB', 'Graphics')
            + row(contents))


@patch('product_specs.fetch_html')
class ManufacturerTests(unittest.TestCase):
    def test_scoped_request_and_explicit_limits(self, fetch):
        fetch.return_value = (URL, page())
        result = board_reference(INVENTORY, timeout=3.5)
        fetch.assert_called_once_with(URL, timeout=3.5)
        self.assertEqual((result['generation'], result['max_gb'], result['slots']), (5, 256, 4))
        self.assertEqual((result['url'], result['kind']), (URL, 'page'))
        self.assertIn(MODEL, result['title'])
        for phrase in ('4800 as JEDEC', '7600+ as overclocked', '2 dual-rank DIMMs',
                       '5400+ MHz', 'unbuffered', 'AMD EXPO'):
            self.assertIn(phrase, result['text'])
        self.assertNotIn('PRIVATE', repr(result))

    def test_multiple_public_products(self, fetch):
        other = 'PRO B760M-P DDR4'
        url = URL.replace('MAG-B650-TOMAHAWK-WIFI', 'PRO-B760M-P-DDR4')
        fetch.return_value = (url, page('4 DIMM slots. DDR4. Maximum memory capacity: 128 GB. XMP.', other, url))
        result = board_reference({'board_vendor': 'MSI', 'board': other})
        self.assertEqual((result['slots'], result['generation'], result['max_gb']), (4, 4, 128))
        self.assertIn('XMP', result['text'])

    def test_unknown_or_private_names_never_sent(self, fetch):
        for name in ('', None, 'MS-1234', 'MAG', 'UNKNOWN', 'B650/../redirect',
                     MODEL + ' (serial 123)', MODEL + ' SN123', MODEL + ' Office',
                     MODEL + ' A4BTZ3P9', MODEL + '?x', MODEL + ' 00000000001'):
            self.assertIsNone(board_reference(dict(INVENTORY, board=name)), name)
        for vendor in ('notMSI', None, 'Other', 'msi.com', 'Micro-Star International Co., Ltd. fake'):
            self.assertIsNone(board_reference(dict(INVENTORY, board_vendor=vendor)))
        for timeout in (0, -1, 200, True, None, float('nan')):
            self.assertIsNone(board_reference(INVENTORY, timeout))
        fetch.assert_not_called()

    def test_identity_conflicts(self, fetch):
        for response in ((URL.replace('www.msi.com', 'other.example'), page()),
                         (URL, page(canonical=URL + '?fake')),
                         (URL, page(model=MODEL + ' MAX')),
                         (URL, page() + row('2x DDR5')), (URL, '<h1>' + MODEL + '</h1>')):
            fetch.return_value = response
            self.assertIsNone(board_reference(INVENTORY))

    def test_no_guessing_from_inventory_or_per_slot_limits(self, fetch):
        fetch.return_value = (URL, page('DDR5. Maximum memory capacity 48 GB per DIMM.'
                                        '<script>8x DDR4</script><span hidden>8x DDR5</span>'))
        result = board_reference(INVENTORY)
        self.assertEqual(result['generation'], 5)
        self.assertNotIn('max_gb', result)
        self.assertNotIn('slots', result)
        fetch.return_value = (URL, page('2x DDR5 or 4x DDR5. Maximum Memory Capacity 64GB. '
                                        'Maximum Memory Capacity 128GB.'))
        result = board_reference(INVENTORY)
        self.assertNotIn('max_gb', result)
        self.assertNotIn('slots', result)
        for bad in ('DDR4 or DDR5', 'RAM', ''):
            fetch.return_value = (URL, page(bad))
            self.assertIsNone(board_reference(INVENTORY))

    def test_unavailable(self, fetch):
        fetch.return_value = None
        self.assertIsNone(board_reference(INVENTORY))
        fetch.side_effect = TimeoutError()
        self.assertIsNone(board_reference(INVENTORY))


if __name__ == '__main__':
    unittest.main()
