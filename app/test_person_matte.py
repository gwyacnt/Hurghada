"""Geometry and worker-boundary checks. Run under the installed portrait-venv."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


enabled = all(importlib.util.find_spec(key) for key in ('cv2', 'numpy', 'onnxruntime'))
if enabled:
    import numpy as np
    import person_matte as matte


@unittest.skipUnless(enabled, 'requires portrait-venv')
class PersonLayers(unittest.TestCase):
    def setUp(self):
        self.target = np.zeros((288, 512, 3), np.uint8)
        self.photo = np.full((384, 384, 3), 200, np.uint8)
        self.foreground = np.zeros(self.photo.shape[:2], np.float32)
        self.foreground[16:160, 130:250] = 1
        self.foreground[150:, 64:320] = 1
        self.occupied = np.zeros(self.target.shape[:2], np.float32)
        self.occupied[15:140, 92:194] = 1
        self.occupied[135:, :255] = 1
        self.found = self.enterContext(patch.object(matte, 'faces'))
        self.segment = self.enterContext(patch.object(matte, 'segment'))

    def test_auto_aligns_heads_and_avoids_existing_people(self):
        for reflected in (False, True):
            with self.subTest(reflected=reflected):
                occupied = self.occupied[:, ::-1] if reflected else self.occupied
                self.found.side_effect = [[(150, 37, 78, 106)], [(332 if reflected else 108, 40, 72, 99)]]
                self.segment.side_effect = [self.foreground, occupied, self.foreground]
                layer, alpha, meta = matte.make_layer(self.target, self.photo, None)
                self.assertEqual(meta['side'], 'left' if reflected else 'right')
                self.assertEqual(layer.shape, self.target.shape)
                self.assertEqual(alpha.shape, self.target.shape[:2])
                self.assertEqual(alpha.dtype, np.float32)
                self.assertLess(float((alpha * occupied).sum() / alpha.sum()), .05)
                self.assertLess(abs(meta['face'][1] - 40), 5)
                self.assertLess(abs(meta['face'][3] - 99), 5)
                self.assertGreater(float(alpha[-1].sum()), 0)
                color, mask = matte.place_layer(self.photo, None, json.loads(json.dumps(meta)))
                np.testing.assert_array_equal(color, layer)
                np.testing.assert_array_equal(mask, alpha)

    def test_side_and_soft_edges(self):
        self.found.side_effect = [[(150, 37, 78, 106)], []]
        self.photo[self.foreground < .5] = 10
        self.segment.side_effect = [self.foreground, self.occupied*0]
        layer, alpha, meta = matte.make_layer(self.target, self.photo, None, 'left')
        self.assertEqual(meta['side'], 'left')
        edges = (alpha > .01) & (alpha < .99)
        self.assertTrue(edges.any())
        self.assertTrue((layer[edges] == 200).all())

    def test_ambiguous_blank_or_obscured_subject_fails(self):
        for faces in ([], [(0, 0, 100, 100), (155, 0, 100, 120)]):
            self.found.return_value = faces
            with self.assertRaises(ValueError):
                matte.make_layer(self.target, self.photo, None)
        self.found.side_effect = [[(150, 37, 78, 106)], [(0, 0, 512, 288)]]
        self.segment.side_effect = [self.foreground, np.ones_like(self.occupied)]
        with self.assertRaisesRegex(ValueError, 'space'):
            matte.make_layer(self.target, self.photo, None)

    def test_weight_integrity_checked_before_loading(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(matte.ort, 'InferenceSession') as load:
            Path(folder, 'modnet.onnx').write_bytes(b'wrong graph')
            with self.assertRaisesRegex(ValueError, 'verification'):
                matte._session(folder, 'modnet.onnx')
            load.assert_not_called()
