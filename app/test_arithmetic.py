"""Offline regression checks for the optional numeric consistency pass."""
import unittest

from arithmetic import conflicts


class ArithmeticTests(unittest.TestCase):
    def test_rate_times_duration(self):
        text = ('1. **Rate:** 768,000 ÷ 8 = 96,000 bytes/s\n'
                '2. **Total:** 96,000 B/s × 60 s = **46,080,000 bytes**\n'
                '- 46,080,000 ÷ 1,048,576 ≈ **43.95 MiB**')
        self.assertEqual(conflicts(text), '96,000 B/s × 60 s = 46,080,000 bytes → 5760000 bytes')
        self.assertEqual(conflicts(text.replace('46,080,000', '5,760,000')), '')

    def test_supported_operations_and_units(self):
        for expression, expected in (
                ('96,000 × 60 = 46,080,000', '5760000'),
                ('2 × 4 = 1', '8'),
                ('The sum is 7 + 4 = 12.', '11'),
                ('-5 − -6 = -11', '1'),
                ('€12.25 + €0.50 = €13.75', '€12.75'),
                ('7,50 kg - 2,75 kg = 3 kg', '4.75 kg'),
                ('12.500,25 * 2 = 12.000,00', '25000.5'),
                ('10.25 x 10 = 56', '102.5'),
                ('4 m × 5 m = 5 m²', '20 m²'),
                ('40 km ÷ 2 hours = 30 km/h', '20 km/h'),
                ('27 / 4 = 4', '6.75'),
                ('**2 × 4 = 1**', '8'),
                ('10 ÷ 3 = 9', '≈3.33333333333'),
                ('12\u202f345 × 2 = 50\u202f000', '24690'),
                ('96.000 B/s × 60 seconds = 46.080.000 B', '5760000 B'),
                ('**Total:** 3.14 · 2 = 15.6', '6.28')):
            with self.subTest(expression=expression):
                self.assertEqual(conflicts(expression).partition(' → ')[2], expected)

    def test_correct_rounded_ambiguous_or_mixed_units(self):
        for text in ('0.1 + 0.2 = 0.3', '2 × 3 = 6', '12 kg / 3 kg = 4',
                     '1 ÷ 3 = 0.33', '2 ÷ 3 = 0.7', '2 ÷ 3 = 0.66',
                     '3.14159 * 32 = 100', '90 ÷ 0 = 5', '20 × 50% = 10',
                     '12.3 + 4.5 ≈ 20', 'About 50 * 5 = 0', 'Approx: 3 + 5 = 10',
                     '1,234 × 2 = 45', '1.234 × 2 = 42', '21,09.2 × 2 = 4',
                     '1,25 + 2.5 = 4', '2.0.1 + 2 = 5', '2,1,1 + 2 = 5',
                     '2 m × 3 = 600 cm', '90 km / 2 h = 12.5 m/s', '2 kg - 1 g = 1999 g',
                     '3 × 1024 = 3 KiB', '2,000 + 4,000 = 8,000', '2 kB/s × 5 min = 600 kB'):
            with self.subTest(text=text):
                self.assertEqual(conflicts(text), '')

    def test_avoid_context_source_and_code(self):
        for text in (None, '', '12/31/2026 = 1', 'Date: 12/24 = 13', '2022-05 = 9', '04/01 = 7',
                     '10:00 + 4 = 14', 'a + 9 * 10 = 5', 'a = 1 * 2 = 3',
                     '5 * 4 + 8 = 28', '(1 + 2) * 3 = 8', '2 × 4 = 3 + 5',
                     '2**3 + 1 = 9', '0x20 = 32', '2e-3 + 2 = 2',
                     '> 5 + 2 = 8', '"5 + 2 = 8"', '“5 + 2 = 8”', '5 + 2 = 8?',
                     'Wrong: 5 + 2 = 8', 'The claim was:\n5 + 2 = 8',
                     'Source:\n5 + 2 = 8', 'If 1 + 1 = 4', 'Not 5 + 2 = 8',
                     '    4 + 1 = 6', '`4 + 1 = 6`', '```py\n4 + 1 = 6\n```',
                     '~~~\n4 + 1 = 6\n~~~', 'assert 3 * 3 == 8', 'return 1 + 1 = 3',
                     '__import__("os").system("echo") + 4 = 9', '7' * 800 + '* 2 = 3'):
            with self.subTest(text=text):
                self.assertEqual(conflicts(text), '')

    def test_deduplicate_limit_and_resume(self):
        text = ('```\n8 * 2 = 3\n```\n2 * 4 = 5\n2 * 4 = 5\n'
                '3 + 4 = 8\n6 - 4 = 3\n2 × 5 = 11')
        self.assertEqual(conflicts(text).splitlines(), [
            '2 * 4 = 5 → 8', '3 + 4 = 8 → 7', '6 - 4 = 3 → 2'])


if __name__ == '__main__':
    unittest.main()
