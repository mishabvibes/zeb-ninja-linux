"""Background service that changes what a wired ZEB-Max Ninja 61 (USB 0603:9800) types, and turns its light off.

That keyboard has no known way to store key changes, so they are made in Linux instead: the service takes the
keyboard over, and types on a virtual one according to the keymap the app wrote. While the keymap is empty it
leaves the keyboard alone. If it stops for any reason, the kernel hands the keyboard straight back.

The keymap holds Linux key codes, so this file needs nothing but Python:

    {"keys": {"58": {"do": "press", "codes": [29, 46]}}, "block": ["win", "alt_tab", "alt_f4"]}

    {"do": "nothing"}
    {"do": "press", "codes": [...]}
    {"do": "scroll", "by": 1}
    {"do": "macro", "steps": [[code, pressed, delay_ms_after], ...], "repeat": "times" | "hold" | "any", "count": 1}

"light_idle" in the same file is the number of seconds without a key press after which the light goes off, or 0. The
signals USR1 and USR2 turn the light off and on.
"""
import argparse
import errno
import fcntl
import hashlib
import json
import os
import select
import signal
import struct
import sys
import time
from pathlib import Path

VENDOR, PRODUCT, BUS_USB = "0603", "9800", "0003"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "zeb-ninja" / "keymap.json"
STATUS = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "zeb-ninja.json"

# From linux/input-event-codes.h, linux/input.h and linux/uinput.h.
EVENT = struct.Struct("llHHi")
EV_SYN, EV_KEY, EV_REL, EV_LED, EV_REP = 0x00, 0x01, 0x02, 0x11, 0x14
SYN_DROPPED, REL_X, REL_Y, REL_WHEEL = 3, 0, 1, 8
TAB, F4, ALTS, WINS = 15, 62, (56, 100), (125, 126)
MOUSE_BUTTONS = range(0x110, 0x118)
KEYBOARD_KEYS = [*range(1, 0x100), *range(0x160, 0x260)]
EVIOCGRAB, EVIOCGKEY = 0x40044590, 0x80604518      # the latter for a 96-byte buffer
UI_DEV_CREATE, UI_DEV_SETUP = 0x5501, 0x405C5503
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_LEDBIT = 0x40045564, 0x40045565, 0x40045566, 0x40045569
BUS_VIRTUAL = 6

NOTHING = {"do": "nothing"}
SETTLE = 0.5    # seconds the desktop gets to notice the virtual keyboard before the real one goes quiet


class Playing:
    """A macro in progress."""

    def __init__(self, trigger, action, due):
        self.trigger, self.action, self.due = trigger, action, due
        self.step = self.runs = 0
        self.down = []


class Engine:
    """Decides what to type. `emit(code, value)` and `scroll(by)` do the typing."""

    def __init__(self, emit, scroll, clock=time.monotonic):
        self.emit, self.scroll, self.clock = emit, scroll, clock
        self.keys, self.block = {}, set()
        self.active = {}        # physical key -> the action its press started
        self.held = {}          # typed key -> how many actions hold it down
        self.playing = []

    def configure(self, config):
        keys = {int(code): action for code, action in config.get("keys", {}).items()}
        for action in keys.values():
            check(action)
        self.stop(self.playing)
        self.keys, self.block = keys, set(config.get("block", []))

    @property
    def wanted(self):
        return bool(self.keys or self.block)

    @property
    def needs_mouse(self):
        return any(a["do"] == "scroll" or a["do"] == "press" and any(c in MOUSE_BUTTONS for c in a["codes"])
                   for a in self.keys.values())

    def press(self, code):
        self.held[code] = self.held.get(code, 0) + 1
        if self.held[code] == 1:
            self.emit(code, 1)

    def release(self, code):
        self.held[code] -= 1
        if not self.held[code]:
            del self.held[code]
            self.emit(code, 0)

    def choose(self, code):
        if code in self.keys:
            return self.keys[code]
        alt = any(c in self.held for c in ALTS)
        if ("win" in self.block and code in WINS or "alt_tab" in self.block and alt and code == TAB
                or "alt_f4" in self.block and alt and code == F4):
            return NOTHING
        return {"do": "press", "codes": [code]}

    def key(self, code, down):
        """A physical key went down or up."""
        if not down:
            action = self.active.pop(code, NOTHING)
            if action["do"] == "press":
                for c in reversed(action["codes"]):
                    self.release(c)
            elif action["do"] == "macro" and action["repeat"] == "hold":
                self.stop([p for p in self.playing if p.trigger == code])
            return
        if code in self.active:
            return
        ending = [p for p in self.playing if p.action["repeat"] == "any"]
        self.stop(ending)
        busy = any(p.trigger == code for p in ending + self.playing)
        action = self.active[code] = NOTHING if busy else self.choose(code)
        if action["do"] == "press":
            for c in action["codes"]:
                self.press(c)
        elif action["do"] == "scroll":
            self.scroll(action["by"])
        elif action["do"] == "macro" and action["steps"]:
            self.playing.append(Playing(code, action, self.clock()))
            self.tick()

    def tick(self):
        """Play the macro steps that are due. Returns the seconds until the next one, or None."""
        now = self.clock()
        for p in list(self.playing):
            if p.due > now:
                continue
            if p.step == len(p.action["steps"]):
                p.step, p.runs = 0, p.runs + 1
                self.lift(p)
                if p.action["repeat"] == "times" and p.runs >= p.action["count"]:
                    self.playing.remove(p)
                    continue
            code, pressed, delay = p.action["steps"][p.step]
            if pressed and code not in p.down:
                p.down.append(code)
                self.press(code)
            elif not pressed and code in p.down:
                p.down.remove(code)
                self.release(code)
            p.step += 1
            p.due = now + max(1, delay) / 1000
        return max(0, min(p.due for p in self.playing) - now) if self.playing else None

    def lift(self, p):
        while p.down:
            self.release(p.down.pop())

    def stop(self, playing):
        for p in list(playing):
            self.lift(p)
            self.playing.remove(p)

    def let_go(self):
        """Release everything, because the keyboard is going away."""
        self.stop(self.playing)
        for code in list(self.active):
            self.key(code, False)


def check(action):
    """Raise ValueError unless this is an action the engine can carry out."""
    kind = action["do"]
    codes = action["codes"] if kind == "press" else [s[0] for s in action["steps"]] if kind == "macro" else []
    ok = kind in ("nothing", "press", "scroll", "macro") and all(type(c) is int and 0 < c < 0x260 for c in codes)
    if kind == "macro":
        ok = ok and action["repeat"] in ("times", "hold", "any") and action["count"] >= 1 \
            and all(len(s) == 3 and s[2] >= 0 for s in action["steps"])
    if kind == "scroll":
        ok = ok and type(action["by"]) is int
    if not ok:
        raise ValueError("unknown action")


class Virtual:
    """A device made with uinput."""

    def __init__(self, name, keys, rel=(), extra=(), leds=()):
        self.fd = os.open("/dev/uinput", os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            for kind in (EV_KEY, *extra, *([EV_REL] if rel else []), *([EV_LED] if leds else [])):
                fcntl.ioctl(self.fd, UI_SET_EVBIT, kind)
            for request, codes in ((UI_SET_KEYBIT, keys), (UI_SET_RELBIT, rel), (UI_SET_LEDBIT, leds)):
                for code in codes:
                    fcntl.ioctl(self.fd, request, code)
            fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack("HHHH80sI", BUS_VIRTUAL, 0, 0, 1, name.encode(), 0))
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except OSError:
            os.close(self.fd)
            raise

    def send(self, kind, code, value):
        os.write(self.fd, EVENT.pack(0, 0, kind, code, value) + EVENT.pack(0, 0, EV_SYN, 0, 0))

    def close(self):
        os.close(self.fd)


class Physical:
    """One of the keyboard's event devices, taken over so that only we see its keys."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        self.down = set()

    def keys_down(self):
        """The keys that are down now. The kernel also forgets the key events we have not read yet."""
        bits = int.from_bytes(fcntl.ioctl(self.fd, EVIOCGKEY, bytes(96)), "little")
        return {i for i in range(bits.bit_length()) if bits >> i & 1}

    def take(self):
        """Take the device over, but not in the middle of a keypress: the desktop would never see its release."""
        if self.keys_down():
            return False
        fcntl.ioctl(self.fd, EVIOCGRAB, 1)
        if self.keys_down():
            fcntl.ioctl(self.fd, EVIOCGRAB, 0)
            return False
        return True

    def read(self):
        """The (code, down) changes since the last call."""
        changes = []
        for _s, _us, kind, code, value in EVENT.iter_unpack(os.read(self.fd, EVENT.size * 64)):
            if kind == EV_SYN and code == SYN_DROPPED:      # we were too slow; compare with the real state
                now = self.keys_down()
                changes += [(c, False) for c in self.down - now] + [(c, True) for c in now - self.down]
                self.down = now
                break
            if kind == EV_KEY and value != 2:       # 2 is auto-repeat, which the virtual keyboard does itself
                changes.append((code, value == 1))
                (self.down.add if value else self.down.discard)(code)
        return changes

    def close(self):
        os.close(self.fd)


class Light:
    """Turns the light off by letting the keyboard sleep (USB autosuspend). A key press wakes it, light and all.

    That is the only known way to reach the light from a computer. Linux does the timing: while power/control is "auto",
    the keyboard falls asleep after autosuspend_delay_ms without a key press, unless a lock light is on.
    """

    SOON, DAY = 300, 24 * 3600 * 1000       # ms

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.idle = 0               # seconds without a key press until the light goes off; 0 leaves it on
        self.order = None           # "off" or "on", when asked for right now
        self.deadline = None        # until when to keep trying to turn it off
        self.dark = False           # turned off by order, and not woken since
        self.power = None           # the keyboard's folder with power settings
        self.changed = False        # whether we changed them
        self.nudged = 0
        self.ready = False          # whether we may change them
        self.state = None           # "on", "off", or None while unplugged
        self.done, self.problem = 0, ""     # how many orders are finished, and what went wrong with the last one

    def read(self, name):
        return (self.power / name).read_text().strip()

    def write(self, name, value):
        if self.read(name) != str(value):
            (self.power / name).write_text(str(value))

    def step(self, power):
        """Call this about twice a second, with None while the keyboard is unplugged."""
        if power != self.power:
            self.power, self.changed, self.deadline, self.dark = power, False, None, False
        self.ready = bool(power) and all(os.access(power / f, os.W_OK) for f in ("control", "autosuspend_delay_ms"))
        try:
            if self.ready:
                self.update()
            elif self.order:
                self.order = None
                self.finish("The light can't be controlled right now.")
            self.state = ("off" if self.read("runtime_status") == "suspended" else "on") if power else None
        except OSError:             # unplugged just now
            self.state = None

    def finish(self, problem=""):
        self.deadline, self.problem, self.done = None, problem, self.done + 1

    def update(self):
        order, self.order = self.order, None
        if order:
            self.dark = False
        if order == "off":
            self.deadline = self.clock() + 4
        elif order == "on":
            if self.changed:
                self.write("control", "on")
            self.finish()
            return                                      # the next step sets the idle time again
        asleep = self.read("runtime_status") == "suspended"
        if self.dark and not asleep:                    # a key woke it
            self.dark = False
        if self.deadline:
            if asleep:
                self.dark = True
                self.finish()
            elif self.clock() > self.deadline:
                self.finish("The light can't go off while Caps Lock is on or a key is down.")
            else:
                self.write("control", "on")             # a new start: Linux gives up once a key was down
                self.allow(self.SOON)
                return
        if self.dark:
            self.allow(self.DAY)
        elif self.idle:
            self.allow(self.idle * 1000)
        elif self.changed:
            self.restore()

    def allow(self, delay):
        """Let the keyboard sleep after `delay` ms without a key press."""
        self.changed = True
        if self.read("autosuspend_delay_ms") != str(delay) or self.clock() - self.nudged > 5:
            # Writing even the same value makes Linux check again, in case a key was held down for longer than that.
            (self.power / "autosuspend_delay_ms").write_text(str(delay))
            self.nudged = self.clock()
        self.write("control", "auto")

    def restore(self):
        """Back to how Linux sets up this keyboard, which also wakes it."""
        self.write("control", "on")
        self.write("autosuspend_delay_ms", 2000)
        self.changed = False

    def close(self):
        if self.changed:
            try:
                self.restore()
            except OSError:
                pass


def find_power(node):
    """The USB power settings of the keyboard that /dev/input/eventN belongs to."""
    for folder in Path(os.path.realpath(f"/sys/class/input/{os.path.basename(node)}")).parents:
        if (folder / "idVendor").exists():
            return folder / "power"


def find_nodes():
    """The /dev/input/eventN of every part of the keyboard."""
    found = []
    for node in Path("/sys/class/input").glob("event*"):
        try:
            ident = [(node / "device/id" / f).read_text().strip() for f in ("bustype", "vendor", "product")]
        except OSError:
            continue
        if ident == [BUS_USB, VENDOR, PRODUCT]:
            found.append(f"/dev/input/{node.name}")
    return sorted(found)


class Service:
    def __init__(self, config=CONFIG, status=STATUS, device=None, power=None):
        self.config, self.status, self.device = Path(config), Path(status), device
        self.fixed_power, self.light = power and Path(power), Light()
        self.engine = Engine(self.emit, self.scroll)
        self.stamp, self.applied, self.bad_config = None, None, ""
        self.listing, self.nodes = None, []
        self.devices = {}               # path -> Physical
        self.keyboard = self.mouse = None
        self.ready, self.problem, self.reported = 0, "", None

    # --- typing ---

    def emit(self, code, value):
        device = self.mouse if code in MOUSE_BUTTONS else self.keyboard
        if device:
            device.send(EV_KEY, code, value)

    def scroll(self, by):
        if self.mouse:
            self.mouse.send(EV_REL, REL_WHEEL, by)

    # --- keymap ---

    def load(self):
        try:
            st = self.config.stat()
            stamp = st.st_mtime_ns, st.st_ino
        except FileNotFoundError:
            stamp = "missing"
        if stamp == self.stamp:
            return
        self.stamp = stamp
        data = b"" if stamp == "missing" else self.config.read_bytes()
        try:
            config = json.loads(data) if data else {}
            idle = config.get("light_idle", 0)
            if type(idle) is not int or not 0 <= idle <= 86400:
                raise ValueError(idle)
            self.engine.configure(config)
            self.light.idle, self.bad_config = idle, ""
        except (ValueError, KeyError, TypeError, AttributeError):
            self.bad_config = f"{self.config} is damaged. Apply the keys again."
        self.applied = hashlib.sha256(data).hexdigest()

    # --- devices ---

    def find(self):
        if self.device:
            return [self.device] if os.path.exists(self.device) else []
        listing = os.listdir("/sys/class/input")
        if listing != self.listing:
            self.listing, self.nodes = listing, find_nodes()
        return self.nodes

    def manage(self):
        """Take over or hand back the keyboard as needed. Returns True when something is still pending."""
        self.problem = ""
        nodes = self.find()
        paths = nodes if self.engine.wanted else []
        for path in [p for p in self.devices if p not in paths]:
            self.drop(path)
        if not paths:
            self.close_virtual()
            return False
        try:
            if not self.keyboard:
                self.keyboard = Virtual("ZEB-Max Ninja 61 with key changes", KEYBOARD_KEYS, extra=(EV_REP,), leds=range(3))
                self.ready = time.monotonic() + SETTLE
            if self.engine.needs_mouse and not self.mouse:
                self.mouse = Virtual("ZEB-Max Ninja 61 mouse keys", MOUSE_BUTTONS, rel=(REL_X, REL_Y, REL_WHEEL))
        except OSError as e:
            self.problem = f"Could not create a virtual keyboard: {e.strerror}."
            self.close_virtual()
            return False
        if time.monotonic() >= self.ready:
            for path in [p for p in paths if p not in self.devices]:
                self.attach(path)
        return not self.problem and len(self.devices) < len(paths)

    def attach(self, path):
        device = None
        try:
            device = Physical(path)
            if device.take():
                self.devices[path] = device
                return
        except PermissionError:
            self.problem = "No permission to read the keyboard. Your user must be in the “input” group."
        except OSError as e:
            if e.errno == errno.EBUSY:
                self.problem = "Another program is already changing this keyboard's keys."
            elif e.errno not in (errno.ENODEV, errno.ENOENT):
                self.problem = f"Could not take over the keyboard: {e.strerror}."
        if device:
            device.close()

    def drop(self, path):
        self.engine.let_go()
        self.devices.pop(path).close()
        self.listing = None

    def close_virtual(self):
        for device in (self.keyboard, self.mouse):
            if device:
                device.close()
        self.keyboard = self.mouse = None

    # --- main loop ---

    def report(self, pending):
        state = {"pid": os.getpid(), "applied": self.applied, "active": bool(self.devices) and not pending,
                 "error": self.bad_config or self.problem, "light": self.light.state,
                 "light_ready": self.light.ready, "light_done": self.light.done, "light_error": self.light.problem}
        if state != self.reported:
            tmp = self.status.with_name(self.status.name + ".tmp")
            tmp.write_text(json.dumps(state))
            tmp.replace(self.status)
            self.reported = state

    def step(self):
        self.load()
        pending = self.manage()
        self.light.step(self.fixed_power or next(filter(None, map(find_power, self.nodes)), None))
        self.report(pending)
        due = self.engine.tick()
        wait = min(0.05 if pending else 0.5, 0.5 if due is None else due)
        fds = {d.fd: path for path, d in self.devices.items()}
        ready = select.select([*fds, *([self.keyboard.fd] if self.keyboard else [])], [], [], wait)[0]
        for fd in ready:
            if fd not in fds:
                self.forward_leds()
                continue
            path = fds[fd]
            try:
                changes = self.devices[path].read()
            except OSError:     # unplugged
                self.drop(path)
                continue
            for code, down in changes:
                self.engine.key(code, down)

    def forward_leds(self):
        """The desktop switches Caps Lock's light on the virtual keyboard; pass that on to the real one."""
        for _s, _us, kind, code, value in EVENT.iter_unpack(os.read(self.keyboard.fd, EVENT.size * 64)):
            if kind == EV_LED:
                for device in self.devices.values():
                    try:
                        os.write(device.fd, EVENT.pack(0, 0, EV_LED, code, value) + EVENT.pack(0, 0, EV_SYN, 0, 0))
                    except OSError:
                        pass    # unplugged; the next read notices

    def run(self):
        try:
            while True:
                self.step()
        finally:
            for path in list(self.devices):
                self.drop(path)
            self.close_virtual()
            self.light.close()
            self.status.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--config", default=CONFIG)
    p.add_argument("--status", default=STATUS)
    p.add_argument("--device", help="use this event device instead of looking for the keyboard")
    p.add_argument("--power", help="use this folder of USB power settings instead of the keyboard's")
    args = p.parse_args()
    service = Service(args.config, args.status, args.device, args.power)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    signal.signal(signal.SIGUSR1, lambda *_: setattr(service.light, "order", "off"))
    signal.signal(signal.SIGUSR2, lambda *_: setattr(service.light, "order", "on"))
    try:
        service.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
