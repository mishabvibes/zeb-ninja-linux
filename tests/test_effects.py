import unittest

from zebninja.effects import EFFECTS, STEADY, light
from zebninja.protocol import CUSTOM_MODE, MODES


class EffectsTest(unittest.TestCase):
    def test_every_mode_has_a_valid_preview(self):
        self.assertEqual(set(EFFECTS), {m.id for m in MODES} - {CUSTOM_MODE})
        grid = [i / 4 for i in range(5)]
        for mode in EFFECTS:
            has_color = next(m.color for m in MODES if m.id == mode)
            looks = [((1.0, 0.5, 0.0), False), ((1.0, 0.5, 0.0), True)] if has_color else [(None, False)]
            for color, multi in looks:
                frames = [[light(mode, x, y, t, color, multi) for x in grid for y in grid] for t in (0, 0.4, 1.7, 500.3)]
                self.assertTrue(all(0 <= c <= 1.0001 for f in frames for rgb in f for c in rgb), mode)
                self.assertTrue(any(max(rgb) > 0.3 for f in frames for rgb in f), mode)
                if mode in STEADY:
                    self.assertEqual(frames[0], frames[2])
                else:
                    self.assertNotEqual(frames[0], frames[2])


if __name__ == "__main__":
    unittest.main()
