"""Test two standard USB ways to influence the light of a wired ZEB-Max Ninja 61 (USB 0603:9800).

    sudo python3 tools/light61.py | tee light61.txt

1. The lock lights (Num, Caps, Scroll, ...): on some keyboards one of them also switches the backlight.
2. USB sleep: a sleeping keyboard has to save power, so it should turn its light off, and a key press wakes it.

Nothing is written to the undocumented vendor channel. The power settings are put back at the end; unplugging the
keyboard resets them too.
"""
import os
import select
import signal
import struct
import sys
import termios
import time
from pathlib import Path

EVENT = struct.Struct("llHHi")
EV_KEY, EV_LED = 1, 0x11
LEDS = {"numlock": 0, "capslock": 1, "scrolllock": 2, "compose": 3, "kana": 4}
WORD = {"h": 35, "e": 18, "l": 38, "o": 24}             # letters of "hello" and their key codes


def find_usb(root=Path("/sys/bus/usb/devices")):
    for d in sorted(root.glob("*")):
        try:
            if ((d / "idVendor").read_text().strip(), (d / "idProduct").read_text().strip()) == ("0603", "9800"):
                return d
        except OSError:
            pass
    sys.exit("No keyboard with USB ID 0603:9800 found.")


def find_event(usb):
    """The event node that has the lock lights, which is also the one that types letters."""
    for led in sorted(usb.glob("*:*/*/input/input*/input*::capslock")):
        for node in led.parent.glob("event*"):
            return Path("/dev/input") / node.name
    sys.exit("The keyboard has no lock lights.")


def say(text=""):
    print(text, flush=True)


def ask(question):
    """Ask on the screen, and put the answer in the output, so that it is in the saved file too."""
    if sys.stdin.isatty():
        termios.tcflush(sys.stdin, termios.TCIFLUSH)    # forget what was typed during the test
    say(f"  ? {question}")
    while (line := sys.stdin.readline()) and not line.strip():
        pass                                            # Enter alone is not an answer
    say(f"  > {line.strip()}")


class Power:
    """The keyboard's USB power settings, put back by restore()."""

    def __init__(self, usb):
        self.dir = usb / "power"
        self.before = {name: self.read(name) for name in ("autosuspend_delay_ms", "control")}

    def read(self, name):
        return (self.dir / name).read_text().strip()

    def write(self, name, value):
        (self.dir / name).write_text(value)

    def sleep(self):
        """Let the keyboard sleep, and return whether it did. Linux refuses while a key is down, so try again."""
        self.write("autosuspend_delay_ms", "300")
        for _ in range(4):
            self.write("control", "on")
            self.write("control", "auto")
            if self.wait("suspended", 1):
                return True
        return False

    def wake(self):
        self.write("control", "on")
        return self.wait("active", 3)

    def restore(self):
        for name, value in self.before.items():
            self.write(name, value)

    def wait(self, state, seconds):
        """Wait for the keyboard to reach a power state, and return whether it did."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.read("runtime_status") == state:
                return True
            time.sleep(0.02)
        return False


def test_locks(fd, seconds):
    say("\n[1/3] Lock lights. Watch the light of the whole keyboard, not only the small Caps light.")
    for name, code in LEDS.items():
        say(f"  {name} on")
        os.write(fd, EVENT.pack(0, 0, EV_LED, code, 1) + EVENT.pack(0, 0, 0, 0, 0))
        time.sleep(seconds)
        os.write(fd, EVENT.pack(0, 0, EV_LED, code, 0) + EVENT.pack(0, 0, 0, 0, 0))
        time.sleep(seconds / 2)
    ask("Did the light of the keys change? Type no, or the name shown at that moment, and press Enter:")


def test_sleep(power, seconds):
    say("\n[2/3] Sleep and wake, three times. Do not touch the keyboard; watch its light.")
    time.sleep(1)
    worked = 0
    for number in range(1, 4):
        slept = power.sleep()
        say(f"  {number}: {'asleep' if slept else 'did NOT fall asleep'}")
        time.sleep(seconds)
        woke = power.wake()
        say(f"  {number}: {'awake' if woke else 'did NOT wake up'}")
        time.sleep(seconds)
        worked += slept and woke
    ask("Did the light go off when it said asleep, and come back when it said awake? (yes/no)")
    ask("When it came back, was the lighting mode the same as before? (yes/no)")
    return worked


def test_key(power, fd, seconds):
    say("\n[3/3] Waking it with a key. Wait for the light to go off, then type:  hello  (without Enter)")
    time.sleep(1)
    while select.select([fd], [], [], 0)[0]:            # skip older events
        os.read(fd, EVENT.size * 64)
    if not power.sleep():
        say("  did NOT fall asleep")
        return
    power.write("autosuspend_delay_ms", "60000")        # once awake, stay awake for the rest of the word
    say("  asleep, type now")
    names, seen, end = {code: letter for letter, code in WORD.items()}, "", time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0 and len(seen) < 5:
        if select.select([fd], [], [], left)[0]:
            data = os.read(fd, EVENT.size * 64)
            for *_, kind, code, value in EVENT.iter_unpack(data):
                if kind == EV_KEY and value == 1:
                    seen += names.get(code, "?")        # other keys are not named
    say(f"  keyboard is {power.read('runtime_status')}")
    power.wake()
    time.sleep(1)
    say(f"  letters that arrived: {seen or 'none'}")
    ask("Did the light come back when you typed? (yes/no)")


def run(usb, event, pause=2.0, typing=15.0):
    fd = os.open(event, os.O_RDWR | os.O_NONBLOCK)
    try:
        power = Power(usb)
        test_locks(fd, pause)
        try:
            if test_sleep(power, pause * 1.5):
                test_key(power, fd, typing)
            else:
                say("\n[3/3] Skipped, because the keyboard did not sleep and wake.")
        finally:
            power.restore()
        say(f"\nDone. Power settings are back to: {power.read('control')}, {power.read('autosuspend_delay_ms')} ms.")
    finally:
        os.close(fd)


def main():
    usb = find_usb()
    if not os.access(usb / "power/control", os.W_OK):
        sys.exit("This needs administrator rights. Run it with sudo.")
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit("\nStopped."))
    if any(led.read_text().strip() != "0" for led in usb.glob("*:*/*/input/input*/input*::*/brightness")):
        sys.exit("Turn Caps Lock off first: Linux does not let a keyboard sleep while a lock light is on.")
    say("If the keyboard stops responding, unplug its cable and plug it in again. Ctrl+C stops the test.")
    try:
        run(usb, find_event(usb))
    except KeyboardInterrupt:
        sys.exit("\nStopped.")


if __name__ == "__main__":
    main()
