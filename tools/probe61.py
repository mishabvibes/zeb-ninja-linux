"""Listen for what a wired ZEB-Max Ninja 61 (USB 0603:9800) says about its lighting.

    sudo python3 tools/probe61.py | tee probe61.txt

It never sends data to the keyboard. It listens on the undocumented vendor channel while you use the lighting keys,
and asks for the channel's current contents with the standard HID "get report" request (--listen-only skips that).
Ordinary keys arrive on other channels; they are dropped unread, so nothing you type is shown or saved.
"""
import argparse
import fcntl
import os
import select
import sys
import time
from pathlib import Path

REPORT, SIZE = 2, 32                                    # report number, and its length with the number
HIDIOCGINPUT = 3 << 30 | SIZE << 16 | ord("H") << 8 | 0x0A
VENDOR_PAGE = bytes.fromhex("0600ff")
STEPS = ["Do not touch the keyboard", "Press Fn + \\ three times, slowly (lighting mode)",
         "Press Fn + ] and Fn + [ (brightness)", "Press Fn + ' and Fn + ; (speed)", "Press Fn + P twice (lights off and on)"]


def find():
    for node in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        ident = (node / "device/uevent").read_text()
        if "HID_ID=0003:00000603:00009800" in ident and VENDOR_PAGE in (node / "device/report_descriptor").read_bytes():
            return f"/dev/{node.name}"
    sys.exit("No keyboard with USB ID 0603:9800 found.")


def ask(fd):
    try:
        reply = bytearray([REPORT]) + bytes(SIZE - 1)
        count = fcntl.ioctl(fd, HIDIOCGINPUT, reply)
        return bytes(reply[:count]).hex(" ")
    except OSError as e:
        return f"no answer ({e.strerror})"


def listen(fd, seconds, start):
    """Print the vendor reports that arrive, and return how many there were."""
    count, end = 0, time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        if select.select([fd], [], [], left)[0]:
            data = os.read(fd, 64)
            if not data:
                break
            if data[0] == REPORT:
                count += 1
                print(f"  {time.monotonic() - start:6.2f}s  {data.hex(' ')}", flush=True)
    return count


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--listen-only", action="store_true", help="do not ask for the current contents either")
    p.add_argument("--seconds", type=float, default=8, help="time for each step")
    p.add_argument("--device", help=argparse.SUPPRESS)
    args = p.parse_args()
    path = args.device or find()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except PermissionError:
        sys.exit(f"No permission to open {path}. Run this with sudo.")
    start, total = time.monotonic(), 0
    for number, step in enumerate(STEPS, 1):
        print(f"\n[{number}/{len(STEPS)}] {step}  ({args.seconds:g} s)", flush=True)
        total += listen(fd, args.seconds, start)
        if not args.listen_only:
            print(f"  contents: {ask(fd)}", flush=True)
    print(f"\nDone. {total} messages from the keyboard.")


if __name__ == "__main__":
    main()
