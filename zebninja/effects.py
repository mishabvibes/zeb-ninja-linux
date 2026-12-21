"""On-screen approximations of the keyboard's lighting modes.

The animations run in the keyboard's firmware, so these are drawn from the mode names and are only
meant to show what kind of effect to expect.
"""
from colorsys import hsv_to_rgb
from math import atan2, cos, exp, hypot, pi, sin

ASPECT = 3.0    # keyboard width / height; coordinates below are x 0..1 and y 0..1


def _noise(n):
    return (sin(n * 127.1 + 11.7) * 43758.5453) % 1.0


def _bump(distance, width):
    return exp(-(distance / width) ** 2)


def _swell(phase):
    """A soft wave between dim and full."""
    return 0.12 + 0.88 * (0.5 + 0.5 * cos(2 * pi * phase))


def _tail(behind, length):
    """Brightness of a point `behind` (0..1, cyclic) a moving light."""
    return max(0.0, 1 - behind / length) ** 1.5


def _wave(x, y, t):
    return x * 0.9 - t * 0.35, _swell(x * 1.3 - t * 0.5)


def _spiral(x, y, t):
    dx, dy = (x - 0.5) * ASPECT, y - 0.5
    return atan2(dy, dx) / (2 * pi) + hypot(dx, dy) * 0.35 - t * 0.35, 1.0


def _spectrum(x, y, t):
    return t * 0.12, 1.0


def _end_to_end(x, y, t):
    phase = t * 0.45 % 2
    return x, _bump(x - (phase if phase < 1 else 2 - phase), 0.17)


def _mutant(x, y, t):
    return _noise(x * 15 + y * 71), 1.0


def _breathe(x, y, t):
    phase = t * 0.35
    return int(phase) * 0.17, sin(pi * (phase % 1)) ** 2


def _fixed(x, y, t):
    return x * 0.9, 1.0


def _proliferate(x, y, t):
    d = abs(x - 0.5) * 2
    return d * 0.5 - t * 0.35, _swell(d * 0.9 - t * 0.6)


def _one_line_radial(x, y, t):
    phase = t * 0.8
    row, front = int(phase) % 5, phase % 1
    return row * 0.2, _bump(y * 4 - row, 0.5) * _bump(max(0.0, abs(x - 0.5) * 2 - front * 1.4), 0.2) * (1 - front ** 3)


def _ripple(x, y, t):
    hue = level = 0.0
    for offset in (0.0, 0.5):
        n = int(t * 0.6 + offset)
        age = (t * 0.6 + offset) % 1
        n = n * 2 + (offset > 0)
        d = hypot((x - _noise(n)) * ASPECT, y - _noise(n + 0.5))
        ring = _bump(d - age * 2.4, 0.28) * (1 - age)
        if ring > level:
            hue, level = n * 0.31, ring
    return hue, level


def _ring(x, y, t):
    if 0.075 < x < 0.925 and 0.1 < y < 0.9:
        return 0.0, 0.0
    around = (atan2((y - 0.5) * ASPECT, (x - 0.5) * ASPECT) / (2 * pi)) % 1
    behind = (t * 0.3 - around) % 0.5
    return around, _tail(behind, 0.4)


def _runner(x, y, t):
    row = round(y * 4)
    at = (row + (x if row % 2 == 0 else 1 - x)) / 5
    return at, _tail((t * 0.22 - at) % 1, 0.45)


def _converge(x, y, t):
    d = hypot((x - 0.5) * ASPECT, y - 0.5) / 1.6
    return d * 0.9 + t * 0.35, 1.0


EFFECTS = {0: _wave, 1: _spiral, 2: _spectrum, 3: _end_to_end, 4: _mutant, 5: _breathe, 6: _fixed, 7: _proliferate,
           8: _one_line_radial, 9: _ripple, 10: _ring, 11: _runner, 12: _converge}
STEADY = {4, 6, 13}
# In multicolour these fill the whole board, so only the hue moves.
FILLED = {0, 7}


def light(mode, x, y, t, color, multicolor):
    """The (r, g, b) 0..1 of one LED. `color` is 0..1 too, or None for modes that pick their own colours."""
    hue, level = EFFECTS[mode](x, y, t)
    if multicolor or color is None:
        if mode in FILLED:
            level = 1.0
        color = hsv_to_rgb(hue % 1, 0.92, 1.0)
    return tuple(c * level for c in color)
