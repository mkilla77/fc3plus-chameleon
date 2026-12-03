"""FC3+ 4.1 cartridge builder: Tools menu contents, JiffyDOS menu item, ROM patches. Sources are only read.

A project (JSON, paths relative to the project file) looks like:
{
  "base": "path/to/FC_III_4.1.crt",                      16-bank FC3+ 4.1 CRT (banks 0-3 = FC3, 4-15 = tools)
  "output": "build/fc3plus.crt",                          where Build writes (and "write_bin": true adds a raw .bin)
  "patches": ["clock", "24h", "rtc", "sticky", "version"],
  "version": {"bar": "2.10", "title": "...", "line": "..."},
  "jiffydos": "path/to/JiffyDOS_C64.bin",                optional SYSTEM menu item below BASIC
  ("base" and "jiffydos" may also be "rom:fc3base" / "rom:jiffydos_c64": your own licensed ROM files, set once in
   the app's Tools > Licensed ROMs or with "fc3cli.py roms set"; see roms.py)
  "tools": [                                              Tools menu order, at most 17, labels at most 16 characters
    {"label": "DIR MASTER", "keep": "DIR MASTER"},       keep a stock FC3+ tool where it is
    {"label": "SMON", "prg": "x.prg", "start": "jmp"},   new tool; start "run" ($0801 default) / "jmp" / "$C000"
    {..., "pack": true}, {..., "pokes": [[addr, val], [addr, v1, v2, ...]]}
    {..., "ram_pokes": [[addr, v1, ...]]}  written by the start-up code even inside the program (its ROM copy, which
                                           JiffyDOS may share, stays unchanged)
    {..., "env": false}                    SYSTEM program without the environment marker: white = FC3 BASIC
    {..., "menu": "none"}                  no menu entry, label or start-up stub: only its ROM copy, for
                                           jiffydos_extras (e.g. SMON for JiffyDOS)
  ]
}
How a new tool starts: the Tools menu jumps to its boot stub (KERNAL reset, then a copier at $0340). The copier copies
the program from bank segments to its load address (packed: to a RAM buffer, then unpacks with the depacker that comes
in front of the data), switches the cartridge off ($DFFF = $30, like the stock stubs) and RUNs or jumps to it.
JiffyDOS: KERNAL to RAM $E000, BASIC ROM copied into the RAM beneath it, $01 = $35, reset through the RAM KERNAL
(IOINIT keeps $01 = $35, RAMTAS stops at $A000). Never touched: bank 14 $BE00-$BF7F (clock patch code).
"""
import hashlib, json, os, re

from .asm6502 import assemble
from . import lz, lzb, windows, patches as fc3patches

PACKERS = {'lz': lz, 'lzb': lzb}

BANK, CHIP = 16384, 16400
LABEL_LO, LABEL_HI = 0xA874, 0xA950        # bank 1 Tools labels; $A950 = JIFFYDOS label, $A960 = rtc patch code
JIFFY_LABEL = 0xA950
ROWS, ROWS_RAM = 0xBED8, 0xC178            # bank 0 Tools item records (copied to RAM $C178 at reset; RAM = ROM + $2A0)
TOOLS_BAR_HEIGHT = 0xBECF                  # bank 0: TOOLS bar entry ($BEC8) height = 8 * items + 1
JUMPS = 0x9F80                             # bank 2 jump table: $DFFF value, entry lo, entry hi, $FF
MAXTOOLS = 17                              # item-record slots shared by Tools entries and extra SYSTEM/CLOCK items
MENUS = ('tools', 'system', 'clock', 'info', 'none')   # none: in ROM for JiffyDOS only (jiffydos_extras), no entry
# SYSTEM menu built-in items: RAM record, bank-2 address of the item-position byte in its handler install call
SYSTEM_BUILTIN = {'BASIC': (0xC0A2, 0xAB59), 'FINAL KILL': (0xC0AA, 0x991B),
                  'FREEZER': (0xC0B2, 0x993D), 'REDRAW': (0xC0BA, 0x992C)}
SYSTEM_DEFAULT = ['BASIC', 'JIFFYDOS', 'FINAL KILL', 'FREEZER', 'REDRAW']
SYSTEM_BAR, CLOCK_BAR = 0xBDCA, 0xBDE8     # bank 0 bar entries (first item at +2, height +7, width +8)
CLOCK_SETTINGS_NEXT = 0xBE78               # bank 0: "next" of the last CLOCK item (SETTINGS)
CLOCK_BUILTIN_ITEMS = 3                    # TIME, ALARM, SETTINGS
INFO_BAR = 0xBDC0                          # bank 0: INFO bar entry (DESKTOP, VERSION)
INFO_VERSION_NEXT = 0xBDFA                 # bank 0: "next" of VERSION, the last INFO item
INFO_BUILTIN_ITEMS = 2
JIFFY_FKEYS = 0xF672                       # JiffyDOS F1,F3,F5,F7,F2,F4,F6,F8 texts, 27 bytes, zero-terminated
PROJECT_BAR = 0xBDD4                       # bank 0: PROJECT bar entry (10 bytes), unused with patch merge: one more record
JIFFY_SLOT = 0xBEBE                        # bank 0: record over the FC3+ editor's "*TOOLSPTR*" marker
LAUNCH_AT, LAUNCH_END = 0xBF89, 0xBFF1     # bank 2 free area: shared launcher for SYSTEM/CLOCK items
MAX_LAUNCH = 12          # compact handlers (3 bytes each, see below); the ROM 7-14 5-byte form fits 9
RAM_DELTA = 0x2A0
MAXLABEL = 16
COPIER_AT = 0x0340
RESERVED = [(14, 0xBE00, 0xBFF0)]   # ROM patch code (rtc: SD2IEC part, date); same page as before
TOTAL_TOOL_PAGES = 12 * 64

STOCK = {
    '15 SEC. FORMAT': (4, 0x8000, 0x8450), '1541 ALPS TEST': (4, 0x8450, 0x99F0),
    'CASSETTE AZIMUTH': (4, 0x99F0, 0xA1F0), 'COPY 190': (4, 0xA1F0, 0xC000),
    '64 DOCTOR': (5, 0x8000, 0xADF0), 'MENU MAKER': (5, 0xADF0, 0xC000),
    'COPY Q V2.0': (6, 0x8000, 0xA5F0), 'MONITOR TEST': (6, 0xA5F0, 0xC000),
    'DIR MASTER': (7, 0x8000, 0xA1F5), 'DISK DOCTOR': (8, 0x8000, 0xC000), 'DISK WIZARD': (9, 0x8000, 0xC000),
    'FAST FILE COPY': (10, 0x8000, 0xC000), 'LOGO EDITOR': (11, 0x8000, 0xC000),
    'NO BLOCKS BOOT': (12, 0x8000, 0xC000), 'SUPER SPRITER': (13, 0x8000, 0xC000),
    'TURBO 250': (14, 0x8000, 0xBFF0), 'SIMONS BASIC': (15, 0x8000, 0xC000),
}
STOCK_JUMP = {   # stock jump-table entries ($DFFF value, entry address), in stock menu order
    '15 SEC. FORMAT': (0x44, 0x8010), '1541 ALPS TEST': (0x44, 0x8460), '64 DOCTOR': (0x45, 0x8010),
    'CASSETTE AZIMUTH': (0x44, 0x9A00), 'COPY 190': (0x44, 0xA200), 'COPY Q V2.0': (0x46, 0x8010),
    'DIR MASTER': (0x47, 0x8010), 'DISK DOCTOR': (0x48, 0x8010), 'DISK WIZARD': (0x49, 0x8010),
    'FAST FILE COPY': (0x4A, 0x8010), 'LOGO EDITOR': (0x4B, 0x8010), 'MENU MAKER': (0x45, 0xAE00),
    'MONITOR TEST': (0x46, 0xA600), 'NO BLOCKS BOOT': (0x4C, 0x8010), 'SIMONS BASIC': (0x4F, 0x8000),
    'SUPER SPRITER': (0x4D, 0x8010), 'TURBO 250': (0x4E, 0x8010),
}

COPY_LOOP = r"""
* = $0340
cp:
  ldy #$00
seg:
  lda table,y           ; $DFFF value of the segment's bank (0 = end of table)
  beq done
  sta $DFFF
  lda table+1,y         ; source page
  sta src+2
  lda table+3,y         ; destination page
  sta dst+2
  lda table+2,y         ; page count
  tax
  sty ysave
pg:
  ldy #$00
by:
src:
  lda $8000,y
dst:
  sta $0000,y
  iny
  bne by
  inc src+2
  inc dst+2
  dex
  bne pg
  ldy ysave
  iny
  iny
  iny
  iny
  bne seg
done:
  lda #$70              ; cartridge off; bit 6 = 1 keeps the cartridge's NMI line released. The stock stubs' $30
  sta $DFFF             ; held it low, so the freeze button (white) got no NMI edge: Ultimax under the program, halt
{DONE}
ysave:
  .byte $00
table:
{TABLE}
"""
DONE_UNPACK = r"""  lda #$34              ; all RAM while unpacking (buffer may sit under BASIC ROM)
  sta $01
  lda #<{STREAM}
  sta $FB
  lda #>{STREAM}
  sta $FC
  lda #<{LOAD}
  sta $FD
  lda #>{LOAD}
  sta $FE
  jsr {BUF}
  lda #$37
  sta $01
"""
DONE_START = r"""  lda #$00              ; BASIC / KERNAL top of memory = $A000 (RAMTAS stopped at the cartridge)
  sta $37
  sta $0283
  lda #$A0
  sta $38
  sta $0284
  lda #<{ENDP}
  sta $2D
  lda #>{ENDP}
  sta $2E
  lda #$1B
  sta $D011
{PRESTART}  cli
{START}"""
START_RUN = """  jsr $A533             ; relink the BASIC lines
  jsr $A659             ; CLR and point TXTPTR at the program start
  jmp $A7AE             ; = RUN
"""
DONE_JIFFY = r"""  ldy #$00              ; copy the BASIC ROM into the RAM beneath it
  ldx #$20
bl:
  lda $A000,y
  sta $A000,y
  iny
  bne bl
  inc bl+2
  inc bl+5
  dex
  bne bl
  lda #$00              ; no stale CBM80 cartridge signature in RAM
  sta $8004
  lda #$35              ; BASIC and KERNAL from RAM, I/O on
  sta $01
  jmp ($FFFC)           ; reset through the JiffyDOS KERNAL
"""
STUB = r"""
* = {ENTRY}
entry:
  ldx #$FF
  sei
  txs
  cld
  jsr $FDA3             ; IOINIT
  jsr $FD50             ; RAMTAS
  jsr $FD15             ; RESTOR
  jsr $FF5B             ; CINT
  jsr $E453             ; BASIC vectors
  jsr $E3BF             ; BASIC RAM init
  sei
  ldx #$00
cl:
  lda blob,x
  sta $0340,x
  inx
  cpx #{BLOBLEN}
  bne cl
  jmp $0340
blob:
{BLOB}
"""
LAUNCHER = r"""
* = $BF89
{HANDLERS_FIRST}launch:                 ; X = 3 * item: copy a trampoline to $0160, fill in bank / entry, start it like a Tools entry
  sei
  ldy #$07
lt1:
  lda ltramp,y
  sta $0160,y
  dey
  bpl lt1
  lda ltab,x
  sta $0161
  lda ltab+1,x
  sta $0166
  lda ltab+2,x
  sta $0167
  jmp $0160
ltramp:                 ; LDA #bank / STA $DFFF / JMP entry
  .byte $A9, $00, $8D, $FF, $DF, $4C, $00, $00
{HANDLERS}ltab:
{TABLE}
"""


# ---- patch "buttons" (Turbo Chameleon 64: red = reset, white = freeze)
# Colour RAM nybbles $DBE8-$DBEE (not shown, kept over a reset; the date patch uses $DBF3-$DBFF):
#   $DBE8/$DBE9 = $A/$5 + $DBEA = k: an environment (SYSTEM program or JIFFYDOS, launcher item k) is running;
#   $DBED/$DBEE = $F/$2: the Desktop's FREEZER item asked for the freezer.
ENV_MARK = """  lda #$0A              ; buttons: environment k runs (the white button restarts it)
  sta $DBE8
  lda #$05
  sta $DBE9
  lda #${K:02X}
  sta $DBEA
"""
# freeze entry ($BFA0 in banks 0 and 3, reached through the NMI vector in Ultimax mode): the FREEZER item -> the
# freezer as before; the freeze button -> WHITE in a Tools bank, through a stub at $0100 (never returns)
NMI_HOOK = r"""
* = {ORG}
  sei
  pha
  lda $DBED
  and #$0F
  cmp #$0F
  bne white
  lda $DBEE
  and #$0F
  cmp #$02
  bne white
  lda #$00
  sta $DBED
  lda $00
  jmp $FFA4             ; the original freeze entry, after "SEI / PHA / LDA $00"
white:
  ldx #11
w1:
  lda stub,x
  sta $0100,x
  dex
  bpl w1
  jmp $0100
stub:                   ; $01 = $37 first: with $35 (JiffyDOS in RAM) the cartridge's $A000-$BFFF isn't visible
  .byte $A9, $37, $85, $01, $A9, {RB}, $8D, $FF, $DF, $4C, <{RT}, >{RT}
"""
WHITE = r"""
* = {ORG}
white:                  ; the white button: restart the running environment, else FC3 BASIC
  ldx #$FF
  txs
  cld
  lda #$2F
  sta $00
  lda #$37
  sta $01
  jsr $FDA3             ; IOINIT
  lda $DBE8
  and #$0F
  cmp #$0A
  bne bas
  lda $DBE9
  and #$0F
  cmp #$05
  bne bas
  lda $DBEA
  and #$0F
  cmp #{NLAUNCH}
  bcs bas
  sta $02
  asl
  adc $02               ; X = 3 * k for the launcher table
  tax
  ldy #7
e1:
  lda envstub,y
  sta $0100,y
  dey
  bpl e1
  jmp $0100
bas:
  lda #$1B              ; the FC3 cold start pulls these: "screen was on" and the keyboard row with RUN/STOP held,
  pha                   ; so it goes to FC3 BASIC
  lda #$7F
  pha
  ldy #7
b1:
  lda basstub,y
  sta $0100,y
  dey
  bpl b1
  jmp $0100
envstub:                ; LDA #$42 / STA $DFFF / JMP launch (bank 2 launcher, X = 3k)
  .byte $A9, $42, $8D, $FF, $DF, $4C, <{LAUNCH}, >{LAUNCH}
basstub:                ; LDA #$40 / STA $DFFF / JMP $8057 (FC3 cold start, after it saved $D011 / $DC01)
  .byte $A9, $40, $8D, $FF, $DF, $4C, $57, $80
"""
# the FREEZER item (bank 2 $9DA0) and bank 1's freeze trigger ($ABF1): "LDA #0 / STA $D015" -> JSR FSET
FSET = """
* = {ORG}
  lda #$0F
  sta $DBED
  lda #$02
  sta $DBEE
  lda #$00
  sta $D015
  rts
"""
# FC3 cold start, Desktop path ($80B1 "LDA #$80 / STA $02A8"): forget the environment first
CLR_HOOK = """
* = $9DF4
  lda #$00
  sta $DBE8
  lda #$80
  sta $02A8
  rts
"""


# ---- patch "fastload": FC3's fast loader at 1 MHz (its transfer loop is cycle-timed; with the Chameleon turbo
# on, loads come back damaged). FC3's LOAD (bank 0 jump table $9900: JMP $99E3; the LOAD vector $0330 = $DE21 glue,
# Y = load / verify flag) goes through a Tools bank T with "bank hops": a STA $DFFF switches the bank and the next
# instruction comes from the other bank at the next address. Nothing is pushed: FC3's fallback paths ($99C9, $99D6)
# pull the glue's stack bytes by hand.
# Bank 0:  $9901       -> $BD97 (was $99E3)
#          $BD97 SEI / LDA #T / STA $DFFF          -> T $BD9D: JMP wrap (turbo off)
#          $9FDB JMP $99E3                         <- T $9FD6 hop (the load itself)
#          $9B7F JMP $9FDE                         (was JMP $F5A9: the fast load's successful end, IRQs on)
#          $9FDE SEI / LDA #T / STA $DFFF          -> T $9FE4: JMP after (turbo back on)
#          $9FE4 CLI / JMP $F5A9                   <- T $9FDF hop ($F5A9 = KERNAL: CLC / LDX $AE / LDY $AF / RTS)
# The turbo state is kept in colour RAM: $DBEF = $D0F3 bits 7-4, $DBF0 = $9 while saved
# (during the load bits 7-5 = 0: manual setting, 1 MHz; then bits 7-5 go back). Loads that end
# elsewhere (KERNAL fallback, errors) leave it saved; the next fast load puts it back.
FASTLOAD_T = r"""
* = $BD00
wrap:
  lda #$2A
  sta $D0FE
  lda $DBF0
  and #$0F
  cmp #$09
  beq w1
  lda $D0F3
  lsr
  lsr
  lsr
  lsr
  sta $DBEF
  lda #$09
  sta $DBF0
w1:
  lda $D0F3             ; bit 7 turbo, bit 6 "switchable with the button" (then the button wins), bit 5 the
  and #$1F              ; $D030 mirror: all off = manual setting, 1 MHz
  sta $D0F3
  lda #$FF
  sta $D0FE
  jmp $9FD6
after:
  lda #$2A
  sta $D0FE
  lda $DBF0
  and #$0F
  cmp #$09
  bne a1
  lda #$00
  sta $DBF0
  lda $DBEF             ; saved bits 7-4 -> bits 7-5 back into $D0F3
  asl
  asl
  asl
  asl
  and #$E0
  pha
  lda $D0F3
  and #$1F
  tsx
  ora $0101,x
  sta $D0F3
  pla
a1:
  lda #$FF
  sta $D0FE
  jmp $9FDF

* = $BD9D
  jmp wrap

* = $9FD6
  lda #$40
  sta $DFFF
* = $9FDF
  lda #$40
  sta $DFFF
  jmp after             ; $9FE4: where bank 0's hop at $9FDE lands
"""


# ---- patch "fc3basic": every way into FC3 BASIC (Desktop BASIC item: bank 0 $801B; RUN/STOP held during a reset
# and the Chameleon's white button: $80C4) goes through FC3BASIC in the fastload bank T. It clears $BE bit 7 (the
# Desktop clock, which otherwise keeps running in BASIC's interrupts after the Desktop: occasional hangs), sets the
# FC3 BASIC colours (blue border and background, white text; plain BASIC keeps the classic colours) and does what
# $80CE did: memory top $A000, then BASIC's cold start ($E397) with the cartridge off, through a stub at $0100.
# It resets the stack first: with FC3's SP ($FC after the Desktop item) BASIC's init ($E3F8: STX $01FC / $01FD)
# overwrote its own return address and returned into page 1 (the window routine at $0168-$019F): halts or a BRK.
# Bank 0:  $801C / $80C4 -> $9FB9: SEI / LDA #T / STA $DFFF -> T $9FBF: JMP fc3basic
FC3BASIC_T = r"""
* = $9F00
fc3basic:
  ldx #$FF              ; stack reset: FC3 entered BASIC's cold start with SP = $FC, and BASIC's init writes
  txs                   ; $01FC/$01FD, i.e. its own JSR $E3BF return address -> RTS into page 1 (halts / BRK)
  lda #$2A              ; Chameleon turbo back if a program switched it off and saved it (MFCWT's start program:
  sta $D0FE             ; $DBF1 = $D0F3 bits 7-4, $DBF2 = $9), e.g. after the white button in MFCWT
  lda $DBF2
  and #$0F
  cmp #$09
  bne fbt
  lda #$00
  sta $DBF2
  lda $DBF1
  asl
  asl
  asl
  asl
  and #$E0
  sta $02
  lda $D0F3
  and #$1F
  ora $02
  sta $D0F3
fbt:
  lda #$FF
  sta $D0FE
  jsr $FDA3             ; IOINIT: CIA timer interrupt etc. The Desktop runs on a VIC raster interrupt and its BASIC
  jsr $FF5B             ; item never restarted the CIAs (after the Chameleon menu: no cursor, no keys). CINT: VIC
  asl $BE
  lsr $BE
  lda #$06
  sta $D020
  sta $D021
  lda #$01
  sta $0286
  ldx #$00
  ldy #$A0
  jsr $FE2D
  lda #$E3              ; RTS -> $E397
  pha
  lda #$96
  pha
  ldx #6
fb1:
  lda bstub,x
  sta $0100,x
  dex
  bpl fb1
  jmp $0100
bstub:                  ; LDA #$70 / STA $DFFF / CLI / RTS (as FC3's $DE0F, with interrupts back on)
  .byte $A9, $70, $8D, $FF, $DF, $58, $60

* = $9FBF
  jmp fc3basic
"""


class BuildError(Exception):
    pass


def petscii(label):
    out = bytearray()
    for ch in label:
        c = ord(ch)
        if 'A' <= ch <= 'Z':
            out.append(c | 0x80)
        elif 0x20 <= c <= 0x3F:
            out.append(c)
        else:
            raise BuildError('label %r: character %r not allowed (use A-Z, digits, space, punctuation)' % (label, ch))
    return bytes(out)


def check_label(label):
    if not label:
        return 'label is empty'
    if len(label) > MAXLABEL:
        return 'label longer than %d characters' % MAXLABEL
    bad = [ch for ch in label if not ('A' <= ch <= 'Z' or 0x20 <= ord(ch) <= 0x3F)]
    return 'characters not allowed: %s' % ''.join(sorted(set(bad))) if bad else None


def bytes_directive(b):
    return '\n'.join('  .byte ' + ', '.join('$%02X' % x for x in b[i:i + 16]) for i in range(0, len(b), 16))


JIFFY_FKEYS_STOCK = b'@$:*\r\x00/\x00^\x00%\x00@D\x00@T\x00_\x00@  "S:\x00'
JIFFY_FKEYS_SMON = b'@$\r\x00/\x00^\x00%\x00@D\x00@T\x00_\x00S\xd949152\r\x00'   # F1 "@$", F8 "sY49152" + RETURN


def jiffy_kernal(path, smon_key=False):
    k = bytearray(open(path, 'rb').read())
    if len(k) != 8192:
        raise BuildError('JiffyDOS KERNAL must be 8192 bytes')
    def at(a, old, new):
        o = a - 0xE000
        if k[o:o + len(old)] != old:
            raise BuildError('JiffyDOS $%04X: found %s, expected %s (not a C64 JiffyDOS KERNAL?)' % (a, k[o:o + len(old)].hex(), old.hex()))
        k[o:o + len(new)] = new
    at(0xFDD5, bytes.fromhex('A9E78501'), bytes.fromhex('A9E58501'))           # IOINIT: keep $01 = $35 (RAM KERNAL)
    at(0xFD67, bytes.fromhex('A8A90385C2E6C2'), bytes.fromhex('A200A0A04C8CFD'))  # RAMTAS: memory top $A000, no test
    if smon_key:
        at(JIFFY_FKEYS, JIFFY_FKEYS_STOCK, JIFFY_FKEYS_SMON)
    return bytes(k)


_pack_cache = {}


def packed(body, packer='lz'):
    mod = PACKERS[packer]
    key = (packer, hashlib.sha1(body).digest())
    if key not in _pack_cache:
        stream = mod.pack(body)
        if mod.unpack(stream) != body:
            raise BuildError('packer round-trip failed')
        _pack_cache[key] = stream
    return _pack_cache[key]


def merge_prgs(label, main, extras):
    """main (load, body) plus extra (path, load, body) files -> one image (gaps filled with $00)"""
    parts = [(label, main[0], main[1])] + [(os.path.basename(p), l, b) for p, l, b in extras]
    lo = min(l for _, l, _ in parts)
    hi = max(l + len(b) for _, l, b in parts)
    img = bytearray(hi - lo)
    used = bytearray(hi - lo)
    for name, l, b in parts:
        o = l - lo
        if any(used[o:o + len(b)]):
            raise BuildError('%s: %s overlaps another file of this entry' % (label, name))
        img[o:o + len(b)] = b
        used[o:o + len(b)] = bytes([1]) * len(b)
    return lo, bytes(img)


def read_prg(path):
    prg = open(path, 'rb').read()
    if len(prg) < 3:
        raise BuildError('%s is not a PRG file' % path)
    return prg[0] | prg[1] << 8, prg[2:]


def load_project(path):
    proj = json.load(open(path, encoding='utf-8'))
    proj.setdefault('tools', [])
    proj.setdefault('patches', [])
    return proj


def save_project(proj, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(proj, f, indent=2)
        f.write('\n')


def resolve_path(p, base_dir):
    """a project path: "rom:<name>" = one of your licensed ROM files (Tools > Licensed ROMs, roms.py), else a path
    relative to the project folder"""
    if p.startswith('rom:'):
        from . import roms
        return roms.lookup(p[4:])
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base_dir, p))


def check_base(base):
    """None if 'base' (CRT bytes) is the unmodified FC3+ 4.1, else what is wrong"""
    if not (base[:16] == b'C64 CARTRIDGE   ' and len(base) == 64 + 16 * CHIP):
        return 'base must be a 16-bank (256 KB) FC3+ CRT'
    for name, (b, a, e) in STOCK.items():
        nb, na = (14, 0xBFF0) if name == 'SIMONS BASIC' else (b, a)
        o = 64 + nb * CHIP + 16 + na - 0x8000
        n = bytes(base[o:o + 16]).rstrip(b'.\x00').decode('latin1')
        if not name.startswith(n[:10].rstrip('.')):
            return 'base is not the unmodified FC3+ 4.1 (stock %s missing at bank %d $%04X)' % (name, b, a)
    return None


def build_image(proj, base_dir, log=None):
    """-> (crt bytes, report dict). Raises BuildError with a readable message."""
    log = log or (lambda *a: None)
    rel = lambda p: resolve_path(p, base_dir)
    if not proj.get('base'):
        raise BuildError('no base CRT set')
    base_path = rel(proj['base'])
    if not os.path.exists(base_path):
        raise BuildError('base CRT not found: %s' % base_path)
    base = open(base_path, 'rb').read()
    err = check_base(base)
    if err:
        raise BuildError(err)
    banks = [bytearray(base[64 + i * CHIP + 16:64 + i * CHIP + 16 + BANK]) for i in range(16)]
    tools = proj.get('tools', [])
    packer = proj.get('packer') or 'lz'
    if packer not in PACKERS:
        raise BuildError('packer must be one of: ' + ', '.join(PACKERS))
    for t in tools:
        err = check_label(t.get('label', ''))
        if err:
            raise BuildError('%r: %s' % (t.get('label', ''), err))
        if 'keep' in t and t['keep'] not in STOCK:
            raise BuildError('unknown stock tool %r' % t['keep'])
        if 'keep' not in t and 'prg' not in t and 'window' not in t:
            raise BuildError('%s: no program file' % t['label'])
        if 'window' in t and t.get('menu', 'tools') == 'tools':
            raise BuildError('%s: a window goes in the SYSTEM, CLOCK or INFO menu' % t['label'])
        if t.get('menu', 'tools') not in MENUS:
            raise BuildError('%s: menu must be one of %s' % (t['label'], ', '.join(MENUS)))
    labels = [t['label'] for t in tools]
    if len(set(labels)) != len(labels):
        raise BuildError('two entries have the same label')
    menu_of = lambda t: t.get('menu', 'tools')
    n_tools = sum(1 for t in tools if menu_of(t) == 'tools')
    n_extra = sum(1 for t in tools if menu_of(t) not in ('tools', 'none'))
    for t in tools:
        if menu_of(t) == 'none' and t['label'] not in (proj.get('jiffydos_extras') or []):
            raise BuildError('%s: menu "none" is only for programs JiffyDOS also loads (jiffydos_extras)' % t['label'])
        if menu_of(t) == 'none' and 'window' in t:
            raise BuildError('%s: a window needs a menu' % t['label'])
    if n_tools == 0:
        raise BuildError('the Tools menu needs at least one entry')
    slots = MAXTOOLS + (1 if 'merge' in proj.get('patches', []) else 0)
    if n_tools + n_extra > slots:
        raise BuildError('Tools entries plus SYSTEM/CLOCK/INFO items share %d slots (you have %d + %d)' % (slots, n_tools, n_extra))
    if n_extra + (1 if proj.get('jiffydos') else 0) > MAX_LAUNCH:
        raise BuildError('at most %d SYSTEM/CLOCK/INFO items (incl. JIFFYDOS)' % MAX_LAUNCH)
    kept = {t['keep'] for t in tools if 'keep' in t}

    # 1. free the stock tools that are not kept
    for name, (b, a, e) in STOCK.items():
        if name not in kept:
            for x in range(a, e):
                if not any(rb == b and lo <= x < hi for rb, lo, hi in RESERVED):
                    banks[b][x - 0x8000] = 0xFF
    occupied = set()
    for name in kept:
        b, a, e = STOCK[name]
        occupied |= {(b, p) for p in range(a >> 8, (e + 255) >> 8)}
    for b, lo, hi in RESERVED:
        occupied |= {(b, p) for p in range(lo >> 8, (hi + 255) >> 8)}
    free = [(b, p) for b in range(4, 16) for p in range(0x80, 0xC0)
            if (b, p) not in occupied and all(x == 0xFF for x in banks[b][(p << 8) - 0x8000:(p << 8) - 0x8000 + 256])]

    free_total = len(free)
    win_pages = 0
    win_entries = {}
    win_report = {}

    def alloc_high(npg, what):
        """npg consecutive free pages at $A000-$BFFF of one Tools bank, from the end of the free list"""
        for k in range(len(free) - npg, -1, -1):
            seg = free[k:k + npg]
            if seg[0][1] >= 0xA0 and all(sb == seg[0][0] and sp == seg[0][1] + j for j, (sb, sp) in enumerate(seg)):
                wb_, wp_ = free[k]
                del free[k:k + npg]
                return wb_, wp_
        raise BuildError('%s: no free $A000-$BFFF pages' % what)

    date_at = None
    if 'date' in proj.get('patches', []):
        panel = 'dateset' in proj.get('patches', [])
        nav = panel and 'winnav' in proj.get('patches', [])
        npg = (len(fc3patches.date_code(0xA000, 15, panel, nav)) + 255) >> 8
        db, dp = alloc_high(npg, 'date code')
        code = fc3patches.date_code(dp << 8, db, panel, nav)
        banks[db][(dp << 8) - 0x8000:(dp << 8) - 0x8000 + len(code)] = code
        win_pages += npg
        date_at = (db, dp << 8)
    buttons_at = None
    if 'buttons' in proj.get('patches', []):
        bb_, bp_ = alloc_high(1, 'button code')
        win_pages += 1
        buttons_at = (bb_, bp_)
    buttons = buttons_at is not None
    fastload_bank = None
    if {'fastload', 'fc3basic'} & set(proj.get('patches', [])):   # pages $9F and $BD of one Tools bank (bank hops)
        for b_ in range(4, 16):
            if (b_, 0x9F) in free and (b_, 0xBD) in free:
                free.remove((b_, 0x9F))
                free.remove((b_, 0xBD))
                win_pages += 2
                fastload_bank = b_
                break
        else:
            raise BuildError('fastload / fc3basic: no Tools bank with pages $9F00 and $BD00 free')
    xlist = [i for i, t in enumerate(tools) if menu_of(t) not in ('tools', 'none')]   # launcher order (then JIFFYDOS)
    for i, t in enumerate(tools):
        if 'window' not in t:
            continue
        try:
            wnav = 'winnav' in proj.get('patches', [])
            size = len(windows.window_code(t['window'], 0xA000, 0, wnav))
            npg = (size + 255) >> 8
            wb, wp = alloc_high(npg, '%s window code' % t['label'])
            code = windows.window_code(t['window'], wp << 8, wb, wnav)
        except windows.WindowError as e:
            raise BuildError('%s: %s' % (t['label'], e))
        banks[wb][(wp << 8) - 0x8000:(wp << 8) - 0x8000 + len(code)] = code
        win_pages += npg
        win_entries[i] = (0x40 | wb, wp << 8)
        win_report[i] = {'label': t['label'], 'kind': 'window', 'bank': wb, 'addr': wp << 8, 'size': len(code),
                         'stored': len(code), 'pages': npg,
                         'what': 'Chameleon clock' if t['window'] == 'chamclock' else
                         'save settings' if t['window'] == 'savesettings' else
                         '%d page(s)' % len(windows.pages_of(t['window']))}

    # 8 KB ROM parts a program maps in itself while it runs ("rom8k"): each one fills $8000-$9FFF of a free Tools
    # bank; "bankpatch" [[address, part], ...] then gets the $DFFF value for that part ($60 | bank: 8 KB mode, NMI high)
    rom8k_bank = {}
    for i, t in enumerate(tools):
        for k, rp in enumerate(t.get('rom8k') or []):
            path = rel(rp)
            if not os.path.exists(path):
                raise BuildError('%s: ROM part not found: %s' % (t['label'], path))
            data = open(path, 'rb').read()
            if not 0 < len(data) <= 0x2000:
                raise BuildError('%s: ROM part %s must be 1-8192 bytes' % (t['label'], rp))
            for b in range(4, 16):
                need = [(b, 0x80 + j) for j in range(0x20)]
                if all(x in free for x in need):
                    break
            else:
                raise BuildError('%s: no Tools bank with $8000-$9FFF free for ROM part %d' % (t['label'], k + 1))
            for x in need:
                free.remove(x)
            banks[b][0:0x2000] = data + b'\xff' * (0x2000 - len(data))
            win_pages += 0x20
            rom8k_bank[(i, k)] = b
            log('%s: ROM part %d at bank %d $8000' % (t['label'], k + 1, b))
        # "rompatch" [[in_part, address, target_part], ...]: bank switches inside the ROM parts themselves (a part
        # that maps another part, e.g. MFCWT's "LDA #n / STA $DE00" -> "LDA #$6b / STA $DFFF"), once every part has
        # its bank
        for pk in t.get('rompatch') or []:
            kin, a, kto = pk
            if (i, kin) not in rom8k_bank or (i, kto) not in rom8k_bank or not 0x8000 <= a < 0xA000:
                raise BuildError('%s: bad rompatch %r' % (t['label'], pk))
            banks[rom8k_bank[(i, kin)]][a - 0x8000] = 0x60 | rom8k_bank[(i, kto)]

    # 2. jobs
    jobs = []
    for i, t in enumerate(tools):
        if 'prg' in t:
            path = rel(t['prg'])
            if not os.path.exists(path):
                raise BuildError('%s: file not found: %s' % (t['label'], path))
            load, body = read_prg(path)
            if t.get('bankpatch'):
                body = bytearray(body)
                for a, k in t['bankpatch']:
                    if (i, k) not in rom8k_bank or not load <= a < load + len(body):
                        raise BuildError('%s: bad bankpatch [%s, %s]' % (t['label'], a, k))
                    body[a - load] = 0x60 | rom8k_bank[(i, k)]
                body = bytes(body)
            t = dict(t, _main=(load, load + len(body)))
            extras = []
            for ex in t.get('extra_prgs') or []:
                xp = rel(ex)
                if not os.path.exists(xp):
                    raise BuildError('%s: extra file not found: %s' % (t['label'], xp))
                extras.append((xp,) + read_prg(xp))
            if extras:
                load, body = merge_prgs(t['label'], (load, body), extras)
            # multi-byte POKEs [addr, v1, v2, ...] inside the program are written into its ROM copy (no start-up code)
            run_pokes = []
            for pk in t.get('pokes', []):
                if len(pk) < 2 or not all(0 <= int(v) <= 255 for v in pk[1:]):
                    raise BuildError('%s: bad POKE %r' % (t['label'], pk))
                a = int(pk[0]) & 0xFFFF
                if len(pk) > 2 and load <= a and a + len(pk) - 1 <= load + len(body):
                    body = body[:a - load] + bytes(int(v) for v in pk[1:]) + body[a - load + len(pk) - 1:]
                else:
                    run_pokes.append([a] + [int(v) for v in pk[1:]])
            for pk in t.get('ram_pokes', []):          # always written by the start-up code (the ROM copy stays
                if len(pk) < 2 or not all(0 <= int(v) <= 255 for v in pk[1:]):   # as it is, e.g. for JiffyDOS)
                    raise BuildError('%s: bad RAM POKE %r' % (t['label'], pk))
                run_pokes.append([int(pk[0]) & 0xFFFF] + [int(v) for v in pk[1:]])
            t['_run_pokes'] = run_pokes
            jobs.append([i, t['label'], 'pack' if t.get('pack') else 'plain', load, body, t])
    if proj.get('jiffydos'):
        path = rel(proj['jiffydos'])
        if not os.path.exists(path):
            raise BuildError('JiffyDOS KERNAL not found: %s' % path)
        jobs.append([None, 'JIFFYDOS', 'jiffy', 0xE000, jiffy_kernal(path, bool(proj.get('jiffydos_smon_key'))), {}])
    jobs.sort(key=lambda j: -len(j[4]))

    cursor, tails = 0, []
    entries, report_tools = {}, {}
    jiffy_entry = None
    overflow = []
    pending_jiffy = None

    def place_stub(label, info, dsegs, done):
        """assemble the boot stub (copier + segment table) and put it in a page tail or a new page"""
        nonlocal cursor
        table = b''.join(bytes([0x40 | b, pg, n_, dp]) for b, pg, n_, dp in dsegs) + b'\x00'
        cop = COPY_LOOP.replace('{DONE}', done).replace('{TABLE}', bytes_directive(table))
        blob = assemble(cop)[0][0][1]
        if len(blob) > 0x400 - COPIER_AT:
            raise BuildError('%s: start-up code too big (too many POKEs or segments)' % label)

        def stub_at(entry):
            return assemble(STUB.replace('{ENTRY}', '$%04X' % entry).replace('{BLOBLEN}', '$%02X' % len(blob))
                                .replace('{BLOB}', bytes_directive(blob)))[0][0][1]
        slen = len(stub_at(0x8000))
        fit = sorted([tl for tl in tails if tl[2] >= slen], key=lambda tl: tl[2])
        if fit:
            tl = fit[0]
            sb, entry = tl[0], tl[1]
            tl[1] += slen
            tl[2] -= slen
            where = 'tail'
        else:
            if cursor >= len(free):
                overflow.append((label + ' (start-up code)', 1))
                cursor += 1
                return None
            sb, spg = free[cursor]
            cursor += 1
            entry = spg << 8
            tails.append([sb, entry + slen, 256 - slen])
            where = 'page'
            info['pages'] += 1
        stub = stub_at(entry)
        banks[sb][entry - 0x8000:entry - 0x8000 + len(stub)] = stub
        info.update({'stub': (sb, entry, where), 'segments': [d[:3] for d in dsegs]})
        return (0x40 | sb, entry)

    for idx, label, kind, load, body, t in jobs:
        endp = load + len(body)
        if kind != 'jiffy' and endp > 0xD000:
            raise BuildError('%s ends at $%04X (programs must end below $D000)' % (label, endp - 1))
        if load < 0x0800 and kind != 'jiffy':
            raise BuildError('%s loads at $%04X (below $0800 is not supported)' % (label, load))
        if kind == 'pack':
            stream = packed(body, packer)
            dep_src = PACKERS[packer].DEPACKER
            dep_len = len(assemble(dep_src)[0][0][1])
            total = dep_len + len(stream)
            if 0x0800 + total <= load:
                buf = 0x0800
            else:
                buf = (0xD000 - total) & 0xFF00
                if buf < endp:
                    raise BuildError('%s: no free RAM for its unpack buffer (switch packing off)' % label)
            dep = assemble(dep_src.replace('* = $0200', '* = $%04X' % buf))[0][0][1]
            data = dep + stream
            dst_page = buf >> 8
        else:
            data = bytes(load & 0xFF) + body
            dst_page = load >> 8
        npages = (len(data) + 255) >> 8
        info = {'label': label, 'kind': kind, 'load': load, 'end': endp - 1, 'size': len(body),
                'stored': len(data), 'pages': npages}
        if t.get('extra_prgs'):
            info['extras'] = [os.path.basename(x) for x in t['extra_prgs']]
        if idx is None:
            report_tools['jiffy'] = info
        else:
            report_tools[idx] = info
        if cursor + npages > len(free):
            overflow.append((label, npages))
            cursor += npages
            continue
        pages = free[cursor:cursor + npages]
        cursor += npages
        segs = []
        for b, pg in pages:
            if segs and segs[-1][0] == b and segs[-1][1] + segs[-1][2] == pg:
                segs[-1][2] += 1
            else:
                segs.append([b, pg, 1])
        for k2, (b, pg) in enumerate(pages):
            chunk = data[k2 * 256:(k2 + 1) * 256]
            banks[b][(pg << 8) - 0x8000:(pg << 8) - 0x8000 + len(chunk)] = chunk
        last_len = len(data) - (npages - 1) * 256
        if last_len < 256:
            b, pg = pages[-1]
            tails.append([b, (pg << 8) + last_len, 256 - last_len])

        dsegs, dp = [], dst_page
        for b, pg, n_ in segs:
            dsegs.append((b, pg, n_, dp))
            dp += n_
        info['dest_segments'] = dsegs
        if kind == 'jiffy':
            pending_jiffy = (label, info, dsegs)     # assembled last: may also copy other programs (jiffydos_extras)
            continue
        elif menu_of(t) == 'none':                    # only its ROM copy (for JiffyDOS): no start-up stub
            continue
        else:
            mload, mend = t['_main']                  # the main program (extra files only ride along)
            start = t.get('start', 'run' if mload == 0x0801 else 'jmp')
            if start == 'run' and mload != 0x0801:
                raise BuildError('%s: RUN start needs a $0801 program (use jmp or an address)' % label)
            try:
                jmp_to = None if start == 'run' else (mload if start == 'jmp' else int(start.lstrip('$'), 16))
            except ValueError:
                raise BuildError('%s: start must be run, jmp or a hex address like $C000' % label)
            prestart = ''
            if jmp_to is not None and mload != 0x0801:
                prestart += '  lda #$00\n  sta $0800\n  sta $0801\n  sta $0802\n'
                endp_basic = 0x0803
            else:
                endp_basic = mend
            for k_, pk in enumerate(t['_run_pokes']):
                addr, vals = pk[0], pk[1:]
                if len(vals) == 1:
                    prestart += '  lda #$%02X\n  sta $%04X\n' % (vals[0], addr)
                else:                                  # several bytes outside the program: a small copy loop
                    prestart += ('  ldx #$%02X\npk%d:\n  lda pkd%d,x\n  sta $%04X,x\n  dex\n  bpl pk%d\n  bmi pke%d\n'
                                 'pkd%d:\n%s\npke%d:\n' % (len(vals) - 1, k_, k_, addr, k_, k_, k_,
                                                           bytes_directive(bytes(vals)), k_))
            done = (ENV_MARK.replace('{K:02X}', '%02X' % xlist.index(idx))
                    if buttons and menu_of(t) == 'system' and t.get('env', True) else '')
            if kind == 'pack':
                done += DONE_UNPACK.replace('{STREAM}', '$%04X' % (buf + dep_len)).replace('{LOAD}', '$%04X' % load) \
                                   .replace('{BUF}', '$%04X' % buf)
            done += DONE_START.replace('{ENDP}', '$%04X' % endp_basic).replace('{PRESTART}', prestart) \
                              .replace('{START}', START_RUN if jmp_to is None else '  jmp $%04X\n' % jmp_to)
        placed = place_stub(label, info, dsegs, done)
        if placed:
            entries[idx] = placed
    if pending_jiffy:
        label, info, dsegs = pending_jiffy
        extra = list(dsegs)
        for name in proj.get('jiffydos_extras') or []:
            k = next((i for i, t in enumerate(tools) if t['label'] == name), None)
            r = report_tools.get(k) if k is not None else None
            if r is None:
                raise BuildError('jiffydos_extras: no program labelled %r' % name)
            if r['kind'] != 'plain' or not (0xC000 <= r['load'] and r['end'] < 0xD000):
                raise BuildError('jiffydos_extras: %s must be an unpacked program inside $C000-$CFFF '
                                 '(the RAM JiffyDOS leaves free)' % name)
            if 'dest_segments' not in r:
                continue                                       # did not fit; reported as overflow
            extra += r['dest_segments']
        jdone = ENV_MARK.replace('{K:02X}', '%02X' % len(xlist)) if buttons else ''
        for pk in proj.get('jiffydos_pokes') or []:          # e.g. SMON's $01 writes -> $35 (RAM KERNAL stays)
            jdone += '  lda #$%02X\n  sta $%04X\n' % (int(pk[1]), int(pk[0]))
        placed = place_stub(label, info, extra, jdone + DONE_JIFFY)
        if placed:
            jiffy_entry = placed
    for i in win_entries:
        entries[i] = win_entries[i]
        report_tools[i] = win_report[i]
    for i, t in enumerate(tools):
        if 'keep' in t:
            entries[i] = STOCK_JUMP[t['keep']]
            b, a, e = STOCK[t['keep']]
            if buttons_at:                     # its stub's "cartridge off" too: $70 keeps the NMI line released
                k_ = bytes(banks[b][a - 0x8000:a - 0x8000 + 0x100]).find(bytes.fromhex('A9308DFFDF'))
                if k_ >= 0:
                    banks[b][a - 0x8000 + k_ + 1] = 0x70
            report_tools[i] = {'label': t['label'], 'kind': 'stock', 'bank': b, 'addr': a,
                               'pages': ((e + 255) >> 8) - (a >> 8), 'size': e - a}
    report = {'rom8k': [(tools[i]['label'], [rom8k_bank[(i, k)] for k in range(len(tools[i]['rom8k']))])
                        for i in range(len(tools)) if tools[i].get('rom8k')],
              'free_pages': free_total, 'used_pages': cursor + win_pages, 'total_pages': TOTAL_TOOL_PAGES, 'packer': packer,
              'stock_pages': sum(r['pages'] for r in report_tools.values() if r.get('kind') == 'stock'),
              'tools': [report_tools[i] for i in range(len(tools))], 'jiffy': report_tools.get('jiffy'),
              'overflow': overflow}
    if overflow:
        report['ok'] = False
        report['error'] = 'does not fit: %d pages (%.1f KB) too many' % (cursor - len(free), (cursor - len(free)) / 4)
        return None, report

    # 3. menus: labels (bank 1), item records (bank 0), Tools jump table (bank 2), SYSTEM / CLOCK items + launcher
    b0, b1, b2 = banks[0], banks[1], banks[2]
    tool_idx = [i for i, t in enumerate(tools) if menu_of(t) == 'tools']
    extra_idx = [i for i, t in enumerate(tools) if menu_of(t) not in ('tools', 'none')]
    lab, ptr = bytearray(), {}
    for i in tool_idx + extra_idx:
        ptr[i] = LABEL_LO + len(lab)
        lab += petscii(tools[i]['label']) + b'\x00'
    if jiffy_entry:
        ptr['JIFFYDOS'] = LABEL_LO + len(lab)
        lab += petscii('JIFFYDOS') + b'\x00'
    merge_labels = None
    if 'merge' in proj.get('patches', []):              # patch merge: the renamed PROJECT items
        dl = petscii('NOTE DLINK') + b'\x00'
        merge_labels = (LABEL_LO + len(lab), LABEL_LO + len(lab) + len(dl))
        lab += dl + petscii('NOTE TLINK') + b'\x00'
    if LABEL_LO + len(lab) > 0xA960:
        raise BuildError('menu labels need %d bytes, room is %d (shorten some labels)' % (len(lab), 0xA960 - LABEL_LO))
    b1[LABEL_LO - 0x8000:0xA960 - 0x8000] = lab + b'\xFF' * (0xA960 - LABEL_LO - len(lab))
    n = len(tool_idx)
    for k in range(MAXTOOLS + 1):
        o = ROWS - 0x8000 + 8 * k
        if k < n:
            nxt = ROWS_RAM + 8 * (k + 1) if k < n - 1 else 0
            p_ = ptr[tool_idx[k]]
            b0[o:o + 8] = bytes([nxt & 0xFF, nxt >> 8, p_ & 0xFF, p_ >> 8, 0x78, 0x9D, 0x01, 0x00])
        else:
            b0[o:o + 8] = bytes(8)
    b0[TOOLS_BAR_HEIGHT - 0x8000] = 8 * n + 1
    for k in range(MAXTOOLS):
        o = JUMPS - 0x8000 + 4 * k
        if k < n:
            v, a = entries[tool_idx[k]]
            b2[o:o + 4] = bytes([v, a & 0xFF, a >> 8, 0xFF])
        else:
            b2[o:o + 4] = bytes(4)

    def patch(bk, a, old, new):
        o = a - 0x8000
        if bytes(bk[o:o + len(old)]) != old:
            raise BuildError('menu patch: $%04X holds %s, expected %s' % (a, bytes(bk[o:o + len(old)]).hex(), old.hex()))
        bk[o:o + len(new)] = new

    # extra items: one launcher handler each; records in the top Tools record slots (JIFFYDOS over the marker)
    launch = [i for i in extra_idx] + (['JIFFYDOS'] if jiffy_entry else [])
    launch_addr = None
    menu_items = {}
    if launch:
        table = b''
        for key in launch:
            v, a = jiffy_entry if key == 'JIFFYDOS' else entries[key]
            table += bytes([v, a & 0xFF, a >> 8])
        # ROM 7-14 form: "LDX #n / JMP launch" (5 bytes each) after the launcher. When that doesn't fit, the compact
        # form: "LDX #n / .byte $2C" in front of it (BIT abs skips the next LDX; the last one falls into launch).
        handlers = ''.join('h%d:\n  ldx #$%02X\n  jmp launch\n' % (k, 3 * k) for k in range(len(launch)))
        code, sym = assemble(LAUNCHER.replace('{HANDLERS_FIRST}', '').replace('{HANDLERS}', handlers)
                             .replace('{TABLE}', bytes_directive(table)))
        a0, c = code[0]
        if a0 + len(c) > LAUNCH_END:
            first = ''.join('h%d:\n  ldx #$%02X\n%s' % (k, 3 * k, '  .byte $2C\n' if k < len(launch) - 1 else '')
                            for k in range(len(launch)))
            code, sym = assemble(LAUNCHER.replace('{HANDLERS_FIRST}', first).replace('{HANDLERS}', '')
                                 .replace('{TABLE}', bytes_directive(table)))
            a0, c = code[0]
        if a0 + len(c) > LAUNCH_END and re.fullmatch(rb'\xA9.\x8D\xFF\xDF\x4C..', bytes(b2[0x9D8D - 0x8000:0x9D95 - 0x8000]), re.S):
            # still too long: copy the trampoline's shape from FC3's own "LDA #$42 / STA $DFFF / JMP $9F50" at
            # bank 2 $9D8D (bytes 1, 6 and 7 are overwritten anyway) instead of keeping 8 bytes of our own
            code, sym = assemble(LAUNCHER.replace('{HANDLERS_FIRST}', first).replace('{HANDLERS}', '')
                                 .replace('{TABLE}', bytes_directive(table))
                                 .replace('ltramp:                 ; LDA #bank / STA $DFFF / JMP entry\n'
                                          '  .byte $A9, $00, $8D, $FF, $DF, $4C, $00, $00\n', 'ltramp = $9D8D\n'))
            a0, c = code[0]
        if a0 + len(c) > LAUNCH_END:
            raise BuildError('too many SYSTEM/CLOCK items for the launcher space')
        patch(b2, a0, bytes(len(c)), c)
        launch_addr = sym['launch']
        slot = MAXTOOLS - 1
        spare = [PROJECT_BAR] if n_tools + n_extra > MAXTOOLS else []      # only with merge (checked above)
        for k, key in enumerate(launch):
            if key == 'JIFFYDOS':
                rom = JIFFY_SLOT
                patch(b0, rom, b'*TOOLSPT', bytes(8))
            elif spare:
                rom = spare.pop()
                patch(b0, rom, bytes.fromhex('7EC0C2C0C4A73019'), bytes(8))
            else:
                rom = ROWS + 8 * slot
                slot -= 1
            menu_items[key] = {'rom': rom, 'ram': rom + RAM_DELTA, 'label': ptr[key], 'handler': sym['h%d' % k]}

    if buttons_at:
        wb, wp = buttons_at
        white = assemble(WHITE.replace('{ORG}', '$%04X' % (wp << 8)).replace('{NLAUNCH}', '$%02X' % len(launch))
                         .replace('{LAUNCH}', '$%04X' % (launch_addr or 0x8000)))[0][0][1]
        banks[wb][(wp << 8) - 0x8000:(wp << 8) - 0x8000 + len(white)] = white
        for bk, org, at in ((0, 0xFF68, 0xBF68), (3, 0x9D90, 0x9D90)):
            hook = assemble(NMI_HOOK.replace('{ORG}', '$%04X' % org).replace('{RB}', '$%02X' % (0x40 | wb))
                            .replace('{RT}', '$%04X' % (wp << 8)))[0][0][1]
            patch(banks[bk], at, b'\xff' * len(hook), hook)
            patch(banks[bk], 0xBFA0, bytes.fromhex('7848A500'), bytes([0x4C, org & 0xFF, org >> 8, 0xEA]))
        patch(b0, 0x80AA, bytes.fromhex('6C00A0'), bytes.fromhex('4CB180'))          # any reset -> Desktop
        patch(b0, 0x80B1, bytes.fromhex('A9808DA802'), bytes.fromhex('20F49DEAEA'))  # ... forgetting the environment
        patch(b0, 0x9DF4, b'\xff' * 11, assemble(CLR_HOOK)[0][0][1])
        for bk, at, org in ((b2, 0x9DA5, 0x80D0), (b1, 0xABF6, 0xABE0)):              # FREEZER asks for the freezer
            f = assemble(FSET.replace('{ORG}', '$%04X' % org))[0][0][1]
            patch(bk, org, bytes(len(f)), f)
            patch(bk, at, bytes.fromhex('A9008D15D0'), bytes([0x20, org & 0xFF, org >> 8, 0xEA, 0xEA]))
        report['buttons'] = (wb, wp << 8)
    if fastload_bank is not None and 'fc3basic' in proj.get('patches', []):
        tb = fastload_bank
        for a_, code_ in assemble(FC3BASIC_T)[0]:
            patch(banks[tb], a_, bytes([0xFF]) * len(code_), code_)
        patch(b0, 0x9FB9, bytes([0xEA]) * 6, bytes([0x78, 0xA9, 0x40 | tb, 0x8D, 0xFF, 0xDF]))
        patch(b0, 0x801C, bytes.fromhex('CE80'), bytes.fromhex('B99F'))
        patch(b0, 0x80C4, bytes.fromhex('A24DEC'), bytes.fromhex('4CB99F'))
        report['fc3basic'] = tb
    if fastload_bank is not None and 'fastload' in proj.get('patches', []):
        tb = fastload_bank
        for a_, code_ in assemble(FASTLOAD_T)[0]:
            patch(banks[tb], a_, bytes([0xFF]) * len(code_), code_)
        patch(b0, 0x9901, bytes.fromhex('E399'), bytes.fromhex('97BD'))
        patch(b0, 0xBD97, bytes([0xFF]) * 6, bytes([0x78, 0xA9, 0x40 | tb, 0x8D, 0xFF, 0xDF]))
        patch(b0, 0x9FDB, bytes([0xFF]) * 13, bytes([0x4C, 0xE3, 0x99, 0x78, 0xA9, 0x40 | tb, 0x8D, 0xFF, 0xDF,
                                                      0x58, 0x4C, 0xA9, 0xF5]))
        patch(b0, 0x9B7F, bytes.fromhex('4CA9F5'), bytes.fromhex('4CDE9F'))
        report['fastload'] = tb

    def write_record(key, nxt):
        it = menu_items[key]
        o = it['rom'] - 0x8000
        b0[o:o + 8] = bytes([nxt & 0xFF, nxt >> 8, it['label'] & 0xFF, it['label'] >> 8,
                             it['handler'] & 0xFF, it['handler'] >> 8, 0x01, 0x00])

    def width_for(names, current):
        longest = max(len(x) for x in names)
        return max(current, min(96, ((longest * 6 + 6) + 7) // 8 * 8))

    # SYSTEM menu order
    sys_tools = [tools[i]['label'] for i in extra_idx if menu_of(tools[i]) == 'system']
    order = list(proj.get('system_order') or [])
    if not order:
        order = sys_tools + SYSTEM_DEFAULT
    order = [x for x in order if x != 'JIFFYDOS' or jiffy_entry]
    if jiffy_entry and 'JIFFYDOS' not in order:
        order.insert(order.index('BASIC') + 1 if 'BASIC' in order else 0, 'JIFFYDOS')
    for x in sys_tools:
        if x not in order:
            order.insert(0, x)
    known = set(SYSTEM_BUILTIN) | {'JIFFYDOS'} | set(sys_tools)
    bad = [x for x in order if x not in known]
    if bad:
        raise BuildError('SYSTEM menu order: unknown item(s) %s' % ', '.join(bad))
    if sorted(x for x in order if x in SYSTEM_BUILTIN) != sorted(SYSTEM_BUILTIN) or len(order) != len(set(order)):
        raise BuildError('SYSTEM menu order must list BASIC, FINAL KILL, FREEZER and REDRAW once each')
    key_of = {tools[i]['label']: i for i in extra_idx}
    ram_of = lambda x: SYSTEM_BUILTIN[x][0] if x in SYSTEM_BUILTIN else menu_items[x if x == 'JIFFYDOS' else key_of[x]]['ram']
    for pos, x in enumerate(order):
        nxt = ram_of(order[pos + 1]) if pos + 1 < len(order) else 0
        if x in SYSTEM_BUILTIN:
            rec_rom = SYSTEM_BUILTIN[x][0] - RAM_DELTA
            b0[rec_rom - 0x8000:rec_rom - 0x8000 + 2] = bytes([nxt & 0xFF, nxt >> 8])
            inst = SYSTEM_BUILTIN[x][1]
            b2[inst - 0x8000] = pos + 1               # handler install call: item position
        else:
            write_record(x if x == 'JIFFYDOS' else key_of[x], nxt)
    first = ram_of(order[0])
    patch(b0, SYSTEM_BAR + 2, bytes([0xA2, 0xC0]), bytes([first & 0xFF, first >> 8]))
    b0[SYSTEM_BAR + 7 - 0x8000] = 8 * len(order) + 1
    b0[SYSTEM_BAR + 8 - 0x8000] = width_for(order + ['FINAL KILL'], b0[SYSTEM_BAR + 8 - 0x8000])

    # CLOCK menu: extra items after SETTINGS
    clk = [i for i in extra_idx if menu_of(tools[i]) == 'clock']
    if clk:
        patch(b0, CLOCK_SETTINGS_NEXT, b'\x00\x00', bytes([menu_items[clk[0]]['ram'] & 0xFF, menu_items[clk[0]]['ram'] >> 8]))
        for k, i in enumerate(clk):
            write_record(i, menu_items[clk[k + 1]]['ram'] if k + 1 < len(clk) else 0)
        b0[CLOCK_BAR + 7 - 0x8000] = 8 * (CLOCK_BUILTIN_ITEMS + len(clk)) + 1
        b0[CLOCK_BAR + 8 - 0x8000] = width_for([tools[i]['label'] for i in clk] + ['SETTINGS'], b0[CLOCK_BAR + 8 - 0x8000])
    # INFO menu: extra items after VERSION
    inf = [i for i in extra_idx if menu_of(tools[i]) == 'info']
    if inf:
        patch(b0, INFO_VERSION_NEXT, b'\x00\x00', bytes([menu_items[inf[0]]['ram'] & 0xFF, menu_items[inf[0]]['ram'] >> 8]))
        for k, i in enumerate(inf):
            write_record(i, menu_items[inf[k + 1]]['ram'] if k + 1 < len(inf) else 0)
        b0[INFO_BAR + 7 - 0x8000] = 8 * (INFO_BUILTIN_ITEMS + len(inf)) + 1
        b0[INFO_BAR + 8 - 0x8000] = width_for([tools[i]['label'] for i in inf] + ['VERSION'], b0[INFO_BAR + 8 - 0x8000])
    report['system_menu'] = order
    report['clock_menu'] = ['TIME', 'ALARM', 'SETTINGS'] + [tools[i]['label'] for i in clk]
    report['info_menu'] = ['DESKTOP', 'VERSION'] + [tools[i]['label'] for i in inf]
    for i, t in enumerate(tools):
        report['tools'][i]['menu'] = menu_of(t)

    # 5. CRT image, then the ROM patches
    out = bytearray(base[:64])
    for i in range(16):
        out += base[64 + i * CHIP:64 + i * CHIP + 16] + banks[i]
    names = [p for p in fc3patches.PATCH_ORDER if p in proj.get('patches', [])]
    try:
        fc3patches.apply(out, names, proj.get('version'), log, date_at=date_at, merge_labels=merge_labels)
    except fc3patches.PatchError as e:
        report['ok'] = False                     # keep the space report, so the app can still show sizes
        report['error'] = str(e)
        return None, report
    report['ok'] = True
    if date_at:
        report['date_code'] = date_at
    report['sha1'] = hashlib.sha1(out).hexdigest()
    return bytes(out), report


def crt_to_bin(crt):
    return b''.join(crt[64 + i * CHIP + 16:64 + i * CHIP + 16 + BANK] for i in range(16))


def build(proj, base_dir, out_path=None, write_bin=None, log=None):
    """build and write; returns (report, list of written paths)"""
    crt, report = build_image(proj, base_dir, log)
    if crt is None:
        raise BuildError(report['error'])
    out_path = out_path or proj.get('output') or 'build/fc3plus.crt'
    if not os.path.isabs(out_path):
        out_path = os.path.normpath(os.path.join(base_dir, out_path))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    open(out_path, 'wb').write(crt)
    written = [out_path]
    if write_bin if write_bin is not None else proj.get('write_bin'):
        bp = os.path.splitext(out_path)[0] + '.bin'
        open(bp, 'wb').write(crt_to_bin(crt))
        written.append(bp)
    if proj.get('write_rom'):
        # Turbo Chameleon 64 ROM file (what its file browser's ROM saver writes, checked against ROM 18 saved with
        # F4): the 16 banks in order, then the rest of its 1 MB cartridge memory. Copy it to the SD card as
        # CHAM64\SLOT3.ROM (or SLOT4.ROM) to have it loaded at every boot ("boot from SD card" on).
        rp = os.path.splitext(out_path)[0] + '.rom'
        open(rp, 'wb').write(crt_to_bin(crt) + b'\xff' * (0x100000 - 16 * BANK))
        written.append(rp)
    return report, written


def format_report(report):
    lines = []
    for i, r in enumerate(report['tools'], 1):
        menu = r.get('menu', 'tools')
        tag = '' if menu == 'tools' else '  [JiffyDOS only]' if menu == 'none' else '  [%s menu]' % menu.upper()
        if r['kind'] == 'stock':
            lines.append('%2d %-16s stock tool (bank %d)%s' % (i, r['label'], r['bank'], tag))
        elif r['kind'] == 'window':
            lines.append('%2d %-16s window (%s), bank %d $%04X %6d B %4d pages%s' % (
                i, r['label'], r['what'], r['bank'], r['addr'], r['size'], r['pages'], tag))
        else:
            lines.append('%2d %-16s %-5s $%04X-$%04X %6d B -> %6d B %4d pages%s%s' % (
                i, r['label'], r['kind'], r['load'], r['end'], r['size'], r['stored'], r['pages'], tag,
                ('  + ' + ', '.join(r['extras'])) if r.get('extras') else ''))
    if report.get('system_menu'):
        lines.append('SYSTEM menu: ' + ', '.join(report['system_menu']))
        lines.append('CLOCK menu:  ' + ', '.join(report['clock_menu']))
        if report.get('info_menu'):
            lines.append('INFO menu:   ' + ', '.join(report['info_menu']))
    if report.get('jiffy'):
        r = report['jiffy']
        lines.append('   %-16s jiffy %6d B %4d pages (SYSTEM menu)' % ('JIFFYDOS', r['size'], r['pages']))
    if report.get('packer'):
        lines.append('Packer: ' + report['packer'])
    if report.get('date_code'):
        lines.append('Date code: bank %d $%04X' % tuple(report['date_code']))
    for label, parts in report.get('rom8k', []):
        lines.append('ROM parts of %s: %s (8 KB each at $8000, 32 pages each)' % (
            label, ', '.join('bank %d' % b for b in parts)))
    lines.append('ROM: %d of %d free pages used (%.1f KB left)' % (
        report['used_pages'], report['free_pages'], max(0, report['free_pages'] - report['used_pages']) / 4))
    if not report['ok']:
        lines.append('ERROR: ' + report['error'])
    return '\n'.join(lines)
