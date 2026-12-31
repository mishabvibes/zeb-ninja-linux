import json
import tempfile
import unittest
from pathlib import Path

from zebninja import linuxkeys as L
from zebninja import remapper as R
from zebninja.keys import BY_NAME, KEYS, USAGES
from zebninja.protocol import MEDIA, MODIFIERS, MOUSE

A, C, V, Q, CTRL, ALT, WIN, CAPS = 30, 46, 47, 16, 29, 56, 125, 58


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.out, self.now = [], 0.0
        self.engine = R.Engine(lambda c, v: self.out.append((c, v)), lambda by: self.out.append(("scroll", by)),
                               lambda: self.now)

    def use(self, keys=None, block=()):
        self.engine.configure(json.loads(json.dumps({"keys": keys or {}, "block": list(block)})))

    def tap(self, *codes):
        for c in codes:
            self.engine.key(c, True)
        for c in reversed(codes):
            self.engine.key(c, False)

    def take(self):
        out, self.out[:] = list(self.out), []
        return out

    def advance(self, ms):
        for _ in range(ms):
            self.now += 0.001
            self.engine.tick()

    def test_unchanged_keys_pass_through(self):
        self.tap(CTRL, C)
        self.assertEqual(self.take(), [(CTRL, 1), (C, 1), (C, 0), (CTRL, 0)])

    def test_press_scroll_and_nothing(self):
        self.use({Q: {"do": "press", "codes": [CTRL, C]}, A: {"do": "nothing"}, V: {"do": "scroll", "by": -1}})
        self.tap(Q)
        self.tap(A)
        self.tap(V)
        self.assertEqual(self.take(), [(CTRL, 1), (C, 1), (C, 0), (CTRL, 0), ("scroll", -1)])

    def test_a_key_held_twice_is_released_once(self):
        self.use({Q: {"do": "press", "codes": [CTRL, C]}})
        self.engine.key(CTRL, True)
        self.tap(Q)
        self.assertEqual(self.take(), [(CTRL, 1), (C, 1), (C, 0)])
        self.engine.key(CTRL, False)
        self.assertEqual(self.take(), [(CTRL, 0)])

    def test_new_keymap_does_not_strand_a_held_key(self):
        self.use({Q: {"do": "press", "codes": [C]}})
        self.engine.key(Q, True)
        self.use({})
        self.engine.key(Q, False)
        self.assertEqual(self.take(), [(C, 1), (C, 0)])

    def test_blocks(self):
        self.use(block=["win", "alt_tab", "alt_f4"])
        self.tap(WIN)
        self.assertEqual(self.take(), [])
        self.tap(ALT, R.TAB)
        self.tap(ALT, R.F4)
        self.assertEqual(self.take(), [(ALT, 1), (ALT, 0)] * 2)
        self.tap(R.TAB)
        self.assertEqual(self.take(), [(R.TAB, 1), (R.TAB, 0)])

    def macro(self, repeat, count=1):
        self.use({CAPS: {"do": "macro", "repeat": repeat, "count": count, "steps": [[C, True, 10], [C, False, 20]]}})

    def test_macro_plays_a_number_of_times(self):
        self.macro("times", 2)
        self.tap(CAPS)
        self.assertEqual(self.take(), [(C, 1)])
        self.tap(CAPS)      # ignored while it plays
        self.advance(9)
        self.assertEqual(self.take(), [])
        self.advance(200)
        self.assertEqual(self.take(), [(C, 0), (C, 1), (C, 0)])
        self.assertIsNone(self.engine.tick())

    def test_macro_repeats_while_held(self):
        self.macro("hold")
        self.engine.key(CAPS, True)
        self.advance(100)
        self.assertGreater(len(self.take()), 4)
        while C not in self.engine.held:
            self.advance(1)
        self.take()
        self.engine.key(CAPS, False)
        self.assertEqual(self.take(), [(C, 0)])
        self.advance(100)
        self.assertEqual(self.take(), [])

    def test_macro_repeats_until_any_key(self):
        self.macro("any")
        self.tap(CAPS)
        self.advance(200)
        self.assertGreater(len(self.take()), 8)
        self.tap(CAPS)      # its own key stops it too, without starting it again
        self.take()
        self.advance(100)
        self.assertEqual(self.take(), [])
        self.assertEqual(self.engine.held, {})

    def test_macro_never_leaves_a_key_down(self):
        self.use({CAPS: {"do": "macro", "repeat": "times", "count": 1, "steps": [[CTRL, True, 5], [C, True, 5]]}})
        self.tap(CAPS)
        self.advance(50)
        self.assertEqual(self.take(), [(CTRL, 1), (C, 1), (C, 0), (CTRL, 0)])

    def test_let_go(self):
        self.macro("any")
        self.tap(CAPS)
        self.engine.key(A, True)
        self.engine.key(CTRL, True)
        self.engine.let_go()
        self.assertEqual((self.engine.held, self.engine.active, self.engine.playing), ({}, {}, []))

    def test_damaged_keymaps_are_refused(self):
        for bad in ({"do": "explode"}, {"do": "press", "codes": ["x"]}, {"do": "press", "codes": [99999]},
                    {"do": "macro", "steps": [[C, True, -1]], "repeat": "times", "count": 1}):
            with self.assertRaises(ValueError):
                self.use({Q: bad})


class LightTest(unittest.TestCase):
    """Against a folder that stands in for the USB power settings; `linux` does what the kernel does with them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.power, self.now, self.quiet, self.blocked = Path(folder.name), 100.0, 0.0, False
        for name, value in (("control", "on"), ("autosuspend_delay_ms", "2000"), ("runtime_status", "active")):
            (self.power / name).write_text(value)
        self.light = R.Light(lambda: self.now)

    def get(self, name):
        return (self.power / name).read_text()

    def linux(self):
        asleep = self.get("control") == "auto" and not self.blocked and \
            (self.get("runtime_status") == "suspended" or self.quiet * 1000 >= int(self.get("autosuspend_delay_ms")))
        (self.power / "runtime_status").write_text("suspended" if asleep else "active")

    def run_for(self, seconds):
        for _ in range(int(seconds * 2)):
            self.light.step(self.power)
            self.now += 0.5
            self.quiet += 0.5
            self.linux()
        self.light.step(self.power)

    def key(self):
        self.quiet = 0.0
        (self.power / "runtime_status").write_text("active")

    def test_settings_are_left_alone_until_needed(self):
        for name in ("control", "autosuspend_delay_ms"):
            (self.power / name).write_text({"control": "auto"}.get(name, "1234"))
        self.run_for(1)
        self.light.close()
        self.assertEqual((self.get("control"), self.get("autosuspend_delay_ms")), ("auto", "1234"))

    def test_idle(self):
        self.light.idle = 5
        self.run_for(4)
        self.assertEqual(self.light.state, "on")
        self.run_for(2)
        self.assertEqual(self.light.state, "off")
        self.key()
        self.run_for(4)
        self.assertEqual(self.light.state, "on")
        self.run_for(2)
        self.assertEqual(self.light.state, "off")
        self.light.idle = 0
        self.run_for(1)
        self.assertEqual((self.light.state, self.get("control"), self.get("autosuspend_delay_ms")), ("on", "on", "2000"))

    def test_off_lasts_until_a_key(self):
        self.light.order = "off"
        self.run_for(2)
        self.assertEqual((self.light.state, self.light.done, self.light.problem), ("off", 1, ""))
        self.key()
        self.run_for(20)
        self.assertEqual((self.light.state, self.get("control")), ("on", "on"))

    def test_off_and_on_with_an_idle_time(self):
        self.light.idle = 60
        self.light.order = "off"
        self.run_for(2)
        self.assertEqual(self.light.state, "off")
        self.quiet = 0.0                                # waking counts as use
        self.light.order = "on"
        self.run_for(5)
        self.assertEqual((self.light.state, self.light.done), ("on", 2))
        self.assertEqual((self.get("control"), self.get("autosuspend_delay_ms")), ("auto", "60000"))

    def test_off_refused(self):
        self.blocked = True                             # Caps Lock
        self.light.order = "off"
        self.run_for(6)
        self.assertEqual((self.light.state, self.light.done, self.get("control")), ("on", 1, "on"))
        self.assertIn("Caps Lock", self.light.problem)
        self.blocked, self.light.order = False, "off"
        self.run_for(2)
        self.assertEqual((self.light.state, self.light.problem), ("off", ""))

    def test_unplugged_and_not_allowed(self):
        self.light.order = "off"
        self.light.step(None)
        self.assertEqual((self.light.state, self.light.ready, self.light.done), (None, False, 1))
        (self.power / "control").chmod(0o444)
        self.light.idle = 5
        self.run_for(1)
        self.assertEqual((self.light.state, self.light.ready, self.get("control")), ("on", False, "on"))

    def test_restored_at_the_end(self):
        self.light.idle = 5
        self.run_for(6)
        self.light.close()
        self.assertEqual((self.get("control"), self.get("autosuspend_delay_ms")), ("on", "2000"))


class ConvertTest(unittest.TestCase):
    def test_every_choice_in_the_app_can_be_carried_out(self):
        self.assertEqual(set(L.MODIFIERS), set(MODIFIERS))
        self.assertEqual(set(L.MEDIA), set(MEDIA))
        self.assertEqual(set(L.MOUSE) | set(L.SCROLL), set(MOUSE))
        self.assertLessEqual(set(USAGES.values()), set(L.USAGE_TO_EVDEV))
        codes = {L.USAGE_TO_EVDEV[k.usage] for k in KEYS if k.name != "Fn"}
        self.assertEqual(len(codes), 60)
        self.assertFalse(codes & set(L.FN_CODES.values()))
        self.assertEqual(len(set(L.FN_CODES.values())), len(L.FN))
        for code in [*L.MODIFIERS.values(), *L.MEDIA.values(), *L.USAGE_TO_EVDEV.values()]:
            self.assertIn(code, R.KEYBOARD_KEYS)

    def test_layers(self):
        i = {n: str(BY_NAME[n].index) for n in ("q", "capslock", "1", "a", "n")}
        base = {i["q"]: {"type": "key", "usage": 6, "modifier": "Ctrl"}, i["n"]: {"type": "mouse", "value": "Scroll up"},
                i["capslock"]: {"type": "macro", "name": "m", "repeat": "hold", "count": 3}}
        fn = {i["1"]: {"type": "media", "value": "Mute"}, i["a"]: {"type": "disable"}}
        keys = L.convert_layers((base, fn), {"m": [[True, 4, 7], [False, 4, 1]]})
        self.assertEqual(keys, {
            "16": {"do": "press", "codes": [29, 46]}, "49": {"do": "scroll", "by": 1},
            "58": {"do": "macro", "repeat": "hold", "count": 3, "steps": [[30, True, 7], [30, False, 1]]},
            "59": {"do": "press", "codes": [113]}})     # Fn+A types nothing of its own, so it is left out
        for action in keys.values():
            R.check(action)


if __name__ == "__main__":
    unittest.main()
