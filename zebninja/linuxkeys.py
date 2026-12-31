"""The wired ZEB-Max Ninja 61: its keys are changed by the background service in remapper.py."""
import hashlib
import json
import os
import signal
import time
from pathlib import Path

from . import remapper
from .keys import BY_INDEX, BY_NAME, EVDEV_TO_USAGE
from .protocol import KeyboardError, Settings

UNIT = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user/zeb-ninja-keys.service"
USAGE_TO_EVDEV = {usage: code for code, usage in EVDEV_TO_USAGE.items()}
MODIFIERS = {"Ctrl": 29, "Shift": 42, "Alt": 56, "Win": 125, "RCtrl": 97, "RShift": 54, "RAlt": 100, "RWin": 126}
MEDIA = {"Play/Pause": 164, "Stop": 166, "Previous": 165, "Next": 163, "Volume up": 115, "Volume down": 114, "Mute": 113}
MOUSE = {"Left click": 0x110, "Right click": 0x111, "Middle click": 0x112, "Button 4": 0x113, "Button 5": 0x114}
SCROLL = {"Scroll up": 1, "Scroll down": -1}
LIGHT_SETUP = "Light control is not set up. Connect the keyboard and run ./install.sh again."
LOCKS = {"lock_win": "win", "lock_alt_tab": "alt_tab", "lock_alt_f4": "alt_f4"}

# The keyboard handles Fn itself, so Linux only sees the combinations that type something of their own. These are
# the ones printed on the keys: key name -> (legend, Linux key code).
FN = {
    "esc": ("`", 41), **{n: (f"F{i + 1}", 59 + i) for i, n in enumerate("1234567890")}, "-": ("F11", 87), "=": ("F12", 88),
    "backspace": ("Del", 111), "y": ("PrtSc", 99), "u": ("ScrLk", 70), "i": ("Pause", 119), "h": ("Ins", 110),
    "j": ("Home", 102), "k": ("PgUp", 104), "m": ("End", 107), ",": ("PgDn", 109), "z": ("Prev", 165), "x": ("Play", 164),
    "c": ("Next", 163), "v": ("Mute", 113), "b": ("Vol −", 114), "n": ("Vol +", 115), "/": ("↑", 103), "ralt": ("←", 105),
    "app": ("↓", 108), "rctrl": ("→", 106),
}
FN_LEGENDS = {BY_NAME[name].index: legend for name, (legend, _code) in FN.items()}
FN_CODES = {BY_NAME[name].index: code for name, (_legend, code) in FN.items()}


def convert(action, macros):
    """Turn a profile action into one for the service."""
    kind = action["type"]
    if kind == "disable":
        return {"do": "nothing"}
    if kind == "key":
        modifier = action.get("modifier")
        return {"do": "press", "codes": [*([MODIFIERS[modifier]] if modifier else []), USAGE_TO_EVDEV[action["usage"]]]}
    if kind == "media":
        return {"do": "press", "codes": [MEDIA[action["value"]]]}
    if kind == "mouse":
        value = action["value"]
        return {"do": "scroll", "by": SCROLL[value]} if value in SCROLL else {"do": "press", "codes": [MOUSE[value]]}
    if kind == "macro":
        if action["name"] not in macros:
            raise KeyboardError(f"Macro “{action['name']}” no longer exists.")
        return {"do": "macro", "repeat": action.get("repeat", "times"), "count": max(1, int(action.get("count", 1))),
                "steps": [[USAGE_TO_EVDEV[usage], bool(pressed), delay] for pressed, usage, delay in macros[action["name"]]]}
    raise KeyboardError(f"Unknown key action: {kind}")


def convert_layers(layers, macros):
    base, fn = layers
    keys = {USAGE_TO_EVDEV[BY_INDEX[int(i)].usage]: convert(a, macros) for i, a in base.items()}
    keys.update({FN_CODES[int(i)]: convert(a, macros) for i, a in fn.items() if int(i) in FN_CODES})
    return {str(code): action for code, action in keys.items()}


class LinuxKeyboard:
    """Same interface as protocol.Keyboard, for the parts that apply to this keyboard."""

    def __init__(self):
        self.device = next(iter(remapper.find_nodes()), None)
        if not self.device:
            raise KeyboardError("No Max Ninja 61 found (USB 0603:9800). Connect its USB cable.")
        self.status()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    @staticmethod
    def status():
        try:
            status = json.loads(remapper.STATUS.read_text())
            os.kill(status["pid"], 0)
        except (OSError, ValueError, KeyError):
            raise KeyboardError("Key changes are stopped. Start them with: systemctl --user start zeb-ninja-keys"
                                if UNIT.exists() else
                                "The background service is not running. Run ./install.sh once to set it up.")
        if status["error"]:
            raise KeyboardError(status["error"])
        return status

    @staticmethod
    def _load():
        try:
            return json.loads(remapper.CONFIG.read_text())
        except (OSError, ValueError):
            return {}

    def _update(self, **changes):
        """Save the keymap and wait until the service uses it."""
        config = {**self._load(), **changes}
        data = json.dumps(config, indent=1).encode()
        path = remapper.CONFIG
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError as e:
            raise KeyboardError(f"Could not save {path}: {e.strerror}")
        digest, wanted = hashlib.sha256(data).hexdigest(), bool(config.get("keys") or config.get("block"))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                status = json.loads(remapper.STATUS.read_text())
            except (OSError, ValueError):
                status = {}
            if status.get("applied") == digest and (status["error"] or status["active"] == wanted):
                break
            time.sleep(0.05)
        else:
            self.status()
            raise KeyboardError("The keyboard is busy. Let go of all its keys and apply again.")
        self.status()

    def read_settings(self):
        block = self._load().get("block", [])
        return Settings(**{field: name in block for field, name in LOCKS.items()})

    def write_settings(self, s):
        self._update(block=[name for field, name in LOCKS.items() if getattr(s, field)])

    def write_keymap(self, layers, macros):
        self._update(keys=convert_layers(layers, macros))

    def factory_reset(self):
        self._update(keys={}, block=[])

    # The light can only go off, by letting the keyboard sleep, and come back on.

    @classmethod
    def light(cls):
        """("on", "off" or None while unknown, whether it can be controlled, seconds without typing until it goes off)"""
        try:
            status = json.loads(remapper.STATUS.read_text())
        except (OSError, ValueError):
            status = {}
        return status.get("light"), status.get("light_ready", False), cls._load().get("light_idle", 0)

    def set_light_idle(self, seconds):
        self._need_light()
        self._update(light_idle=seconds)

    def switch_light(self, on):
        """Off lasts until a key is pressed."""
        status = self._need_light()
        os.kill(status["pid"], signal.SIGUSR2 if on else signal.SIGUSR1)
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            now = self.status()
            if now["light_done"] != status["light_done"]:
                if now["light_error"]:
                    raise KeyboardError(now["light_error"])
                return
            time.sleep(0.05)
        raise KeyboardError("The background service does not answer.")

    def _need_light(self):
        status = self.status()
        if not status.get("light_ready"):
            raise KeyboardError(LIGHT_SETUP)
        return status


class DemoLinuxKeyboard(LinuxKeyboard):
    """Accepts every change and does nothing with it."""

    def __init__(self):
        self.device, self.config, self.lit = "demo", {}, True

    def status(self):
        return {"active": bool(self.config.get("keys") or self.config.get("block"))}

    def _load(self):
        return self.config

    def _update(self, **changes):
        self.config.update(changes)

    def light(self):
        return "on" if self.lit else "off", True, self.config.get("light_idle", 0)

    def set_light_idle(self, seconds):
        self._update(light_idle=seconds)

    def switch_light(self, on):
        self.lit = on


def is_wired_61(find_61w):
    """Whether to act as the app for the wired 61 rather than the 61W: by what is plugged in, else what was set up."""
    try:
        find_61w()
        return False
    except KeyboardError:
        return bool(remapper.find_nodes()) or UNIT.exists()
