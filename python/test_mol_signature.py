"""Synthetic checks for MOL placement and ink. No passport data required."""
import unittest

import numpy as np
import pymupdf as fitz

from mol_core import _signature_placement
from signature_refine import _balance, _deepen, _detached_noise


class SignatureTests(unittest.TestCase):
    def test_centered_sizes(self):
        slot = fitz.Rect(50, 100, 190, 170)
        for w, h, expected in [(73, 41, 70.08), (78, 36, 74.88), (172, 48, 126)]:
            rect = _signature_placement(slot, w * 3, h * 3)
            self.assertTrue(slot.contains(rect))
            self.assertAlmostEqual(rect.width, expected, places=4)
            self.assertAlmostEqual(rect.width / rect.height, w / h, places=4)
            self.assertAlmostEqual(rect.x0 + rect.x1, 240, places=4)
            self.assertAlmostEqual(rect.y0 + rect.y1, 270, places=4)

    def test_ink_preserves_gaps_and_contours(self):
        alpha = np.tile(np.arange(256, dtype=np.uint8), (12, 1))
        result = _deepen(alpha)
        self.assertAlmostEqual(result.sum() / alpha.sum(), 1.2, places=3)
        for level in (1, 128):
            np.testing.assert_array_equal(result >= level, alpha >= level)
        empty = np.zeros((36, 36), np.uint8)
        self.assertFalse(_balance(empty, empty).any())

    def test_only_distant_faint_island_is_rejected(self):
        gray = np.full((30, 30), 255, np.uint8)
        gray[5:25, 12:16] = 0
        mask = np.full_like(gray, 255)
        alpha = np.zeros((90, 90), np.uint8)
        alpha[15:75, 36:48] = 250
        alpha[32:35, 50:53] = 90
        alpha[32:35, 80:83] = 90
        alpha[12:15, 80:83] = 190
        rejected = _detached_noise(gray, mask, (0, 0, 30, 30), alpha)
        self.assertEqual(rejected.sum(), 9)
        self.assertTrue(rejected[32:35, 80:83].all())


if __name__ == "__main__":
    unittest.main()
