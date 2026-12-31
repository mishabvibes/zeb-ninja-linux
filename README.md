# ZEB-Max Ninja 61W and 61 for Linux

An unofficial, native replacement for the Windows program (61W, V1.2.0.4). The 61W's protocol was
worked out by reading that program; no vendor code or artwork is included. This project is not connected to
Zebronics. Use it at your own risk.

| | 61W (USB `5566:000a`) | 61, wired (USB `0603:9800`) |
|---|---|---|
| Keys, macros, blocked keys | stored in the keyboard | done by Linux, on this computer only |
| Lighting | from the app | off, on and auto-off from the app; the rest on the keyboard, with Fn |

**Testing so far:** the 61W only on a simulated keyboard. On a real wired 61, changing a normal key works, and so does
the method behind the light control; the Fn combinations are not confirmed yet. The app shows the pages for the
keyboard that is plugged in, and `lsusb` shows which one that is.

![The lighting page for the 61W, in demo mode](docs/lighting-61w.png)

![The keys page for the wired 61](docs/keys-61.png)

## Use

It needs Python 3 with GTK 4 and libadwaita 1.5 or newer. On Ubuntu 24.04, Pop!_OS 24.04 or Debian 13:

    sudo apt install git python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
    git clone https://github.com/mishabvibes/zeb-ninja-linux
    cd zeb-ninja-linux

Plug the keyboard in, then:

    ./install.sh          # once
    zeb-ninja             # window
    zeb-ninja --demo      # window with a simulated keyboard

Command line:

    zeb-ninja status
    zeb-ninja modes
    zeb-ninja light --mode 6 --brightness 80
    zeb-ninja light --mode 0 --color ff8800
    zeb-ninja light --off            # wired 61; also --on
    zeb-ninja light --off-after 60   # wired 61; seconds without typing, 0 for never
    zeb-ninja apply-keys
    zeb-ninja reset --yes

Connect the 61W by USB cable and press Fn+T for wired mode. `modes` and the other `light` options are for the 61W only.

## The wired 61

Zebronics lists no software for this keyboard and its own protocol is unknown, so the app uses only what every USB
keyboard understands. A background service, `zeb-ninja-keys`, takes the keyboard over and types the changed keys on a
virtual one. It runs as you from login, so the login screen is not affected, and it leaves the keyboard alone while
there is nothing to change.

- Fn itself cannot be changed, only the Fn combinations that are printed on the keys.
- It needs your user to be in the `input` group. `install.sh` checks this.
- **Light:** the app can turn it off, or do that by itself when you stop typing. It does so by letting the keyboard
  sleep, so the next key press brings the light back, in the same mode. Linux does not let a keyboard sleep while Caps
  Lock is on. `install.sh` adds a udev rule for this, which lets the `input` group change this keyboard's power settings.
- The light's colours are fixed in the hardware, and there is no known way to choose the mode, brightness or speed from a
  computer. What is known: [docs/max-ninja-61.md](docs/max-ninja-61.md).
- To pause it: `systemctl --user stop zeb-ninja-keys`. To see problems: `systemctl --user status zeb-ninja-keys`.

## What works on the 61W

The keyboard at the top of the window previews the lighting, and shows which keys are reassigned, recorded or
blocked on the other pages. The previews are drawn from the names of the modes; the real animations run in the
keyboard and may look different.

Lighting modes, per-key colours, key assignments on the normal and Fn layers, macros of key presses,
blocking Win / Alt+Tab / Alt+F4, and factory reset.

Not included from the Windows program: the music visualiser, multiple profiles and profile/macro
import and export, mouse steps in macros, and keys that open an app or website or type text (those
need the program running in the background; assign F13-F24 instead and bind it in your desktop's
shortcuts).

Key assignments, macros and per-key colours are saved in `~/.config/zeb-ninja/profile.json`. The
keyboard cannot report them back, so Apply on the Keys page replaces whatever it holds.

## Development

    python3 -m unittest discover -s tests

`zebninja/protocol.py` documents the 61W's message format, `zebninja/remapper.py` the wired 61's service.

## Remove

    rm -r ~/.local/share/zeb-ninja ~/.local/bin/zeb-ninja
    rm ~/.local/share/applications/io.github.zebninja.Linux.desktop
    rm ~/.local/share/icons/hicolor/scalable/apps/io.github.zebninja.Linux.svg
    sudo rm /etc/udev/rules.d/70-zeb-ninja.rules

For the wired 61, first run:

    systemctl --user disable --now zeb-ninja-keys
    rm ~/.config/systemd/user/zeb-ninja-keys.service

## Licence

[MIT](LICENSE)
