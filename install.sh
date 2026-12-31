#!/bin/sh
# Installs for the current user, plus a udev rule that gives access to the keyboard, which uses sudo.
# The wired 61 also gets a background service, run as you and started when you log in.
set -eu
cd "$(dirname "$0")"

python3 -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' 2>/dev/null || {
    echo "GTK 4 for Python is missing. On Pop!_OS / Ubuntu / Debian:"
    echo "  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1"
    exit 1
}

plugged_in() {
    for d in /sys/bus/usb/devices/*/idVendor; do
        usb="${d%/idVendor}"
        [ "$(cat "$d")" = "$1" ] && [ "$(cat "$usb/idProduct")" = "$2" ] && return 0
    done
    return 1
}
if plugged_in 5566 000a; then
    model=61W
elif plugged_in 0603 9800; then
    model=61
    if ! id -nG | tr ' ' '\n' | grep -qx input || ! [ -w /dev/uinput ]; then
        echo "Changing keys needs access to /dev/input and /dev/uinput. Run this, then log out and in:"
        echo "  sudo usermod -aG input $(id -un)"
        echo "Note: every program you run can then read what you type on any keyboard."
        exit 1
    fi
else
    echo "Connect the keyboard with its USB cable first (61W: then press Fn+T), and run this again."
    exit 1
fi

app="$HOME/.local/share/zeb-ninja"
icons="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$app/zebninja" "$icons" "$HOME/.local/bin" "$HOME/.local/share/applications"
cp zebninja/*.py zebninja/style.css "$app/zebninja/"
cp icon.svg "$icons/io.github.zebninja.Linux.svg"

cat > "$HOME/.local/bin/zeb-ninja" <<EOF
#!/bin/sh
PYTHONPATH="$app" exec /usr/bin/python3 -m zebninja "\$@"
EOF
chmod +x "$HOME/.local/bin/zeb-ninja"

cat > "$HOME/.local/share/applications/io.github.zebninja.Linux.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ZEB-Max Ninja
Comment=Keyboard key assignments, macros and lighting
Exec=$HOME/.local/bin/zeb-ninja
Icon=io.github.zebninja.Linux
Categories=Settings;HardwareSettings;
EOF

if [ "$model" = 61 ]; then
    units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
    mkdir -p "$units"
    cp zeb-ninja-keys.service "$units/"
    systemctl --user daemon-reload
    systemctl --user enable zeb-ninja-keys.service
    systemctl --user restart zeb-ninja-keys.service
fi

rule=/etc/udev/rules.d/70-zeb-ninja.rules
if ! cmp -s 70-zeb-ninja.rules "$rule" || { [ "$model" = 61 ] && ! [ -w "$usb/power/control" ]; }; then
    echo "Installing the udev rule (needs sudo)..."
    if ! sudo install -m 644 70-zeb-ninja.rules "$rule"; then
        [ "$model" = 61 ] && echo "Keys and macros work, but the light can't be controlled. Run this again to set that up."
        exit 1
    fi
    sudo udevadm control --reload
    if [ "$model" = 61 ]; then
        sudo udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=0603 --attr-match=idProduct=9800
        sudo udevadm settle
    else
        sudo udevadm trigger --subsystem-match=hidraw
        echo "Replug the keyboard."
    fi
fi
echo "Done. Run: zeb-ninja"
