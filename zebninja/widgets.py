"""The custom-drawn parts of the window."""
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Graphene, Gsk, GObject, Gtk, Pango  # noqa: E402

from .effects import light  # noqa: E402
from .keys import KEYS, USAGE_NAMES  # noqa: E402

LEFT, TOP = min(k.x for k in KEYS), min(k.y for k in KEYS)
WIDTH = max(k.x + k.w for k in KEYS) - LEFT
HEIGHT = max(k.y + k.h for k in KEYS) - TOP
BEZEL, SPILL_X, SPILL_Y = 13, 30, 20
FULL_W, FULL_H = WIDTH + 2 * (BEZEL + SPILL_X), HEIGHT + 2 * (BEZEL + SPILL_Y)

# Where each LED sits, 0..1 across and down the board.
SPOTS = {k.index: ((k.x - LEFT + k.w / 2) / WIDTH, (k.y - TOP) / (HEIGHT - KEYS[0].h)) for k in KEYS}
LEGENDS = {"Backspace": "Backspace", "CapsLock": "Caps", "App": "Menu", "Space": ""}


def rgba(r, g, b, a=1.0):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = r, g, b, a
    return c


def hex_rgba(text, a=1.0):
    return rgba(*(v / 255 for v in bytes.fromhex(text)), a)


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def rounded(r, radius):
    out = Gsk.RoundedRect()
    out.init_from_rect(r, radius)
    return out


def fill_rounded(snapshot, r, radius, color):
    snapshot.push_rounded_clip(rounded(r, radius))
    snapshot.append_color(color, r)
    snapshot.pop()


def fill_gradient(snapshot, r, radius, top, bottom):
    stops = []
    for offset, color in ((0.0, top), (1.0, bottom)):
        stop = Gsk.ColorStop()
        stop.offset, stop.color = offset, color
        stops.append(stop)
    x, y, h = r.get_x(), r.get_y(), r.get_height()
    snapshot.push_rounded_clip(rounded(r, radius))
    snapshot.append_linear_gradient(r, Graphene.Point().init(x, y), Graphene.Point().init(x, y + h), stops)
    snapshot.pop()


class Animated(Gtk.Widget):
    """Redraws about 30 times a second while `playing`, and stays still otherwise."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.time, self.rate, self._tick_id, self._last = 0.0, 1.0, 0, None

    def set_playing(self, on):
        on = on and self.get_settings().get_property("gtk-enable-animations")
        if on and not self._tick_id:
            self._last = None
            self._tick_id = self.add_tick_callback(self._tick)
        elif not on and self._tick_id:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = 0

    def _tick(self, _widget, clock):
        now = clock.get_frame_time() / 1e6
        if self._last is None:
            self._last = now
        elif now - self._last >= 0.03:
            self.time += min(0.1, now - self._last) * self.rate
            self._last = now
            self.queue_draw()
        return True


class KeyboardView(Animated):
    """The keyboard. What it shows is set through the attributes below, followed by queue_draw()."""

    __gsignals__ = {"key": (GObject.SignalFlags.RUN_FIRST, None, (int,))}

    def __init__(self):
        super().__init__(focusable=True, accessible_role=Gtk.AccessibleRole.GROUP)
        self.lights = lambda index, t: (0.0, 0.0, 0.0)   # LED colour of a key, 0..1
        self.legends = {}       # key index -> text shown instead of the printed legend
        self.marks = {}         # key index -> cap colour
        self.dead = set()       # keys that cannot be picked
        self.selected = None
        self.paintable = False  # dragging activates every key it crosses
        self.accent = hex_rgba("38e3ed")
        self.spoken = lambda key: key.name
        self._hover, self._cursor, self._stroke = None, KEYS[0].index, None
        self._caps, self._caps_key, self._layouts = None, None, {}

        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self._set_hover(self.key_at(x, y)))
        motion.connect("leave", lambda _c: self._set_hover(None))
        self.add_controller(motion)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._drag_begin)
        drag.connect("drag-update", self._drag_update)
        self.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key_pressed)
        self.add_controller(keys)
        self.connect("notify::has-focus", lambda *_: self.queue_draw())
        self.connect("realize", lambda *_: self.get_root().connect("notify::focus-visible", lambda *_: self.queue_draw()))

    # --- input ---

    def _scale(self):
        s = min(self.get_width() / FULL_W, self.get_height() / FULL_H)
        return s, (self.get_width() - FULL_W * s) / 2, (self.get_height() - FULL_H * s) / 2

    def key_at(self, x, y):
        s, ox, oy = self._scale()
        x, y = (x - ox) / s - SPILL_X - BEZEL + LEFT, (y - oy) / s - SPILL_Y - BEZEL + TOP
        return next((k.index for k in KEYS
                     if k.x <= x < k.x + k.w and k.y <= y < k.y + k.h and k.index not in self.dead), None)

    def _set_hover(self, index):
        if index != self._hover:
            self._hover = index
            key = next((k for k in KEYS if k.index == index), None)
            self.set_tooltip_text(self.spoken(key) if key else None)
            self.queue_draw()

    def _hit(self, index):
        if index is not None and index != self._stroke:
            self._stroke = self._cursor = index
            self.emit("key", index)

    def _drag_begin(self, _g, x, y):
        self.grab_focus()
        self._stroke = None
        self._origin = x, y
        self._hit(self.key_at(x, y))

    def _drag_update(self, _g, dx, dy):
        if self.paintable:
            self._hit(self.key_at(self._origin[0] + dx, self._origin[1] + dy))

    def _key_pressed(self, _c, value, _code, _state):
        if value in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            if self._cursor not in self.dead:
                self.emit("key", self._cursor)
            return True
        step = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}.get(value)
        if step is None:
            return False
        here = next(k for k in KEYS if k.index == self._cursor)
        cx, cy = here.x + here.w / 2, here.y
        if step[0]:
            row = [k for k in KEYS if k.y == here.y and (k.x - here.x) * step[0] > 0]
        else:
            row = [k for k in KEYS if (k.y - here.y) * step[1] > 0]
        if row:
            best = min(row, key=lambda k: (abs(k.y - cy), abs(k.x + k.w / 2 - cx)))
            self._cursor = best.index
            self.update_property([Gtk.AccessibleProperty.LABEL], [self.spoken(best)])
            self.queue_draw()
        return True

    # --- drawing ---

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 520, 860, -1, -1
        height = round((for_size if for_size > 0 else 520) * FULL_H / FULL_W)
        return height, height, -1, -1

    def _layout(self, text, size, width, s):
        key = (text, size, width, s)
        layout = self._layouts.get(key)
        if layout is None:
            layout = self.create_pango_layout(text)
            font = Pango.FontDescription()
            font.set_weight(Pango.Weight.SEMIBOLD)
            font.set_absolute_size(size * s * Pango.SCALE)
            layout.set_font_description(font)
            layout.set_alignment(Pango.Alignment.CENTER)
            layout.set_width(int(width * s * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_height(-2)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            layout.set_line_spacing(0.85)
            self._layouts[key] = layout
        return layout

    def _legend(self, key):
        """Text and size of what is printed on a key."""
        if key.index in self.legends:
            text = self.legends[key.index]
            return text, 13 if len(text) <= 2 else 10
        if len(key.label) == 2 and key.label != "Fn":       # e.g. "1!" is printed as ! over 1
            return f"{key.label[1]}\n{key.label[0]}", 11.5
        text = LEGENDS.get(key.label, key.label)
        return text, 14 if len(text) == 1 else 10.5

    def _boxes(self, s, ox, oy):
        x0, y0 = ox + (SPILL_X + BEZEL) * s, oy + (SPILL_Y + BEZEL) * s
        return {k.index: (x0 + (k.x - LEFT) * s, y0 + (k.y - TOP) * s, k.w * s, k.h * s) for k in KEYS}

    def _shown_cursor(self):
        """The key under the arrow-key cursor, while the window is being used from the keyboard."""
        return self._cursor if self.has_focus() and self.get_root().get_focus_visible() else None

    def _draw_caps(self, boxes, s):
        """The caps rarely change, so they are recorded once and replayed under each animation frame."""
        state = (s, self.get_width(), self.get_height(), self._hover, self.selected, self._shown_cursor(),
                 tuple(sorted((i, c.to_string()) for i, c in self.marks.items())), self.accent.to_string(),
                 len(self.dead))
        if state == self._caps_key:
            return self._caps
        snapshot = Gtk.Snapshot()
        side = hex_rgba("17191d")
        for k in KEYS:
            x, y, w, h = boxes[k.index]
            fill_rounded(snapshot, rect(x, y, w, h), 6 * s, side)
            top = rect(x + 3 * s, y + 1.5 * s, w - 6 * s, h - 7 * s)
            mark = self.marks.get(k.index)
            if mark:
                fill_rounded(snapshot, top, 5 * s, mark)
            elif k.index == self._hover:
                fill_gradient(snapshot, top, 5 * s, hex_rgba("4a4f58"), hex_rgba("3c4048"))
            else:
                fill_gradient(snapshot, top, 5 * s, hex_rgba("363a41"), hex_rgba("2a2d33"))
            ring = self.accent if k.index == self.selected else None
            if k.index == self._shown_cursor() and ring is None:
                ring = rgba(1, 1, 1, 0.75)
            if ring:
                snapshot.append_border(rounded(rect(x - s, y - s, w + 2 * s, h + 2 * s), 7 * s), [2 * s] * 4, [ring] * 4)
        self._caps, self._caps_key = snapshot.to_node(), state
        return self._caps

    def do_snapshot(self, snapshot):
        s, ox, oy = self._scale()
        if s <= 0:
            return
        boxes = self._boxes(s, ox, oy)
        colors = {k.index: self.lights(k.index, self.time) for k in KEYS}
        case = rect(ox + SPILL_X * s, oy + SPILL_Y * s, (WIDTH + 2 * BEZEL) * s, (HEIGHT + 2 * BEZEL) * s)

        # Light falling on the desk around the case.
        snapshot.push_opacity(0.45)
        snapshot.push_blur(20 * s)
        for k in KEYS:
            r, g, b = colors[k.index]
            if r + g + b > 0.03:
                x, y, w, h = boxes[k.index]
                snapshot.append_color(rgba(r, g, b), rect(x - 9 * s, y - 9 * s, w + 18 * s, h + 18 * s))
        snapshot.pop()
        snapshot.pop()

        fill_rounded(snapshot, case, 13 * s, hex_rgba("0a0b0d"))
        snapshot.append_border(rounded(case, 13 * s), [1] * 4, [hex_rgba("31353c")] * 4)

        # Light between the caps.
        snapshot.push_rounded_clip(rounded(case, 13 * s))
        snapshot.push_blur(7 * s)
        for k in KEYS:
            r, g, b = colors[k.index]
            if r + g + b > 0.03:
                x, y, w, h = boxes[k.index]
                snapshot.append_color(rgba(r, g, b), rect(x - 2 * s, y - 2 * s, w + 4 * s, h + 4 * s))
        snapshot.pop()
        snapshot.pop()

        snapshot.append_node(self._draw_caps(boxes, s))

        for k in KEYS:
            x, y, w, h = boxes[k.index]
            text, size = self._legend(k)
            if not text:
                continue
            layout = self._layout(text, size, k.w - 7, s)
            mark = self.marks.get(k.index)
            if mark:
                ink = rgba(0, 0, 0, 0.9) if 0.3 * mark.red + 0.59 * mark.green + 0.11 * mark.blue > 0.45 else rgba(1, 1, 1)
            elif k.index in self.dead:
                ink = hex_rgba("5a5f68")
            else:
                # Shine-through legends: grey when the LED is off, the LED's colour when it is on.
                r, g, b = colors[k.index]
                on = max(r, g, b)
                ink = rgba(*(0.56 * (1 - on) + c * 0.78 + 0.22 * on for c in (r, g, b)))
            point = Graphene.Point().init(x + 3.5 * s, y + (h - 5.5 * s - layout.get_pixel_size()[1]) / 2)
            snapshot.save()
            snapshot.translate(point)
            snapshot.append_layout(layout, ink)
            snapshot.restore()


class ModePreview(Animated):
    """A lighting mode as a small block of dots."""

    COLUMNS, ROWS = 14, 5

    def __init__(self, colors):
        super().__init__(hexpand=True)
        self.colors = colors    # (x, y, t) -> rgb 0..1
        self.time = 1.7         # a moment where every effect is visible

    def do_measure(self, orientation, _for_size):
        size = 84 if orientation == Gtk.Orientation.HORIZONTAL else 32
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        w, h = self.get_width(), self.get_height()
        cw, ch = w / self.COLUMNS, h / self.ROWS
        snapshot.push_rounded_clip(rounded(rect(0, 0, w, h), 5))
        snapshot.append_color(hex_rgba("0a0b0d"), rect(0, 0, w, h))
        for row in range(self.ROWS):
            for col in range(self.COLUMNS):
                r, g, b = self.colors(col / (self.COLUMNS - 1), row / (self.ROWS - 1), self.time)
                snapshot.append_color(rgba(0.1 + 0.9 * r, 0.11 + 0.89 * g, 0.125 + 0.875 * b),
                                      rect(col * cw + 1, row * ch + 1, cw - 2, ch - 2))
        snapshot.pop()


class MacroTimeline(Gtk.Widget):
    """Which keys a macro holds down, and for how long."""

    LANE, GUTTER = 26, 92

    def __init__(self):
        super().__init__(hexpand=True)
        self.lanes, self.total, self.accent = {}, 1, hex_rgba("38e3ed")

    def set_events(self, events):
        self.lanes, now, down = {}, 0, {}
        for pressed, usage, delay in events:
            lane = self.lanes.setdefault(usage, [])
            if pressed:
                down[usage] = now
            elif usage in down:
                lane.append((down.pop(usage), now))
            now += delay
        for usage, start in down.items():
            self.lanes[usage].append((start, now))
        self.total = max(1, now)
        self.queue_resize()

    def do_measure(self, orientation, _for_size):
        size = 240 if orientation == Gtk.Orientation.HORIZONTAL else self.LANE * len(self.lanes)
        return size, size, -1, -1

    def do_snapshot(self, snapshot):
        room = self.get_width() - self.GUTTER
        for row, (usage, bars) in enumerate(self.lanes.items()):
            y = row * self.LANE
            layout = self.create_pango_layout(USAGE_NAMES.get(usage, hex(usage)))
            layout.set_width((self.GUTTER - 12) * Pango.SCALE)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            snapshot.save()
            snapshot.translate(Graphene.Point().init(0, y + (self.LANE - layout.get_pixel_size()[1]) / 2))
            snapshot.append_layout(layout, self.get_color())
            snapshot.restore()
            fill_rounded(snapshot, rect(self.GUTTER, y + 4, room, self.LANE - 8), 5, rgba(1, 1, 1, 0.05))
            for start, end in bars:
                width = max(8, (end - start) / self.total * room)
                x = self.GUTTER + min(room - width, start / self.total * room)
                fill_rounded(snapshot, rect(x, y + 4, width, self.LANE - 8), 5, self.accent)


def mode_light(mode, color, multicolor):
    """A (x, y, t) -> rgb function for a Mode."""
    base = tuple(c / 255 for c in color) if mode.color else None
    multi = multicolor and mode.multicolor
    return lambda x, y, t: light(mode.id, x, y, t, base, multi)
