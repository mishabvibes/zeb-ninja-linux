"""Physical layout of the 61 keys and HID usage tables."""
from typing import NamedTuple


class Key(NamedTuple):
    index: int   # position in the keyboard's key / LED tables
    usage: int   # HID keyboard usage the key sends by default
    name: str    # unique name, used by the CLI and in the profile
    label: str
    x: int
    y: int
    w: int
    h: int


FN_USAGE = 0xFF

KEYS = [
    Key(0, 0x29, 'Esc', 'Esc', 15, 11, 41, 41),
    Key(17, 0x1e, '1', '1!', 58, 11, 41, 41),
    Key(18, 0x1f, '2', '2@', 101, 11, 41, 41),
    Key(19, 0x20, '3', '3#', 144, 11, 41, 41),
    Key(20, 0x21, '4', '4$', 187, 11, 41, 41),
    Key(21, 0x22, '5', '5%', 230, 11, 41, 41),
    Key(22, 0x23, '6', '6^', 273, 11, 41, 41),
    Key(23, 0x24, '7', '7&', 316, 11, 41, 41),
    Key(24, 0x25, '8', '8*', 359, 11, 41, 41),
    Key(25, 0x26, '9', '9(', 402, 11, 41, 41),
    Key(26, 0x27, '0', '0)', 445, 11, 41, 41),
    Key(27, 0x2d, '-', '-_', 488, 11, 41, 41),
    Key(28, 0x2e, '=', '=+', 531, 11, 41, 41),
    Key(29, 0x2a, 'Backspace', 'Backspace', 574, 11, 82, 41),
    Key(37, 0x2b, 'Tab', 'Tab', 15, 54, 61, 41),
    Key(38, 0x14, 'Q', 'Q', 78, 54, 41, 41),
    Key(39, 0x1a, 'W', 'W', 121, 54, 41, 41),
    Key(40, 0x08, 'E', 'E', 164, 54, 41, 41),
    Key(41, 0x15, 'R', 'R', 207, 54, 41, 41),
    Key(42, 0x17, 'T', 'T', 250, 54, 41, 41),
    Key(43, 0x1c, 'Y', 'Y', 293, 54, 41, 41),
    Key(44, 0x18, 'U', 'U', 336, 54, 41, 41),
    Key(45, 0x0c, 'I', 'I', 379, 54, 41, 41),
    Key(46, 0x12, 'O', 'O', 422, 54, 41, 41),
    Key(47, 0x13, 'P', 'P', 465, 54, 41, 41),
    Key(48, 0x2f, '[', '[{', 508, 54, 41, 41),
    Key(49, 0x30, ']', ']}', 551, 54, 41, 41),
    Key(50, 0x31, '\\', '\\|', 594, 54, 62, 41),
    Key(58, 0x39, 'CapsLock', 'CapsLock', 15, 97, 67, 41),
    Key(59, 0x04, 'A', 'A', 84, 97, 41, 41),
    Key(60, 0x16, 'S', 'S', 127, 97, 41, 41),
    Key(61, 0x07, 'D', 'D', 170, 97, 41, 41),
    Key(62, 0x09, 'F', 'F', 213, 97, 41, 41),
    Key(63, 0x0a, 'G', 'G', 256, 97, 41, 41),
    Key(64, 0x0b, 'H', 'H', 299, 97, 41, 41),
    Key(65, 0x0d, 'J', 'J', 342, 97, 41, 41),
    Key(66, 0x0e, 'K', 'K', 385, 97, 41, 41),
    Key(67, 0x0f, 'L', 'L', 428, 97, 41, 41),
    Key(68, 0x33, ';', ';:', 471, 97, 41, 41),
    Key(69, 0x34, "'", '\'"', 514, 97, 41, 41),
    Key(71, 0x28, 'Enter', 'Enter', 557, 97, 99, 41),
    Key(76, 0xe1, 'LShift', 'Shift', 15, 140, 91, 41),
    Key(78, 0x1d, 'Z', 'Z', 108, 140, 41, 41),
    Key(79, 0x1b, 'X', 'X', 151, 140, 41, 41),
    Key(80, 0x06, 'C', 'C', 194, 140, 41, 41),
    Key(81, 0x19, 'V', 'V', 237, 140, 41, 41),
    Key(82, 0x05, 'B', 'B', 280, 140, 41, 41),
    Key(83, 0x11, 'N', 'N', 323, 140, 41, 41),
    Key(84, 0x10, 'M', 'M', 366, 140, 41, 41),
    Key(85, 0x36, ',', ',<', 409, 140, 41, 41),
    Key(86, 0x37, '.', '.>', 452, 140, 41, 41),
    Key(87, 0x38, '/', '/?', 495, 140, 41, 41),
    Key(89, 0xe5, 'RShift', 'Shift', 538, 140, 118, 41),
    Key(95, 0xe0, 'LCtrl', 'Ctrl', 15, 183, 50, 41),
    Key(96, 0xe3, 'Win', 'Win', 67, 183, 50, 41),
    Key(97, 0xe2, 'LAlt', 'Alt', 119, 183, 50, 41),
    Key(98, 0x2c, 'Space', 'Space', 171, 183, 313, 41),
    Key(99, 0xe6, 'RAlt', 'Alt', 486, 183, 41, 41),
    Key(101, 0x65, 'App', 'App', 529, 183, 41, 41),
    Key(103, 0xe4, 'RCtrl', 'Ctrl', 572, 183, 41, 41),
    Key(100, 0xff, 'Fn', 'Fn', 615, 183, 41, 41),
]

BY_INDEX = {k.index: k for k in KEYS}
BY_NAME = {k.name.lower(): k for k in KEYS}

# HID keyboard usages that can be assigned to a key.
USAGES = {
    **{chr(ord("A") + i): 0x04 + i for i in range(26)},
    **{str((i + 1) % 10): 0x1E + i for i in range(10)},
    "Enter": 0x28, "Esc": 0x29, "Backspace": 0x2A, "Tab": 0x2B, "Space": 0x2C,
    "-": 0x2D, "=": 0x2E, "[": 0x2F, "]": 0x30, "\\": 0x31, ";": 0x33,
    "'": 0x34, "`": 0x35, ",": 0x36, ".": 0x37, "/": 0x38, "CapsLock": 0x39,
    **{f"F{i + 1}": 0x3A + i for i in range(12)},
    "PrintScreen": 0x46, "ScrollLock": 0x47, "Pause": 0x48, "Insert": 0x49,
    "Home": 0x4A, "PageUp": 0x4B, "Delete": 0x4C, "End": 0x4D, "PageDown": 0x4E,
    "Right": 0x4F, "Left": 0x50, "Down": 0x51, "Up": 0x52, "NumLock": 0x53,
    "Num/": 0x54, "Num*": 0x55, "Num-": 0x56, "Num+": 0x57, "NumEnter": 0x58,
    **{f"Num{(i + 1) % 10}": 0x59 + i for i in range(10)},
    "Num.": 0x63, "ISO\\": 0x64, "Menu": 0x65,
    **{f"F{i + 13}": 0x68 + i for i in range(12)},
    "LCtrl": 0xE0, "LShift": 0xE1, "LAlt": 0xE2, "LWin": 0xE3,
    "RCtrl": 0xE4, "RShift": 0xE5, "RAlt": 0xE6, "RWin": 0xE7,
}
USAGE_NAMES = {v: k for k, v in USAGES.items()}

# Linux evdev key code -> HID usage, for the macro recorder.
EVDEV_TO_USAGE = {
    1: 0x29, **{2 + i: 0x1E + i for i in range(10)}, 12: 0x2D, 13: 0x2E, 14: 0x2A, 15: 0x2B,
    **{16 + i: USAGES[c] for i, c in enumerate("QWERTYUIOP")}, 26: 0x2F, 27: 0x30, 28: 0x28, 29: 0xE0,
    **{30 + i: USAGES[c] for i, c in enumerate("ASDFGHJKL")}, 39: 0x33, 40: 0x34, 41: 0x35, 42: 0xE1, 43: 0x31,
    **{44 + i: USAGES[c] for i, c in enumerate("ZXCVBNM")}, 51: 0x36, 52: 0x37, 53: 0x38, 54: 0xE5,
    55: 0x55, 56: 0xE2, 57: 0x2C, 58: 0x39, **{59 + i: 0x3A + i for i in range(10)}, 69: 0x53, 70: 0x47,
    71: 0x5F, 72: 0x60, 73: 0x61, 74: 0x56, 75: 0x5C, 76: 0x5D, 77: 0x5E, 78: 0x57,
    79: 0x59, 80: 0x5A, 81: 0x5B, 82: 0x62, 83: 0x63, 86: 0x64, 87: 0x44, 88: 0x45,
    96: 0x58, 97: 0xE4, 98: 0x54, 99: 0x46, 100: 0xE6, 102: 0x4A, 103: 0x52, 104: 0x4B,
    105: 0x50, 106: 0x4F, 107: 0x4D, 108: 0x51, 109: 0x4E, 110: 0x49, 111: 0x4C, 119: 0x48,
    125: 0xE3, 126: 0xE7, 127: 0x65, **{183 + i: 0x68 + i for i in range(12)},
}
