"""Wire protocol of the ZEB-Max Ninja 61W, worked out from the vendor's V1.2.0.4 Windows driver.

Every message is a 64-byte unnumbered HID report on USB interface 2:

    0      0x55 (host) / 0xAA (keyboard)
    1      command
    3      checksum: sum of bytes 4..63, modulo 256
    4      payload length
    5..6   payload offset, little endian
    8..63  payload

Changes are wrapped in BEGIN ... END.
"""
import os
import select
import time
from dataclasses import dataclass
from pathlib import Path

VENDOR_ID, PRODUCT_ID, INTERFACE = 0x5566, 0x000A, 2

BEGIN, END, READ_SETTINGS, WRITE_SETTINGS = 0x01, 0x02, 0x05, 0x06
WRITE_KEYMAP, WRITE_COLORS, WRITE_MACROS, COMMIT_MACROS = 0x09, 0x0B, 0x0D, 0x10
FACTORY_RESET = 0xEE

CHUNK = 56
KEYMAP_SIZE = 936    # 117 keys x 2 layers x 4 bytes
COLORS_SIZE = 384    # 128 LEDs x RGB
MACRO_SIZE = 3584
MAX_MACROS = 32
MAX_DELAY = 0xFFFF
SPEED_MAX = 4
CUSTOM_MODE = 13


class KeyboardError(Exception):
    """A problem the user can act on."""


@dataclass(frozen=True)
class Mode:
    id: int
    name: str
    speed: bool = True
    color: bool = False
    multicolor: bool = False


MODES = [
    Mode(0, "Wave", color=True, multicolor=True),
    Mode(1, "Spiral"),
    Mode(2, "Spectrum"),
    Mode(3, "End-to-End", color=True, multicolor=True),
    Mode(4, "Mutant", speed=False, color=True, multicolor=True),
    Mode(5, "Breathe"),
    Mode(6, "Fixed", speed=False),
    Mode(7, "Proliferate", color=True, multicolor=True),
    Mode(8, "One-line radial", color=True, multicolor=True),
    Mode(9, "Ripple shift", color=True, multicolor=True),
    Mode(10, "Ring lamp", color=True, multicolor=True),
    Mode(11, "Runner's lamp", color=True, multicolor=True),
    Mode(12, "Converge"),
    Mode(CUSTOM_MODE, "Custom", speed=False),
]
MODES_BY_ID = {m.id: m for m in MODES}


@dataclass
class Settings:
    mode: int = 0
    brightness: int = 255   # 0..255
    speed: int = 3          # 0 (slow) .. 4 (fast)
    multicolor: bool = True
    color: tuple = (0x38, 0xE3, 0xED)
    lock_win: bool = False
    lock_alt_tab: bool = False
    lock_alt_f4: bool = False


# --- key actions -----------------------------------------------------------

MODIFIERS = {"Ctrl": 0x01, "Shift": 0x02, "Alt": 0x04, "Win": 0x08,
             "RCtrl": 0x10, "RShift": 0x20, "RAlt": 0x40, "RWin": 0x80}
MOUSE = {"Left click": (0x20, 1, 0), "Right click": (0x20, 2, 0), "Middle click": (0x20, 4, 0),
         "Button 4": (0x20, 8, 0), "Button 5": (0x20, 16, 0),
         "Scroll up": (0x21, 0, 0x01), "Scroll down": (0x21, 0, 0xFF)}
MEDIA = {"Play/Pause": 0xCD, "Stop": 0xB7, "Previous": 0xB6, "Next": 0xB5,
         "Volume up": 0xE9, "Volume down": 0xEA, "Mute": 0xE2}
REPEAT = {"times": 0, "hold": 2, "any": 3}


def encode_action(action: dict, macro_names: list) -> bytes:
    """Turn a profile action into the 4 bytes stored for a key."""
    kind = action["type"]
    if kind == "disable":
        return bytes((0x10, 0, 0, 0))
    if kind == "key":
        modifier = action.get("modifier")
        return bytes((0x10, MODIFIERS[modifier] if modifier else 0, action["usage"], 0))
    if kind == "mouse":
        return bytes((*MOUSE[action["value"]], 0))
    if kind == "media":
        return bytes((0x30, MEDIA[action["value"]], 0, 0))
    if kind == "macro":
        if action["name"] not in macro_names:
            raise KeyboardError(f"Macro “{action['name']}” no longer exists.")
        count = max(1, min(255, int(action.get("count", 1))))
        return bytes((0x70, macro_names.index(action["name"]), count, REPEAT[action.get("repeat", "times")]))
    raise KeyboardError(f"Unknown key action: {kind}")


def build_keymap(layers, macro_names: list) -> bytes:
    """`layers` is (base, fn), each mapping a key index to an action. Unlisted keys keep their default."""
    data = bytearray(KEYMAP_SIZE)
    for layer, actions in enumerate(layers):
        for index, action in actions.items():
            at = int(index) * 8 + layer * 4
            data[at:at + 4] = encode_action(action, macro_names)
    return bytes(data)


def build_macros(macros: list) -> bytes:
    """`macros` is a list of event lists; an event is (pressed, usage, delay_ms_after)."""
    if len(macros) > MAX_MACROS:
        raise KeyboardError(f"The keyboard holds at most {MAX_MACROS} macros.")
    table, body = bytearray(MAX_MACROS * 2), bytearray()
    for i, events in enumerate(macros):
        table[i * 2:i * 2 + 2] = (len(table) + len(body)).to_bytes(2, "little")
        entries = [bytearray((*max(1, min(MAX_DELAY, delay)).to_bytes(2, "little"),
                              0x42 if pressed else 0x02, usage))
                   for pressed, usage, delay in events] or [bytearray(4)]
        entries[-1][2] |= 0x80      # marks the end of the macro
        body += b"".join(entries)
    if len(table) + len(body) > MACRO_SIZE:
        raise KeyboardError("The macros are too long to fit in the keyboard's memory.")
    return bytes(table + body)


def build_colors(colors: dict, brightness: int) -> bytes:
    """`colors` maps a key index to (r, g, b)."""
    data = bytearray(COLORS_SIZE)
    for index, rgb in colors.items():
        at = int(index) * 3
        data[at:at + 3] = bytes(c * brightness // 255 for c in rgb)
    return bytes(data)


def packet(command: int, payload: bytes = b"", offset: int = 0, length=None) -> bytearray:
    p = bytearray(64)
    p[0], p[1] = 0x55, command
    p[4] = len(payload) if length is None else length
    p[5:7] = offset.to_bytes(2, "little")
    p[8:8 + len(payload)] = payload
    return seal(p)


def seal(p: bytearray) -> bytearray:
    p[3] = sum(p[4:64]) & 0xFF
    return p


# --- transports ------------------------------------------------------------

def find_device() -> str:
    """Return the /dev/hidrawN of the keyboard's configuration interface."""
    for node in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        usb_interface = (node / "device").resolve().parent
        try:
            interface = int((usb_interface / "bInterfaceNumber").read_text(), 16)
            vendor = int((usb_interface.parent / "idVendor").read_text(), 16)
            product = int((usb_interface.parent / "idProduct").read_text(), 16)
        except (OSError, ValueError):
            continue    # not a USB device
        if (vendor, product, interface) == (VENDOR_ID, PRODUCT_ID, INTERFACE):
            return f"/dev/{node.name}"
    raise KeyboardError(
        f"No Max Ninja 61W found (USB {VENDOR_ID:04x}:{PRODUCT_ID:04x}). "
        "Connect its USB cable and press Fn+T for wired mode.")


class HidrawTransport:
    def __init__(self, path=None):
        path = path or find_device()
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise KeyboardError(f"No permission to open {path}. Run ./install.sh, then replug the keyboard.")
        except OSError as e:
            raise KeyboardError(f"Could not open {path}: {e.strerror}")

    def close(self):
        os.close(self.fd)

    def _read(self, timeout):
        if select.select([self.fd], [], [], timeout)[0]:
            return os.read(self.fd, 64)
        return b""

    def exchange(self, data: bytes) -> bytes:
        """Send one report and return the keyboard's answer, retrying like the vendor driver."""
        try:
            while self._read(0):    # drop stale answers
                pass
            for pause in (0.02, 0.1, 1.0):
                time.sleep(pause)
                os.write(self.fd, b"\0" + bytes(data))
                reply = self._read(1.0)
                if reply[:1] == b"\xaa":
                    return reply.ljust(64, b"\0")
        except OSError as e:
            raise KeyboardError(f"Lost the connection to the keyboard: {e.strerror}")
        raise KeyboardError("The keyboard did not answer.")


class DemoTransport:
    """Pretends to be a keyboard, for trying the interface and for the tests."""

    def __init__(self):
        self.sent = []
        self.settings = bytearray(64)
        self.settings[4], self.settings[11], self.settings[12], self.settings[14] = 0x20, 255, 1, 1
        self.settings[16:19] = bytes((0x38, 0xE3, 0xED))

    def close(self):
        pass

    def exchange(self, data):
        data = bytes(data)
        self.sent.append(data)
        if data[1] == WRITE_SETTINGS:
            self.settings = bytearray(data)
        reply = bytearray(self.settings if data[1] == READ_SETTINGS else data)
        reply[0], reply[1] = 0xAA, data[1]
        return bytes(reply)


# --- high level ------------------------------------------------------------

class Keyboard:
    def __init__(self, transport=None):
        self.io = transport or HidrawTransport()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.io.close()

    def _session(self, *packets):
        self.io.exchange(packet(BEGIN))
        for p in packets:
            self.io.exchange(p)
        self.io.exchange(packet(END))

    def _read_raw(self) -> bytes:
        return self.io.exchange(packet(READ_SETTINGS, length=0x20))

    def read_settings(self) -> Settings:
        self.io.exchange(packet(BEGIN))
        raw = self._read_raw()
        self.io.exchange(packet(END))
        return Settings(mode=raw[10], brightness=raw[11], speed=max(0, SPEED_MAX - raw[12]),
                        multicolor=raw[14] == 1, color=tuple(raw[16:19]),
                        lock_win=bool(raw[25] & 1), lock_alt_tab=bool(raw[25] & 2),
                        lock_alt_f4=bool(raw[25] & 4))

    def write_settings(self, s: Settings):
        if s.mode not in MODES_BY_ID:
            raise KeyboardError(f"Unknown lighting mode {s.mode}.")
        self.io.exchange(packet(BEGIN))
        # Start from what the keyboard reports so bytes we don't understand are preserved.
        p = bytearray(self._read_raw())
        p[0], p[1] = 0x55, WRITE_SETTINGS
        p[10], p[11] = s.mode, max(0, min(255, s.brightness))
        p[12] = SPEED_MAX - max(0, min(SPEED_MAX, s.speed))
        p[14] = int(s.multicolor)
        p[16:19] = bytes(s.color)
        p[25] = s.lock_win | s.lock_alt_tab << 1 | s.lock_alt_f4 << 2
        self.io.exchange(seal(p))
        self.io.exchange(packet(END))

    def write_custom(self, s: Settings, colors: dict):
        """Per-key colours. The vendor driver sends the settings before and after the colours."""
        s.mode = CUSTOM_MODE
        self.write_settings(s)
        self._session(*self._chunks(WRITE_COLORS, build_colors(colors, s.brightness)))
        self.write_settings(s)

    def write_keymap(self, layers, macros: dict):
        """Replace the whole key table, and the macro table when there are macros."""
        names = list(macros)
        keymap = build_keymap(layers, names)
        if macros:
            data = build_macros(list(macros.values()))
            data += bytes(-len(data) % CHUNK)
            commit = packet(COMMIT_MACROS)
            commit[2] = 0xA5
            self._session(*self._chunks(WRITE_MACROS, data), commit)
        self._session(*self._chunks(WRITE_KEYMAP, keymap))

    def factory_reset(self):
        self.io.exchange(packet(FACTORY_RESET))
        time.sleep(1.5)

    @staticmethod
    def _chunks(command, data):
        return [packet(command, data[i:i + CHUNK], i) for i in range(0, len(data), CHUNK)]
