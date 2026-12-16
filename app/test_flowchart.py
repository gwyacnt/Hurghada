"""Synthetic renderer checks. No browser, data files or model required."""
import unittest
from xml.etree import ElementTree as ET

from flowchart import render_flowchart


class FlowchartTests(unittest.TestCase):
    def svg(self, value):
        out = render_flowchart(value)
        self.assertIsInstance(out, str)
        root = ET.fromstring(out)
        self.assertEqual(root.get('role'), 'img')
        self.assertEqual(root.get('width'), '100%')
        self.assertEqual(root.get('viewBox').split()[:3], ['0', '0', '336'])
        self.assertEqual(root.findtext('{*}desc'), root.get('aria-label'))
        self.assertTrue(root.findtext('{*}title'))
        for el in root.iter():
            self.assertIn(el.tag.split('}')[-1], {'svg','rect','circle','path','text','title','desc'})
            self.assertFalse(any(k.startswith('on') or k in ('style','href','id') for k in el.attrib))
        return root

    def test_horizontal_chain(self):
        value = 'Phone -> Raspberry Pi -> Ethernet adapter -> PC starts'
        root = self.svg(value)
        self.assertEqual(root.get('aria-label'), '1. Phone → 2. Raspberry Pi → 3. Ethernet adapter → 4. PC starts')
        self.assertEqual(len(root.findall('{*}rect')), 4)
        self.assertEqual(len(root.findall('{*}path')), 3)
        self.assertEqual(render_flowchart(value), render_flowchart(value.replace('->', '→')))

    def test_vertical_and_fences_are_equivalent(self):
        expected = render_flowchart('Start → Check → Finish')
        for tag in ('', 'flow', 'FLOWCHART', 'plain', 'plaintext', 'text'):
            for arrow in ('↓', 'v', '▼', '⇩', '->', '→', '│\n↓', '|\nv'):
                with self.subTest(tag=tag, arrow=arrow):
                    value = f'```{tag}\nStart\n{arrow}\nCheck\n{arrow}\nFinish\n```'
                    self.assertEqual(render_flowchart(value), expected)

    def test_wrapped_chains_require_connectors_at_each_line_break(self):
        expected = render_flowchart('Sun → Panel → Inverter → Outlet')
        for value in ('Sun ->\nPanel ->\nInverter ->\nOutlet',
                      'Sun\n→ Panel\n→ Inverter\n→ Outlet',
                      'Sun -> Panel\n→ Inverter ->\nOutlet'):
            self.assertEqual(render_flowchart(value), expected)
        for bad in ('Sun -> Panel\nInverter -> Outlet', 'Sun ->\n-> Panel',
                    'Sun -> Panel\nOptional note\n→ Outlet'):
            self.assertIsNone(render_flowchart(bad))

    def test_quotes_and_ampersands_stay_text(self):
        root = self.svg('A & B → Say "yes" → It\'s ready')
        self.assertEqual(root.get('aria-label'), '1. A & B → 2. Say "yes" → 3. It\'s ready')
        root = self.svg('A → " onload="anything')
        self.assertNotIn('onload',root.attrib)

    def test_wrapping_and_direction(self):
        root = self.svg('A long label with enough words to fill several lines → خطوة ثانية → 終了')
        text = root.findall('{*}text')
        self.assertGreater(len(text), 6)
        self.assertTrue(any(x.get('direction')=='rtl' for x in text))
        total = int(root.get('viewBox').split()[3])
        self.assertTrue(all(0<int(line.get('y'))<total for line in text))
        self.assertIn('enough words', root.get('aria-label'))

    def test_bounds_and_determinism(self):
        value = ' → '.join('Stage '+str(i) for i in range(10))
        self.assertEqual(len(self.svg(value).findall('{*}rect')), 10)
        self.assertEqual(render_flowchart(value),render_flowchart(value))
        self.svg('a'*96+' -> end')
        for bad in (value+' → More','a'*97+' -> end','W'*95+' -> end',' '*1600+'A → B'):
            self.assertIsNone(render_flowchart(bad))

    def test_rejects_prose_and_malformed_chains(self):
        for bad in (None, 42, b'left -> right', '', 'Single label', 'A\nB', 'A\n↓', 'A ->', '-> B',
                    'A -> -> B', 'A ← B', 'A <-> B', 'A --> B', 'A => B', 'A → B ↔ C', 'A → B\nC → D',
                    'A → \n → B', 'A\n|\nB', '```flow\nA -> B', '```\nA → B\n```\nExtra',
                    'Prose\nA → B', 'A → B\nExplanation', 'A \x00 → B', 'A \u202e → B'):
            with self.subTest(bad=bad):
                self.assertIsNone(render_flowchart(bad))

    def test_excludes_markup_plugins_and_resource_references(self):
        for bad in ('A → <script>alert(1)</script>', 'A -> <image href="x"/>', 'A -> <style>x</style>',
                    'A -> javascript:alert(1)', 'A → file:///private', 'A -> https://example.invalid',
                    'A -> data:image/svg+xml,...', 'A[box] -> B', 'graph LR A -> B',
                    'flowchart TD A -> B', '```mermaid\nA -> B\n```', '```html\nA -> B\n```'):
            with self.subTest(bad=bad):
                self.assertIsNone(render_flowchart(bad))


if __name__ == '__main__':
    unittest.main()
