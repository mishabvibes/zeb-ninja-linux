import queue
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import keys as K  # noqa: E402
from .effects import STEADY  # noqa: E402
from .linuxkeys import FN_CODES, FN_LEGENDS, LIGHT_SETUP, DemoLinuxKeyboard, LinuxKeyboard, is_wired_61  # noqa: E402
from .profile import Profile  # noqa: E402
from .protocol import (CUSTOM_MODE, MAX_DELAY, MAX_MACROS, MEDIA, MODES, MODES_BY_ID, MODIFIERS, MOUSE,  # noqa: E402
                       DemoTransport, Keyboard, KeyboardError, Settings, build_macros, find_device)
from .widgets import SPOTS, KeyboardView, MacroTimeline, ModePreview, hex_rgba, mode_light, rgba  # noqa: E402

APP_ID = "io.github.zebninja.Linux"
VERTICAL = Gtk.Orientation.VERTICAL
SWATCHES = [("Red", "ff2a2a"), ("Orange", "ff7a1a"), ("Yellow", "ffd21f"), ("Green", "3ddc5b"), ("Cyan", "38e3ed"),
            ("Blue", "2f6bff"), ("Purple", "8f4dff"), ("Pink", "ff4fb0"), ("White", "ffffff")]
DEFAULT_ACCENT = (0x38, 0xE3, 0xED)
SHORT = {"Play/Pause": "Play", "Previous": "Prev", "Volume up": "Vol +", "Volume down": "Vol −", "Left click": "L click",
         "Right click": "R click", "Middle click": "M click", "Scroll up": "Scrl ↑", "Scroll down": "Scrl ↓",
         "Button 4": "Btn 4", "Button 5": "Btn 5"}


def describe(action):
    kind = action["type"]
    if kind == "disable":
        return "Disabled"
    if kind == "key":
        name = K.USAGE_NAMES.get(action["usage"], hex(action["usage"]))
        return f"{action['modifier']}+{name}" if action.get("modifier") else name
    if kind == "macro":
        return f"Macro: {action['name']}"
    return action["value"]


def cap_text(action):
    kind = action["type"]
    if kind == "disable":
        return "Off"
    if kind == "macro":
        return action["name"]
    return SHORT.get(describe(action), describe(action))


def from_rgba(c):
    return tuple(round(v * 255) for v in (c.red, c.green, c.blue))


def luminance(rgb):
    lin = [(v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def readable(rgb, target):
    """Lighten a colour until it stands out on the dark window."""
    for _ in range(40):
        if luminance(rgb) >= target:
            break
        rgb = tuple(min(255, round(v + (255 - v) * 0.08) + 1) for v in rgb)
    return rgb


def label(text, *classes, **kw):
    return Gtk.Label(label=text, css_classes=list(classes), **{"xalign": 0, **kw})


def box(*children, spacing=12, vertical=False, **kw):
    b = Gtk.Box(spacing=spacing, orientation=VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, **kw)
    for child in children:
        b.append(child)
    return b


class Choices:
    """A set of toggle buttons where exactly one is active."""

    def __init__(self, container, items, css, on_pick):
        self.buttons, self.on_pick, self.busy = {}, on_pick, False
        first = None
        for value, text in items:
            b = Gtk.ToggleButton(label=text, css_classes=["flat", css] if css else ["flat"])
            b.set_group(first)
            first = first or b
            b.connect("toggled", self._toggled, value)
            container.append(b)
            self.buttons[value] = b

    def _toggled(self, b, value):
        if b.get_active() and not self.busy:
            self.on_pick(value)

    def set(self, value):
        self.busy = True
        self.buttons[value].set_active(True)
        self.busy = False


class Window(Adw.ApplicationWindow):
    def __init__(self, app, demo):
        # The wired 61 stores nothing: Linux changes its keys, and its lighting is out of reach.
        self.wired_61 = is_wired_61(find_device)
        super().__init__(application=app, title="ZEB-Max Ninja 61" if self.wired_61 else "ZEB-Max Ninja 61W",
                         default_width=1040, default_height=760)
        self.set_size_request(820, 560)
        self.demo = (DemoLinuxKeyboard() if self.wired_61 else DemoTransport()) if demo else None
        self.settings = Settings()      # what the keyboard has, as far as we know
        self.draft = Settings()         # what the window shows
        self.colors_changed = self.keys_changed = False
        self.recording = None
        self.loading = self.closed = False
        self.layer_index, self.kind, self.selected, self.macro = 0, "default", None, None
        try:
            self.profile, load_error = Profile.load(), None
        except (OSError, ValueError, TypeError) as e:
            self.profile, load_error = Profile(), e
        self.accent_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(self.get_display(), self.accent_css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self.jobs = queue.Queue()
        threading.Thread(target=self.worker, daemon=True).start()

        self.board = KeyboardView()
        self.board.connect("key", lambda _b, index: self.key_picked(index))
        self.stack = Adw.ViewStack(vexpand=True)
        pages = [("light", "Lighting", "display-brightness-symbolic", self.lighting_page),
                 ("keys", "Keys", "input-keyboard-symbolic", self.keys_page),
                 ("macros", "Macros", "media-playlist-repeat-symbolic", self.macros_page),
                 ("settings", "Settings", "emblem-system-symbolic", self.settings_page)]
        if self.wired_61:
            pages = [*pages[1:3], ("shortcuts", "Lighting", "display-brightness-symbolic", self.wired_light_page), pages[3]]
        for name, title, icon, build in pages:
            self.stack.add_titled_with_icon(build(), name, title, icon)
        self.stack.connect("notify::visible-child", lambda *_: self.page_changed())

        self.status_label = label("Connecting…")
        self.status = box(Gtk.Box(css_classes=["dot"], valign=Gtk.Align.CENTER), self.status_label, spacing=7,
                          css_classes=["status"], valign=Gtk.Align.CENTER)
        header = Adw.HeaderBar(title_widget=Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE))
        header.pack_start(self.status)
        self.spinner = Gtk.Spinner()
        header.pack_end(self.spinner)
        self.banner = Adw.Banner(button_label="Try again")
        self.banner.connect("button-clicked", lambda *_: self.refresh())

        self.apply_note = label("", "quiet", hexpand=True, wrap=True)
        self.apply_button = Gtk.Button(label="Apply" if self.wired_61 else "Apply to keyboard", css_classes=["apply"],
                                       valign=Gtk.Align.CENTER)
        self.apply_button.connect("clicked", lambda *_: self.apply())
        self.apply_bar = box(self.apply_note, self.apply_button, spacing=18, css_classes=["applybar"])

        self.toasts = Adw.ToastOverlay(child=box(Adw.Clamp(child=self.board, maximum_size=860), self.stack, spacing=0,
                                                 vertical=True))
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        view.add_bottom_bar(self.apply_bar)
        self.set_content(view)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, _v, code, _s: self.record(code, True))
        keys.connect("key-released", lambda _c, _v, code, _s: self.record(code, False))
        self.add_controller(keys)
        self.connect("notify::is-active", lambda *_: self.focus_changed())
        self.connect("close-request", self.on_close)
        self.connect("map", lambda *_: self.set_focus_visible(False))   # no focus ring until Tab is pressed

        self.show_settings()
        self.refresh_macros()
        self.page_changed()
        if load_error:
            self.toast(f"Could not read the saved profile: {load_error}")
        self.refresh()

    # --- talking to the keyboard (one job at a time, off the UI thread) ---

    def worker(self):
        while True:
            job, done, failed = self.jobs.get()
            try:
                with (self.demo or LinuxKeyboard()) if self.wired_61 else Keyboard(self.demo) as kb:
                    result, error = job(kb), None
            except KeyboardError as e:
                result, error = None, str(e)
            except Exception as e:      # keep the worker alive and show what broke
                result, error = None, f"Unexpected error: {e!r}"
            GLib.idle_add(self.finished, done, failed, result, error)

    def submit(self, job, done, failed=None):
        self.spinner.start()
        self.jobs.put((job, done, failed))

    def finished(self, done, failed, result, error):
        if self.closed:
            return False
        if self.jobs.empty():
            self.spinner.stop()
        self.banner.set_title(error or "")
        self.banner.set_revealed(bool(error))
        self.status.set_css_classes(["status", "off" if error else "on"])
        self.status_label.set_text(("Not ready" if self.wired_61 else "Not connected") if error else "Demo keyboard" if self.demo else "Connected")
        if not error:
            done(result)
        elif failed:
            failed()
        return False

    def refresh(self):
        def done(settings):
            untouched = self.draft == self.settings
            self.settings = settings
            if untouched:
                self.draft = Settings(**vars(settings))
            self.show_settings()
        self.submit(lambda kb: kb.read_settings(), done)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=3))

    def sent(self, text):
        self.toast("Demo mode: nothing was sent to your keyboard" if self.demo else text)

    def save(self):
        try:
            self.profile.save()
        except OSError as e:
            self.toast(f"Could not save the profile: {e.strerror}")

    def on_close(self, *_):
        self.closed = True
        return False

    def focus_changed(self):
        if not self.is_active():
            self.stop_recording()
        self.update_board()

    # --- the shared keyboard and the bar below ---

    def page_changed(self):
        self.stop_recording()
        self.update_board()
        self.update_apply_bar()
        if self.wired_61:
            self.show_wired_light()

    def key_picked(self, index):
        page = self.stack.get_visible_child_name()
        if page == "light" and self.draft.mode == CUSTOM_MODE:
            self.paint_key(index)
        elif page == "keys":
            self.selected = index
            self.show_key()
            self.update_board()

    def update_board(self):
        """Point the keyboard at whatever the current page is about."""
        b, page = self.board, self.stack.get_visible_child_name()
        b.legends, b.marks, b.dead, b.selected, b.paintable = {}, {}, set(), None, False
        b.spoken = lambda key: key.name
        b.lights = lambda index, t: (0.0, 0.0, 0.0)
        accent, playing = b.accent, False
        if page == "light":
            mode, level = MODES_BY_ID[self.draft.mode], self.draft.brightness / 255
            if mode.id == CUSTOM_MODE:
                colors = {int(i): tuple(c / 255 * level for c in rgb) for i, rgb in self.profile.colors.items()}
                b.lights = lambda index, t: colors.get(index, (0.0, 0.0, 0.0))
                b.paintable = True
            else:
                f = mode_light(mode, self.draft.color, self.draft.multicolor)
                b.lights = lambda index, t: tuple(c * level for c in f(*SPOTS[index], t))
                b.rate = 0.35 + 0.35 * self.draft.speed if mode.speed else 1.0
                playing = mode.id not in STEADY
        elif page == "keys":
            actions = self.layer_actions()
            b.dead = {k.index for k in K.KEYS if k.usage == K.FN_USAGE}
            if self.wired_61 and self.layer_index:
                b.dead = {k.index for k in K.KEYS if k.index not in FN_CODES}
                b.legends = dict(FN_LEGENDS)
            b.selected = self.selected
            for index, action in actions.items():
                b.legends[int(index)] = cap_text(action)
                b.marks[int(index)] = hex_rgba("4b3034") if action["type"] == "disable" else accent
            b.spoken = lambda key: (f"{key.name}: {describe(actions[str(key.index)])}" if str(key.index) in actions
                                    else f"{key.name}: default")
        elif page == "macros":
            used = {e[1] for e in self.profile.macros.get(self.macro, [])}
            lit = self.held if self.recording is not None else used
            for k in K.KEYS:
                if k.usage in lit:
                    b.marks[k.index] = accent
        elif page == "shortcuts":
            for name in ("fn", "p", "\\", "[", "]", ";", "'"):
                b.marks[K.BY_NAME[name].index] = accent
        elif page == "settings":
            names = [n for on, group in ((self.settings.lock_win, ["win"]), (self.settings.lock_alt_tab, ["lalt", "tab"]),
                                         (self.settings.lock_alt_f4, ["lalt", "4"])) if on for n in group]
            b.marks = {K.BY_NAME[n].index: hex_rgba("a8322f") for n in names}
        b.set_playing(playing and self.is_active())
        b.queue_draw()

    def update_apply_bar(self):
        page = self.stack.get_visible_child_name()
        self.apply_bar.set_visible(page not in ("settings", "shortcuts"))
        if page == "light":
            changed = self.colors_changed or self.draft != self.settings
            text = ("Changes not on the keyboard yet." if changed else "" if self.draft.mode in STEADY else
                    "The preview is approximate; the keyboard runs its own animation.")
        else:
            changed = self.keys_changed
            if self.wired_61:
                text = ("Changes not in use yet. " if changed else "") + "Key changes and macros work on this computer only."
            else:
                text = ("Changes not on the keyboard yet. " if changed else "") + \
                    "Applying replaces every key assignment and macro stored in the keyboard."
        self.apply_note.set_text(text)
        self.apply_button.set_css_classes(["apply", "suggested-action"] if changed else ["apply"])

    def update_accent(self):
        mode = MODES_BY_ID[self.draft.mode]
        single = mode.color and not self.draft.multicolor
        rgb = self.draft.color if single else DEFAULT_ACCENT
        fill, text = readable(rgb, 0.12), readable(rgb, 0.3)
        ink = "black" if luminance(fill) > 0.18 else "white"
        self.accent_css.load_from_string(
            "@define-color accent_bg_color rgb(%d,%d,%d); @define-color accent_fg_color %s;"
            "@define-color accent_color rgb(%d,%d,%d);" % (*fill, ink, *text))
        self.board.accent = self.timeline.accent = rgba(*(c / 255 for c in fill))
        self.timeline.queue_draw()

    def apply(self):
        if self.stack.get_visible_child_name() == "light":
            self.apply_light()
        else:
            self.stop_recording()
            self.apply_keys()

    @staticmethod
    def page(child):
        child.set_margin_top(8)
        child.set_margin_bottom(24)
        child.set_margin_start(24)
        child.set_margin_end(24)
        return Gtk.ScrolledWindow(child=Adw.Clamp(child=child, maximum_size=900, tightening_threshold=900),
                                  hscrollbar_policy=Gtk.PolicyType.NEVER)

    # --- lighting ---

    def lighting_page(self):
        tiles = Gtk.FlowBox(homogeneous=True, min_children_per_line=7, max_children_per_line=7, row_spacing=8,
                            column_spacing=8, selection_mode=Gtk.SelectionMode.NONE)
        self.tiles, self.previews, first = {}, {}, None
        for mode in MODES:
            preview = ModePreview(self.preview_colors(mode))
            tile = Gtk.ToggleButton(css_classes=["flat", "tile"],
                                    child=box(preview, label(mode.name, xalign=0.5, ellipsize=3), spacing=5, vertical=True))
            tile.set_group(first)
            first = first or tile
            tile.connect("toggled", lambda b, m=mode: b.get_active() and self.change_light(mode=m.id))
            if mode.id not in STEADY:
                hover = Gtk.EventControllerMotion()
                hover.connect("enter", lambda _c, _x, _y, p=preview: p.set_playing(True))
                hover.connect("leave", lambda _c, p=preview: p.set_playing(False))
                tile.add_controller(hover)
            tiles.append(tile)
            tile.get_parent().set_focusable(False)
            self.tiles[mode.id], self.previews[mode.id] = tile, preview

        self.brightness, self.brightness_value, bright = self.slider("Brightness", 100)
        self.speed, self.speed_value, self.speed_panel = self.slider("Speed", 4)
        self.brightness.connect("value-changed", lambda s: self.change_light(brightness=round(s.get_value() * 2.55)))
        self.speed.connect("value-changed", lambda s: self.change_light(speed=round(s.get_value())))

        # Colour: "multi", "off" (custom mode only) or an (r, g, b).
        self.brush = DEFAULT_ACCENT
        self.swatches, row = {}, box(spacing=4)
        items = [("multi", "Multicolour", "multi"), ("off", "Off", "unlit")]
        items += [(tuple(bytes.fromhex(h)), name, h) for name, h in SWATCHES]
        css = "".join(f".swatch.c{h} {{ background: #{h}; }}" for _, h in SWATCHES)
        provider = Gtk.CssProvider()
        provider.load_from_string(css)
        Gtk.StyleContext.add_provider_for_display(self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        first = None
        for value, name, cls in items:
            b = Gtk.ToggleButton(css_classes=["swatch", cls if isinstance(value, str) else f"c{cls}"], tooltip_text=name,
                                 valign=Gtk.Align.CENTER)
            b.update_property([Gtk.AccessibleProperty.LABEL], [name])
            b.set_group(first)
            first = first or b
            b.connect("toggled", lambda b, v=value: b.get_active() and self.pick_brush(v))
            row.append(b)
            self.swatches[value] = b
        self.any_color = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False, title="Choose a colour"),
                                               valign=Gtk.Align.CENTER, tooltip_text="Choose another colour")
        self.any_color.connect("notify::rgba", lambda b, _p: self.pick_brush(from_rgba(b.get_rgba())))
        row.append(self.any_color)
        self.color_note = label("", "quiet", hexpand=True, xalign=1, ellipsize=3)
        self.swatch_row = row
        fills = box(spacing=6, homogeneous=True)
        for text, on in (("Fill all", True), ("Clear all", False)):
            b = Gtk.Button(label=text, css_classes=["choice"])
            b.connect("clicked", lambda _b, on=on: self.fill(on))
            fills.append(b)
        self.fill_panel = box(label("Every key", "name"), fills, spacing=8, vertical=True, css_classes=["panel"])
        color = box(box(label("Colour", "name"), self.color_note), row, spacing=10, vertical=True, css_classes=["panel"])
        rest = box(bright, self.speed_panel, self.fill_panel, homogeneous=True, hexpand=True)
        return self.page(box(tiles, box(color, rest), vertical=True))

    @staticmethod
    def slider(title, upper):
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, upper, 1)
        scale.set_draw_value(False)
        scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
        scale.set_round_digits(0)
        value = label("", "value", hexpand=True, xalign=1)
        return scale, value, box(box(label(title, "name"), value), scale, spacing=4, vertical=True, css_classes=["panel"])

    def preview_colors(self, mode):
        """Colours for a mode's tile, following the colour that is currently picked."""
        if mode.id == CUSTOM_MODE:
            def painted(x, y, _t):
                index = min(SPOTS, key=lambda i: (SPOTS[i][0] - x) ** 2 + (SPOTS[i][1] - y) ** 2)
                return tuple(c / 255 for c in self.profile.colors.get(str(index), (0, 0, 0)))
            return painted
        return lambda x, y, t: mode_light(mode, self.draft.color, self.draft.multicolor)(x, y, t)

    def show_settings(self):
        """Load the draft into the controls."""
        s = self.draft
        self.loading = True
        for row, name in self.lock_rows:
            row.set_active(getattr(self.settings, name))
        if self.wired_61:
            self.loading = False
            self.update_accent()
            self.update_board()
            return
        if s.mode not in MODES_BY_ID:
            s.mode = MODES[0].id
        self.tiles[s.mode].set_active(True)
        self.brightness.set_value(round(s.brightness / 2.55))
        self.speed.set_value(s.speed)
        self.loading = False
        self.light_changed()

    def change_light(self, **values):
        if self.loading:
            return
        for name, value in values.items():
            setattr(self.draft, name, value)
        self.light_changed()

    def light_changed(self):
        mode, s = MODES_BY_ID[self.draft.mode], self.draft
        custom = mode.id == CUSTOM_MODE
        self.brightness_value.set_text(f"{round(self.brightness.get_value())}%")
        self.speed_value.set_text(f"{s.speed + 1} of 5" if mode.speed else "Not moving")
        self.speed_panel.set_sensitive(mode.speed)
        self.color_note.set_text("Click or drag across the keys to paint" if custom else
                                 "" if mode.color else "This mode uses its own colours")
        self.swatch_row.set_sensitive(custom or mode.color)
        self.fill_panel.set_visible(custom)
        self.speed_panel.set_visible(not custom)
        self.swatches["multi"].set_visible(not custom)
        self.swatches["off"].set_visible(custom)
        current = self.brush if custom else "multi" if s.multicolor else tuple(s.color)
        self.loading = True
        if current in self.swatches:
            self.swatches[current].set_active(True)
        else:
            for b in self.swatches.values():
                b.set_active(False)
        self.any_color.set_rgba(rgba(*(c / 255 for c in (s.color if isinstance(current, str) else current))))
        self.loading = False
        self.update_accent()
        for preview in self.previews.values():
            preview.queue_draw()
        self.update_board()
        self.update_apply_bar()

    def pick_brush(self, value):
        if self.loading:
            return
        if self.draft.mode == CUSTOM_MODE:
            self.brush = value
            self.light_changed()
        elif value == "multi":
            self.change_light(multicolor=True)
        elif value != "off":
            self.change_light(multicolor=False, color=value)

    def paint_key(self, index):
        if self.brush == "off":
            self.profile.colors.pop(str(index), None)
        else:
            self.profile.colors[str(index)] = list(self.brush)
        self.colors_edited()

    def fill(self, on):
        on = on and self.brush != "off"
        self.profile.colors = {str(k.index): list(self.brush) for k in K.KEYS} if on else {}
        self.colors_edited()

    def colors_edited(self):
        self.colors_changed = True
        self.previews[CUSTOM_MODE].queue_draw()
        self.save()
        self.update_board()
        self.update_apply_bar()

    def apply_light(self):
        s, colors = Settings(**vars(self.draft)), dict(self.profile.colors)

        def done(_):
            self.settings, self.colors_changed = s, False
            self.update_apply_bar()
            self.sent("Lighting applied")
        self.submit(lambda kb: kb.write_custom(s, colors) if s.mode == CUSTOM_MODE else kb.write_settings(s), done)

    IDLE = [(0, "Never"), (5, "After 5 seconds"), (30, "After 30 seconds"), (60, "After 1 minute"),
            (300, "After 5 minutes"), (900, "After 15 minutes")]

    def wired_light_page(self):
        """On the wired 61, a computer can only turn the light off and on, so also show the shortcuts for the rest."""
        self.wired_light = Adw.PreferencesGroup(title="From this computer")
        self.light_row = Adw.ActionRow(title="Light")
        self.light_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.light_button.connect("clicked", lambda *_: self.switch_light())
        self.light_row.add_suffix(self.light_button)
        self.idle_row = Adw.ComboRow(title="Turn off when not typing", subtitle="Any key brings it back in the same mode. "
                                     "It stays on while Caps Lock is on.")
        self.idle_row.connect("notify::selected", self.idle_picked)
        self.idle, self.idle_values = None, []
        for row in (self.light_row, self.idle_row):
            self.wired_light.add(row)
        self.light_on, self.light_busy = True, False
        GLib.timeout_add(500, self.show_wired_light)

        group = Adw.PreferencesGroup(title="On the keyboard", description="Hold Fn and press one of the highlighted keys. "
                                     "The colours are fixed.")
        for title, shortcut in (("Next lighting mode", "Fn  +  \\"), ("Lights on or off", "Fn  +  P"),
                                ("Dimmer, brighter", "Fn  +  [    Fn  +  ]"), ("Slower, faster", "Fn  +  ;    Fn  +  '")):
            row = Adw.ActionRow(title=title)
            row.add_suffix(label(shortcut, "name"))
            group.add(row)
        return self.page(box(self.wired_light, group, spacing=24, vertical=True))

    def show_wired_light(self):
        """Keep the page up to date: the light also changes by itself."""
        if self.closed:
            return False
        if self.stack.get_visible_child_name() == "shortcuts" and not self.light_busy:
            state, ready, idle = (self.demo or LinuxKeyboard).light()
            self.light_on = state != "off"
            self.light_row.set_subtitle({"on": "On", "off": "Off until you press a key"}.get(state, ""))
            self.light_button.set_label("Turn off" if self.light_on else "Turn on")
            self.wired_light.set_description(None if ready else LIGHT_SETUP)
            for row in (self.light_row, self.idle_row):
                row.set_sensitive(ready)
            if idle != self.idle:
                self.show_idle(idle)
        return True

    def show_idle(self, seconds):
        """Select a time in the list, adding it if it was set on the command line."""
        self.idle, choices = seconds, dict(self.IDLE)
        choices.setdefault(seconds, f"After {seconds} seconds")
        self.light_busy = True
        self.idle_values = sorted(choices)
        self.idle_row.set_model(Gtk.StringList.new([choices[value] for value in self.idle_values]))
        self.idle_row.set_selected(self.idle_values.index(seconds))
        self.light_busy = False

    def light_job(self, job, text):
        """Run a light change. What goes wrong with the light alone is no reason to call the keyboard not ready."""
        self.light_busy = True

        def attempt(kb):
            try:
                job(kb)
            except KeyboardError as e:
                return str(e)

        def done(problem):
            self.light_busy, self.idle = False, None
            self.show_wired_light()
            self.toast(problem) if problem else self.sent(text)

        self.submit(attempt, done, lambda: done("The light was not changed"))

    def switch_light(self):
        on = not self.light_on
        self.light_job(lambda kb: kb.switch_light(on), "Light on" if on else "Light off until you press a key")

    def idle_picked(self, *_):
        if self.light_busy or self.idle_row.get_selected() >= len(self.idle_values):
            return
        seconds = self.idle_values[self.idle_row.get_selected()]
        self.light_job(lambda kb: kb.set_light_idle(seconds), "The light turns off when you stop typing" if seconds else
                       "The light stays on")

    # --- keys ---

    KINDS = [("default", "Default"), ("key", "Key"), ("media", "Media"), ("mouse", "Mouse"), ("macro", "Macro"),
             ("disable", "Off")]
    REPEATS = [("times", "Play a set number of times"), ("hold", "Repeat while the key is held"),
               ("any", "Repeat until any key is pressed")]

    def keys_page(self):
        layers = box(spacing=2, css_classes=["segments"], halign=Gtk.Align.CENTER)
        self.layer_choice = Choices(layers, [(0, "Normal"), (1, "With Fn" if self.wired_61 else "While holding Fn")], None, self.pick_layer)
        self.layer_choice.set(0)

        self.key_title = label("", "title-3")
        self.key_now = label("", "quiet", valign=Gtk.Align.END, margin_bottom=2)
        kinds = box(spacing=2, css_classes=["segments"], halign=Gtk.Align.START)
        self.kind_choice = Choices(kinds, self.KINDS, None, self.pick_kind)

        self.usages = list(K.USAGES)
        self.usage_drop = Gtk.DropDown(model=Gtk.StringList.new(self.usages), enable_search=True,
                                       expression=Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.usage_drop.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        self.mods = [None, *MODIFIERS]
        self.mod_drop = Gtk.DropDown.new_from_strings(["No modifier", *MODIFIERS])
        self.macro_drop = Gtk.DropDown.new_from_strings([])
        self.repeat_drop = Gtk.DropDown.new_from_strings([t for _, t in self.REPEATS])
        self.count_spin = Gtk.SpinButton.new_with_range(1, 255, 1)
        self.count_box = box(self.count_spin, label("times", "quiet"), spacing=8)
        for drop in (self.usage_drop, self.mod_drop, self.macro_drop, self.repeat_drop):
            drop.connect("notify::selected", lambda *_: self.key_edited())
        self.count_spin.connect("value-changed", lambda *_: self.key_edited())

        def chips(values):
            row = box(spacing=6)
            return row, Choices(row, [(v, v) for v in values], "choice", lambda _v: self.key_edited())

        media, self.media_choice = chips(MEDIA)
        mouse, self.mouse_choice = chips(MOUSE)
        self.kind_stack = Gtk.Stack(vhomogeneous=False, transition_type=Gtk.StackTransitionType.CROSSFADE)
        for name, child in (
                ("default", label("Does what is printed on the key.", "quiet")),
                ("disable", label("Pressing this key does nothing.", "quiet")),
                ("key", box(self.mod_drop, label("+", "quiet"), self.usage_drop, spacing=8)),
                ("media", media), ("mouse", mouse),
                ("macro", box(self.macro_drop, self.repeat_drop, self.count_box, spacing=8))):
            child.set_halign(Gtk.Align.START)
            self.kind_stack.add_named(child, name)
        self.key_editor = box(box(self.key_title, self.key_now), kinds, self.kind_stack, spacing=14, vertical=True,
                              css_classes=["panel"])
        self.key_hint = box(label("Pick a key on the keyboard to change what it does.", "quiet", xalign=0.5, hexpand=True),
                            css_classes=["panel"])
        return self.page(box(layers, self.key_hint, self.key_editor, spacing=16, vertical=True))

    def layer_actions(self):
        return self.profile.layers[self.layer_index]

    def pick_layer(self, index):
        self.layer_index = index
        if self.wired_61 and index and self.selected not in FN_CODES:
            self.selected = None
        self.show_key()
        self.update_board()

    def show_key(self):
        """Load the selected key's action into the editor."""
        self.key_editor.set_visible(self.selected is not None)
        self.key_hint.set_visible(self.selected is None)
        if self.selected is None:
            return
        a = self.layer_actions().get(str(self.selected), {"type": "default"})
        self.kind = a["type"]
        self.loading = True
        if self.kind == "key":
            self.usage_drop.set_selected(self.usages.index(K.USAGE_NAMES[a["usage"]]))
            self.mod_drop.set_selected(self.mods.index(a.get("modifier")))
        elif self.kind == "media":
            self.media_choice.set(a["value"])
        elif self.kind == "mouse":
            self.mouse_choice.set(a["value"])
        elif self.kind == "macro":
            self.macro_drop.set_selected(list(self.profile.macros).index(a["name"]))
            self.repeat_drop.set_selected([r for r, _ in self.REPEATS].index(a["repeat"]))
            self.count_spin.set_value(a["count"])
        self.loading = False
        self.show_key_summary(a)

    def show_key_summary(self, action):
        self.kind_choice.set(self.kind)
        self.kind_stack.set_visible_child_name(self.kind)
        self.count_box.set_visible(self.repeat_drop.get_selected() == 0)
        name = K.BY_INDEX[self.selected].name
        self.key_title.set_text(f"Fn + {name}" if self.layer_index else name)
        self.key_now.set_text("" if action["type"] == "default" else describe(action))

    def pick_kind(self, kind):
        if kind == "macro" and not self.profile.macros:
            self.toast("Record a macro first, on the Macros page")
            self.kind_choice.set(self.kind)
            return
        self.kind = kind
        self.loading = True
        for choice in (self.media_choice, self.mouse_choice):
            if not any(b.get_active() for b in choice.buttons.values()):
                choice.set(next(iter(choice.buttons)))
        if kind == "key":       # start from the key itself rather than an arbitrary one
            usage = K.BY_INDEX[self.selected].usage
            self.usage_drop.set_selected(self.usages.index(K.USAGE_NAMES[usage]))
            self.mod_drop.set_selected(0)
        self.loading = False
        self.key_edited()

    def key_edited(self):
        if self.loading or self.selected is None:
            return
        action = {"type": self.kind}
        if self.kind == "key":
            action.update(usage=K.USAGES[self.usages[self.usage_drop.get_selected()]],
                          modifier=self.mods[self.mod_drop.get_selected()])
        elif self.kind in ("media", "mouse"):
            choice = self.media_choice if self.kind == "media" else self.mouse_choice
            action["value"] = next(v for v, b in choice.buttons.items() if b.get_active())
        elif self.kind == "macro":
            action.update(name=list(self.profile.macros)[self.macro_drop.get_selected()],
                          repeat=self.REPEATS[self.repeat_drop.get_selected()][0],
                          count=int(self.count_spin.get_value()))
        if self.kind == "default":
            self.layer_actions().pop(str(self.selected), None)
        else:
            self.layer_actions()[str(self.selected)] = action
        self.show_key_summary(action)
        self.keys_edited()

    def keys_edited(self):
        self.keys_changed = True
        self.save()
        self.update_board()
        self.update_apply_bar()

    def apply_keys(self):
        layers = tuple(dict(layer) for layer in self.profile.layers)
        macros = {name: [list(e) for e in events] for name, events in self.profile.macros.items()}

        def done(_):
            self.keys_changed = False
            self.update_apply_bar()
            self.sent("Keys and macros applied")
        self.submit(lambda kb: kb.write_keymap(layers, macros), done)

    # --- macros ---

    def macros_page(self):
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New macro", css_classes=["flat", "circular"])
        add.connect("clicked", lambda *_: self.add_macro())
        self.macro_list = box(spacing=2, vertical=True)
        side = box(box(label("Macros", "name", hexpand=True), add), self.macro_list, spacing=8, vertical=True,
                   css_classes=["panel"], valign=Gtk.Align.START, hexpand=False)
        side.set_size_request(220, -1)

        self.macro_name = Gtk.EditableLabel(css_classes=["title-3"], halign=Gtk.Align.START, hexpand=True,
                                            valign=Gtk.Align.CENTER, tooltip_text="Click to rename")
        self.macro_name.connect("notify::editing", lambda e, _p: e.get_editing() or self.rename_macro(e.get_text()))
        self.record_button = Gtk.Button(label="Record", css_classes=["record"], valign=Gtk.Align.CENTER)
        self.record_button.connect("clicked", lambda *_: self.toggle_recording())
        delete = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete macro", css_classes=["flat", "circular"],
                            valign=Gtk.Align.CENTER)
        delete.connect("clicked", lambda *_: self.delete_macro(self.macro))
        self.macro_summary = label("", "quiet")
        self.timeline = MacroTimeline()
        self.steps = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.steps_expander = Gtk.Expander(label="Edit steps and delays", child=self.steps)
        self.steps.set_margin_top(10)
        self.macro_editor = box(box(self.macro_name, self.record_button, delete), self.macro_summary, self.timeline,
                                self.steps_expander, spacing=12, vertical=True, hexpand=True, css_classes=["panel"],
                                valign=Gtk.Align.START)
        self.macro_hint = box(label("Add a macro, then record the keys you want it to press.", "quiet", xalign=0.5,
                                    hexpand=True), css_classes=["panel"], hexpand=True, valign=Gtk.Align.START)
        return self.page(box(side, self.macro_editor, self.macro_hint))

    def refresh_macros(self):
        names = list(self.profile.macros)
        if self.macro not in names:
            self.macro = names[0] if names else None
        while child := self.macro_list.get_first_child():
            self.macro_list.remove(child)
        self.macro_choice = Choices(self.macro_list, [(n, n) for n in names], "macro-item", self.pick_macro)
        for b in self.macro_choice.buttons.values():
            b.get_child().set_xalign(0)
            b.get_child().set_ellipsize(3)
        if self.macro:
            self.macro_choice.set(self.macro)
        self.loading = True
        self.macro_drop.set_model(Gtk.StringList.new(names))
        self.loading = False
        self.show_key()
        self.show_macro()

    def show_macro(self):
        """Load the current macro into the editor."""
        self.macro_editor.set_visible(self.macro is not None)
        self.macro_hint.set_visible(self.macro is None)
        while row := self.steps.get_first_child():
            self.steps.remove(row)
        if self.macro is None:
            return
        self.macro_name.set_text(self.macro)
        events = self.profile.macros[self.macro]
        self.show_timeline(events)
        self.steps_expander.set_visible(bool(events))
        for i, (pressed, usage, delay) in enumerate(events):
            row = Adw.SpinRow.new_with_range(1, MAX_DELAY, 1)
            row.set_title(f"{'Press' if pressed else 'Release'} {K.USAGE_NAMES.get(usage, hex(usage))}")
            row.set_subtitle("then wait, in ms")
            row.set_value(delay)
            row.connect("notify::value", self.delay_edited, i)
            delete = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete step", css_classes=["flat"],
                                valign=Gtk.Align.CENTER)
            delete.connect("clicked", lambda _b, n=i: self.delete_event(n))
            row.add_suffix(delete)
            self.steps.append(row)
        self.update_board()

    def show_timeline(self, events):
        if self.recording is not None:
            text = "Recording. Press the keys, then click Stop."
        elif events:
            count, seconds = len(events), sum(e[2] for e in events) / 1000
            text = f"{count} step{'s' if count != 1 else ''}, {seconds:.2f} s"
        else:
            text = "Empty. Click Record, press the keys, then click Stop."
        self.macro_summary.set_text(text)
        self.timeline.set_events(events)
        self.timeline.set_visible(bool(events))

    def pick_macro(self, name):
        self.stop_recording()
        self.macro = name
        self.show_macro()

    def add_macro(self):
        self.stop_recording()
        if not self.wired_61 and len(self.profile.macros) >= MAX_MACROS:
            self.toast(f"The keyboard holds at most {MAX_MACROS} macros")
            return
        n = 1
        while f"Macro {n}" in self.profile.macros:
            n += 1
        self.macro = f"Macro {n}"
        self.profile.macros[self.macro] = []
        self.refresh_macros()
        self.keys_edited()

    def rename_macro(self, new):
        old, new = self.macro, new.strip()
        if old is None or new == old:
            return
        if not new or new in self.profile.macros:
            self.toast("Choose a name that is not already in use")
            self.macro_name.set_text(old)
            return
        for layer, index in self.profile.macro_users(old):
            layer[index]["name"] = new
        self.profile.macros = {new if n == old else n: e for n, e in self.profile.macros.items()}
        self.macro = new
        self.refresh_macros()
        self.save()     # names are not stored in the keyboard, so there is nothing to apply

    def delete_macro(self, name):
        self.stop_recording()
        for layer, index in self.profile.macro_users(name):
            del layer[index]
        del self.profile.macros[name]
        self.refresh_macros()
        self.keys_edited()

    def delay_edited(self, row, _spec, i):
        events = self.profile.macros[self.macro]
        events[i][2] = int(row.get_value())
        self.show_timeline(events)
        self.keys_edited()

    def delete_event(self, i):
        del self.profile.macros[self.macro][i]
        self.show_macro()
        self.keys_edited()

    def toggle_recording(self):
        if self.recording is not None:
            self.stop_recording()
            return
        self.recording, self.last_event, self.held = [], None, set()
        self.record_button.set_label("Stop")
        self.record_button.add_css_class("live")
        self.steps_expander.set_visible(False)
        self.show_timeline(self.recording)
        self.update_board()

    def record(self, keycode, pressed):
        """Returns True while recording so keys don't also operate the window."""
        if self.recording is None:
            return False
        usage = K.EVDEV_TO_USAGE.get(keycode - 8)
        if usage is None or pressed == (usage in self.held):    # unknown key, or auto-repeat
            return True
        (self.held.add if pressed else self.held.discard)(usage)
        now = time.monotonic()
        if self.recording:
            self.recording[-1][2] = max(1, min(31000, round((now - self.last_event) * 1000)))
        self.recording.append([pressed, usage, 1])
        self.last_event = now
        self.show_timeline(self.recording)
        self.update_board()
        return True

    def stop_recording(self):
        if self.recording is None:
            return
        events, self.recording = self.recording, None
        # Release anything still down, or the macro would leave the key stuck.
        events += [[False, usage, 1] for usage in sorted(self.held)]
        self.record_button.set_label("Record")
        self.record_button.remove_css_class("live")
        if events:
            old = self.profile.macros[self.macro]
            self.profile.macros[self.macro] = events
            try:
                if not self.wired_61:
                    build_macros(list(self.profile.macros.values()))
                self.keys_edited()
            except KeyboardError as e:
                self.profile.macros[self.macro] = old
                self.toast(str(e))
        self.show_macro()

    # --- settings ---

    def settings_page(self):
        locks = Adw.PreferencesGroup(title="Block keys", description="Combinations the keyboard should not send, "
                                     "so they can't interrupt a game")
        self.lock_rows = []
        for title, name in (("Windows key", "lock_win"), ("Alt + Tab", "lock_alt_tab"), ("Alt + F4", "lock_alt_f4")):
            row = Adw.SwitchRow(title=title)
            row.connect("notify::active", self.lock_changed, name)
            locks.add(row)
            self.lock_rows.append((row, name))
        reset = Adw.PreferencesGroup(title="Start over" if self.wired_61 else "Factory settings")
        row = Adw.ActionRow(title="Undo all key changes", subtitle="Every key does what is printed on it. Macros are kept.") \
            if self.wired_61 else \
            Adw.ActionRow(title="Restore the keyboard", subtitle="Erases the lighting, keys and macros stored in it")
        button = Gtk.Button(label="Undo…" if self.wired_61 else "Restore…", css_classes=["destructive-action"], valign=Gtk.Align.CENTER)
        button.connect("clicked", lambda *_: self.ask_reset())
        row.add_suffix(button)
        reset.add(row)
        return self.page(box(locks, reset, spacing=24, vertical=True))

    def lock_changed(self, row, _spec, name):
        if self.loading:
            return
        s = Settings(**vars(self.settings))
        setattr(s, name, row.get_active())

        def done(_):
            self.settings = s
            setattr(self.draft, name, getattr(s, name))
            self.update_board()
            self.sent("Blocked keys saved")
        self.submit(lambda kb: kb.write_settings(s), done, self.show_settings)

    def ask_reset(self):
        if self.wired_61:
            dialog = Adw.AlertDialog(heading="Undo all key changes?", body="This removes every key change, with and "
                                     "without Fn, and unblocks the blocked keys. Macros are kept.")
        else:
            dialog = Adw.AlertDialog(heading="Restore factory settings?",
                                     body="This erases the lighting, key assignments and macros stored in the keyboard. "
                                          "The copy on this computer is kept.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("reset", "Undo all" if self.wired_61 else "Restore")
        dialog.set_response_appearance("reset", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", lambda _d, r: r == "reset" and self.reset())
        dialog.present(self)

    def reset(self):
        def done(_):
            self.draft = Settings(**vars(self.settings))    # show whatever the keyboard now reports
            if self.wired_61:
                self.profile.base, self.profile.fn = {}, {}
                self.show_key()
                self.keys_edited()
            self.keys_changed = self.colors_changed = not self.wired_61
            self.sent("Key changes undone" if self.wired_61 else "Factory settings restored")
            self.refresh()
        self.submit(lambda kb: kb.factory_reset(), done)


def run_gui(demo=False):
    app = Adw.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(app):
        app.get_style_manager().set_color_scheme(Adw.ColorScheme.FORCE_DARK)    # the lights need a dark room
        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).with_name("style.css")))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Window(app, demo).present()

    app.connect("activate", activate)
    return app.run([])
