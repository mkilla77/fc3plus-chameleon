# FC III+ Chameleon

A Final Cartridge III+ 4.1 (SAM and EDK, 2015) made for the Turbo Chameleon 64. The FC3 underneath is unchanged:
Desktop, freezer, fast loader, BASIC extensions and monitor work as before.

## Download

**[fc3plus_cham_2.51.zip](https://github.com/mkilla77/fc3plus-chameleon/releases/download/v2.51/fc3plus_cham_2.51.zip)**
(release [v2.51](https://github.com/mkilla77/fc3plus-chameleon/releases/tag/v2.51)):
- `fc3plus_cham_2.51.crt` for VICE, `fc3plus_cham_2.51.rom` for the Chameleon;
- `fc3plus_cham.txt`: the documentation (also in [docs/fc3plus_cham.txt](docs/fc3plus_cham.txt));
- `fc3plus_cham_patcher_2.51\`: the patcher (the contents of this repository).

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

## Set-up (Turbo Chameleon 64)

1. Copy `fc3plus_cham_2.51.rom` to the SD card as `CHAM64\SLOT3.ROM` (keep a copy of your old file).
2. Chameleon menu > Options: boot from SD card = on; Cartridge Type Slot 3 = Final Cartridge 3; default
   Cartridge = 3; Cartridge mount slot = always slot 4 (game `.crt`s then never replace it); Turbo IEC sensitive =
   on; Write Settings.
3. Power off and on: the FC III+ Desktop comes up.

VICE: `x64sc -cartcrt fc3plus_cham_2.51.crt`.

## The patcher and JiffyDOS

Everything is included except JiffyDOS, a commercial ROM. `python fc3patcher.pyw` (Python 3 with tkinter, nothing
else to install; nothing is downloaded or sent), then **Patch**:
- without JiffyDOS: the cartridge as released, and if you like the stock Chameleon ROM set (KERNAL, BASIC,
  characters, 1541 ROM and SLOT3.ROM in a `CHAM64` folder);
- with your JiffyDOS 6.01 C64 KERNAL: the cartridge with SYSTEM > JIFFYDOS (SMON at $C000 comes with it);
- with your JiffyDOS 1541 ROM too: the Chameleon JiffyDOS ROM set.

Details: [docs/PATCHER.txt](docs/PATCHER.txt).

| Path | |
|---|---|
| `fc3patcher.pyw` | the patcher window |
| `fc3builder/` | the cartridge builder: menus, ROM patches, windows, packers, 6502 assembler |
| `light/recipe.json` | what goes into 2.51: menus, windows, patches, programs |
| `light/payloads/` | every program in the cartridge, ready to use |
| `light/bundled/` | the Final Cartridge III+ 4.1 CRT and the C64 / 1541 ROMs for the Chameleon ROM set |
| `light/licenses/` | GUI64, SMON and Multi Floppy Commander licence files |

## Credits

FC III+ Chameleon: mKilla, made with Claude (Anthropic's AI); tested on a Turbo Chameleon 64 V2 and in VICE.
Based on the Final Cartridge III+ 4.1 by SAM and EDK (2015) and the Final Cartridge III by Riska (1987).
Multi Floppy Commander with Turbo by retrochicken64; DIR MASTER 8.5 by Coghen (-CGN-), improved by
Erol/Hitmen/Tempest; GEOS 2.1e cartridge by Ilker Ficicilar (GEOS by Berkeley Softworks); TSB NEO by Arndt Dettke;
GUI64 2.3 by WebFritzi (CC BY-NC 4.0); SMON by Claus Schlereth (MIT); SIDPLAY64; C64 / 1541 ROMs by Commodore.
All belong to their authors - thank you!

Feedback is welcome, especially from other set-ups (Chameleon plugged into a C64, other cores).

Licence of the patcher's code: MIT ([LICENSE](LICENSE)); everything in `light/` keeps its own licence.
