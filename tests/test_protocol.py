import tempfile
import unittest
from pathlib import Path

from zebninja import protocol as P
from zebninja.keys import EVDEV_TO_USAGE, KEYS, USAGE_NAMES
from zebninja.profile import Profile


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.io = P.DemoTransport()
        self.kb = P.Keyboard(self.io)

    def commands(self):
        return [p[1] for p in self.io.sent]

    def test_packets_are_well_formed(self):
        self.kb.write_custom(P.Settings(), {0: (1, 2, 3)})
        self.kb.write_keymap(({}, {}), {"m": [(True, 4, 10), (False, 4, 1)]})
        self.kb.factory_reset()
        for p in self.io.sent:
            self.assertEqual(len(p), 64)
            self.assertEqual(p[0], 0x55)
            self.assertEqual(p[3], sum(p[4:]) & 0xFF)

    def test_settings_layout_and_round_trip(self):
        s = P.Settings(mode=4, brightness=128, speed=1, multicolor=False, color=(9, 8, 7),
                       lock_win=True, lock_alt_f4=True)
        self.kb.write_settings(s)
        self.assertEqual(self.commands(), [1, 5, 6, 2])
        p = self.io.sent[2]
        self.assertEqual((p[4], p[10], p[11], p[12], p[14], p[16:19], p[25]), (0x20, 4, 128, 3, 0, bytes((9, 8, 7)), 5))
        self.assertEqual(self.kb.read_settings(), s)

    def test_unknown_settings_bytes_are_preserved(self):
        self.io.settings[30] = 0x77
        self.kb.write_settings(P.Settings())
        self.assertEqual(self.io.sent[2][30], 0x77)

    def test_custom_colors(self):
        self.kb.write_custom(P.Settings(), {103: (255, 0, 10)})
        self.assertEqual(self.commands(), [1, 5, 6, 2, 1] + [0x0B] * 7 + [2, 1, 5, 6, 2])
        chunks = [p for p in self.io.sent if p[1] == 0x0B]
        self.assertEqual([p[4] for p in chunks], [56] * 6 + [48])
        self.assertEqual([p[5] | p[6] << 8 for p in chunks], [i * 56 for i in range(7)])
        data = b"".join(p[8:8 + p[4]] for p in chunks)
        self.assertEqual(data[309:312], bytes((255, 0, 10)))

    def test_keymap(self):
        base = {"59": {"type": "key", "usage": 6, "modifier": "Ctrl"},
                "0": {"type": "macro", "name": "b", "count": 1, "repeat": "hold"}}
        fn = {"59": {"type": "media", "value": "Mute"}, "60": {"type": "disable"},
              "61": {"type": "mouse", "value": "Scroll down"}}
        self.kb.write_keymap((base, fn), {"a": [], "b": [(True, 4, 1)]})
        chunks = [p for p in self.io.sent if p[1] == 9]
        self.assertEqual([p[4] for p in chunks], [56] * 16 + [40])
        data = b"".join(p[8:8 + p[4]] for p in chunks)
        self.assertEqual(data[59 * 8:59 * 8 + 8], bytes((0x10, 1, 6, 0, 0x30, 0xE2, 0, 0)))
        self.assertEqual(data[60 * 8 + 4:60 * 8 + 8], bytes((0x10, 0, 0, 0)))
        self.assertEqual(data[61 * 8 + 4:61 * 8 + 8], bytes((0x21, 0, 0xFF, 0)))
        self.assertEqual(data[:4], bytes((0x70, 1, 1, 2)))

    def test_macros(self):
        data = P.build_macros([[(True, 0x04, 300), (False, 0x04, 0)], []])
        self.assertEqual(data[:6], bytes((64, 0, 72, 0, 0, 0)))
        self.assertEqual(data[64:], bytes((0x2C, 1, 0x42, 4, 1, 0, 0x82, 4, 0, 0, 0x80, 0)))
        self.kb.write_keymap(({}, {}), {"a": [(True, 4, 1)]})
        commit = next(p for p in self.io.sent if p[1] == 0x10)
        self.assertEqual(commit, bytes((0x55, 0x10, 0xA5)) + bytes(61))
        with self.assertRaises(P.KeyboardError):
            P.build_macros([[(True, 4, 1)] * 1000])
        with self.assertRaises(P.KeyboardError):
            P.build_macros([[]] * 33)

    def test_tables(self):
        self.assertEqual(len({k.index for k in KEYS}), 61)
        self.assertLess(max(k.index for k in KEYS) * 8 + 8, P.KEYMAP_SIZE)
        self.assertLessEqual(set(EVDEV_TO_USAGE.values()), set(USAGE_NAMES))

    def test_profile(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x" / "profile.json"
            p = Profile(base={"1": {"type": "disable"}}, macros={"m": [[True, 4, 5]]})
            p.save(path)
            self.assertEqual(Profile.load(path), p)


if __name__ == "__main__":
    unittest.main()
