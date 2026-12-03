# FC III+ Chameleon

A Final Cartridge III+ 4.1 (SAM and EDK, 2015) made for the Turbo Chameleon 64. The FC3 underneath is unchanged:
Desktop, freezer, fast loader, BASIC extensions and monitor work as before.

## Download

Release [v2.51](https://github.com/mkilla77/fc3plus-chameleon/releases/tag/v2.51):
- [fc3plus_cham_2.51.zip](https://github.com/mkilla77/fc3plus-chameleon/releases/download/v2.51/fc3plus_cham_2.51.zip)
  (485 KB): `.crt` for VICE, `.rom` for the Chameleon, documentation, patcher.
- [fc3plus_cham_2.51_full.zip](https://github.com/mkilla77/fc3plus-chameleon/releases/download/v2.51/fc3plus_cham_2.51_full.zip)
  (1.5 MB): everything except JiffyDOS: the full FC3+ Builder app (projects, every program, ROM patches, Desktop
  windows, CRT import, Chameleon ROM sets), the patcher, the command line, all tools and programs used in the
  cartridge, tests and the technical README. Start with `RELEASE.txt`.

This repository has the patcher's sources only: **no ROMs, no `.crt`**.

## What's different

- **Desktop:** click-to-open menus, date and time in the menu bar (24 h, from the Chameleon RTC or an SD2IEC),
  Time / Date / Alarm settings that also set the RTC, SAVE SETTINGS for the Preferences, new INFO pages (one shows
  the Chameleon's RTC, core, turbo, REU and video mode).
- **SYSTEM menu:** C64 OS BOOT, GEOS 2.1e from ROM, GEOS BOOT, GUI64 2.3, TSB BASIC (Tuned Simons' BASIC with
  TSB.MON), FC3 BASIC.
- **TOOLS menu:** Multi Floppy Commander with Turbo 1.62
  ([retrochicken64](https://gitlab.com/retro3872809/commodore-64/mfcwt)), DIR MASTER 8.5, SIDPLAY64.
- **Chameleon:** the freezer menu and FC3's fast loader switch to 1 MHz while they run, so they work with turbo
  on. White button = restart the running system (else FC3 BASIC), red = Desktop.

The full description, the set-up, known limits and credits: [docs/fc3plus_cham.txt](docs/fc3plus_cham.txt).

## Set-up (Turbo Chameleon 64)

1. Copy `fc3plus_cham_2.51.rom` to the SD card as `CHAM64\SLOT3.ROM` (keep a copy of your old file).
2. Chameleon menu > Options: boot from SD card = on; Cartridge Type Slot 3 = Final Cartridge 3; default
   Cartridge = 3; Cartridge mount slot = always slot 4 (game `.crt`s then never replace it); Turbo IEC sensitive =
   on; Write Settings.
3. Power off and on: the FC III+ Desktop comes up.

VICE: `x64sc -cartcrt fc3plus_cham_2.51.crt`.

## JiffyDOS and the patcher

JiffyDOS is not included: it is a commercial ROM. If you own JiffyDOS 6.01, the patcher builds the same cartridge
with SYSTEM > JIFFYDOS from your own file. It can also make a complete Chameleon ROM set (KERNAL, BASIC,
characters, 1541 / JiffyDOS 1541) from your ROM files.

- Windows (or any system) with Python 3 and tkinter; nothing else to install, nothing is downloaded or sent.
- `python fc3patcher.pyw`, give your files (each is checked by size and content), press **Patch**.
- Required: the Final Cartridge III+ 4.1 CRT. Optional: JiffyDOS C64 KERNAL, Multi Floppy Commander with Turbo
  CRT, GEOS 2.1e cartridge, TSB NEO disk, SIDPLAY64, DIR MASTER 8.5. A tool you don't give is left out.

Details: [docs/PATCHER.txt](docs/PATCHER.txt).

| Path | |
|---|---|
| `fc3patcher.pyw` | the patcher window |
| `fc3builder/` | the cartridge builder: menus, ROM patches, windows, packers, 6502 assembler |
| `tools/` | converters: Multi Floppy Commander CRT, GEOS / GUI64, DIR MASTER |
| `light/recipe.json` | what goes into 2.51: menus, windows, patches, which input each tool comes from |
| `light/payloads/` | the programs that may be shared: our boot loaders, SMON, GUI64 (with `light/licenses/`) |

## Credits

FC III+ Chameleon: mKilla, made with Claude (Anthropic's AI); tested on a Turbo Chameleon 64 V2 and in VICE.
Based on the Final Cartridge III+ 4.1 by SAM and EDK (2015) and the Final Cartridge III by Riska (1987).
Multi Floppy Commander with Turbo by retrochicken64; DIR MASTER 8.5 by Coghen (-CGN-), improved by
Erol/Hitmen/Tempest; GEOS 2.1e cartridge by Ilker Ficicilar (GEOS by Berkeley Softworks); TSB NEO by Arndt Dettke;
GUI64 2.3 by WebFritzi (CC BY-NC 4.0); SMON by Claus Schlereth (MIT); SIDPLAY64. All belong to their authors -
thank you!

Feedback is welcome, especially from other set-ups (Chameleon plugged into a C64, other cores).

Licence of the patcher's code: MIT ([LICENSE](LICENSE)); the included programs keep their own licences.
