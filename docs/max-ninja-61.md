# The wired ZEB-Max Ninja 61 (ZEB-MK1), USB `0603:9800`

What is known about its hardware, and what stands between it and lighting control from a computer. Facts were read
from one keyboard; anything marked *guess* was not confirmed.

## USB

| | |
|---|---|
| Strings | manufacturer `JP`, product `USB Keyboard` |
| Version | device 2.26, USB 1.10, full speed, 100 mA |
| Interface 0 | boot keyboard, endpoint 0x81, 8 bytes every 10 ms; output: the lock lights |
| Interface 1 | endpoint 0x82, 32 bytes every 10 ms |
| – report 1 | media keys |
| – report 2 | vendor page 0xFF00, 31 bytes in and 31 bytes out, purpose unknown |
| – report 3 | further keys, one bit each |

There is no output endpoint, no feature report and no HID LampArray (the standard for lighting control).

## Chip

Unknown; the evidence is mixed, and only the marking on the chip can settle it.

- For Sino Wealth: vendor ID `0603` belongs to Novatek, but Sino Wealth's keyboard bootloaders use it too (`0603:1020`
  and `0603:1021`, see [sinowisp](https://github.com/carlossless/sinowisp)). The
  [Genesis Thor 300](https://github.com/carlossless/smk/blob/master/docs/keyboards/genesis-thor-300.md) is a comparable
  wired keyboard: SH68F881 chip, one single-colour LED per key, a similar set of Fn shortcuts.
- Against: this keyboard has 32-byte control packets (`bMaxPacketSize0`). The Sino Wealth keyboards that could be
  compared have 8.

It is a stock controller rather than one made for Zebronics: [other owners](https://linux-hardware.org/?id=usb:0603-9800)
of `0603:9800` have reported it, one with the same descriptors and the newer version 2.28. The Brazilian TGT Sherman
Mini has the same ID; its owner [asked OpenRGB for support](https://gitlab.com/CalcProgrammer1/OpenRGB/-/issues/5900) in
September 2026, also without knowing the protocol.

## Light

- 17 modes, speed and brightness, all chosen with Fn keys and run by the keyboard.
- **The colours are fixed.** An owner checked: the Q row keeps its colour in every mode, and in Zebronics' photos each
  row always has the same one. Each row evidently has LEDs of a single colour, so no software can change the colours. At
  most it could change modes, speed and brightness, which the Fn keys already do, or which keys are lit.

- **Sleep turns the light off.** When Linux lets the keyboard sleep (USB autosuspend) the light goes out. It comes back in
  the same mode when Linux wakes it or a key is pressed, and that key press is not lost. Tested by an owner with
  `tools/light61.py` on version 2.26. This is what the app's light control uses.
- The lock lights (Num, Caps, Scroll, Compose, Kana) do not affect it.

## Software

None is known. Zebronics offers programs for the 61W and 104W, but not for this model. A search for the ID `0603:9800`
in the 11 keyboard and mouse programs on its driver page found nothing. TGT's driver page has no program for its
Sherman keyboards either.

## Ways forward

1. `tools/probe61.py` listens on report 2 while the lighting keys are used. It sends no data.
2. Open the case and read the chip's marking.
3. If it is a supported Sino Wealth chip: read the firmware out with a programmer
   ([sinodude](https://github.com/karstx/sinodude), an Arduino Nano) and look up what report 2 does. With a full copy,
   an open firmware such as [SMK](https://github.com/carlossless/smk) becomes an option too.

**Do not write guesses to report 2, and do not run sinowisp on this keyboard before its chip is known.** Its messages
may start a firmware update, and even reading with sinowisp changes the flash. That can leave a keyboard that no
longer works.
