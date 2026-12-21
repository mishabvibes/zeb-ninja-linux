import argparse
import sys

from . import __version__
from .linuxkeys import DemoLinuxKeyboard, LinuxKeyboard, is_wired_61
from .protocol import CUSTOM_MODE, MODES, MODES_BY_ID, DemoTransport, Keyboard, KeyboardError, find_device
from .profile import Profile


def color(text):
    text = text.lstrip("#")
    if len(text) != 6:
        raise argparse.ArgumentTypeError("use a colour such as ff8800")
    try:
        return tuple(bytes.fromhex(text))
    except ValueError:
        raise argparse.ArgumentTypeError("use a colour such as ff8800")


def percent(text):
    value = int(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("must be 0-100")
    return value


def parser():
    p = argparse.ArgumentParser(prog="zeb-ninja", description="Configure a ZEB-Max Ninja 61W or 61 keyboard. "
                                "Without a command, opens the window.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--demo", action="store_true", help="use a simulated keyboard")
    sub = p.add_subparsers(dest="command")
    sub.add_parser("gui", help="open the window (default)")
    sub.add_parser("status", help="show the connection and current lighting")
    sub.add_parser("modes", help="list the lighting modes")
    light = sub.add_parser("light", help="change the lighting; anything left out stays as it is")
    light.add_argument("--mode", type=int, choices=sorted(MODES_BY_ID), metavar="N", help="number from 'modes'")
    light.add_argument("--brightness", type=percent, metavar="0-100")
    light.add_argument("--speed", type=int, choices=range(5), metavar="0-4")
    group = light.add_mutually_exclusive_group()
    group.add_argument("--color", type=color, metavar="RRGGBB")
    group.add_argument("--multicolor", action="store_true")
    sub.add_parser("apply-keys", help="put the saved key assignments and macros to use")
    reset = sub.add_parser("reset", help="restore the factory settings; on the wired 61, undo all key changes")
    reset.add_argument("--yes", action="store_true", required=True, help="confirm")
    return p


def run_wired_61(args):
    if args.command in ("light", "modes"):
        raise KeyboardError("The Max Ninja 61's lighting can only be changed on the keyboard: hold Fn and press "
                            "\\ (mode), P (on/off), [ ] (brightness) or ; ' (speed).")
    with DemoLinuxKeyboard() if args.demo else LinuxKeyboard() as kb:
        if args.command == "status":
            print(f"Device:       {kb.device}")
            print(f"Key changes:  {'in use' if kb.status()['active'] else 'none'}")
        elif args.command == "apply-keys":
            profile = Profile.load()
            kb.write_keymap(profile.layers, profile.macros)
        elif args.command == "reset":
            kb.factory_reset()


def run(args):
    if is_wired_61(find_device):
        return run_wired_61(args)
    if args.command == "modes":
        for m in MODES:
            print(f"{m.id:3}  {m.name}")
        return
    with Keyboard(DemoTransport() if args.demo else None) as kb:
        if args.command == "status":
            s = kb.read_settings()
            mode = MODES_BY_ID.get(s.mode)
            print(f"Device:      {'demo' if args.demo else find_device()}")
            print(f"Mode:        {mode.name if mode else 'unknown'} ({s.mode})")
            print(f"Brightness:  {round(s.brightness / 2.55)}%")
            print(f"Speed:       {s.speed}/4")
            print(f"Colour:      {'multicolour' if s.multicolor else '#%02x%02x%02x' % s.color}")
        elif args.command == "light":
            s = kb.read_settings()
            if args.mode is not None:
                s.mode = args.mode
            if args.brightness is not None:
                s.brightness = round(args.brightness * 2.55)
            if args.speed is not None:
                s.speed = args.speed
            if args.color:
                s.color, s.multicolor = args.color, False
            elif args.multicolor:
                s.multicolor = True
            if s.mode == CUSTOM_MODE:
                kb.write_custom(s, Profile.load().colors)
            else:
                kb.write_settings(s)
        elif args.command == "apply-keys":
            profile = Profile.load()
            kb.write_keymap(profile.layers, profile.macros)
        elif args.command == "reset":
            kb.factory_reset()


def main(argv=None):
    args = parser().parse_args(argv)
    if args.command in (None, "gui"):
        from .gui import run_gui
        return run_gui(args.demo)
    try:
        run(args)
    except KeyboardError as e:
        print(f"zeb-ninja: {e}", file=sys.stderr)
        return 1
    return 0
