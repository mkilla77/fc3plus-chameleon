"""FC3+ 4.1 ROM patches for the Desktop clock. The source CRT is only read; a new CRT is written.

usage: python -I fc3_patches.py <src.crt> <out.crt> <patch> [<patch> ...]
patches:
  clock   Desktop clock shown from power-on ($BE bit 7)
  24h     24-hour display by default ($C200 bit 0 template, bank 2 $87B6)
  rtc     at every Desktop start, read the time from the Chameleon RTC (PCF2123 over MMC64 SPI) or, if there is no
          Chameleon, from an SD2IEC on drives 8-11 ("T-RB"), and set the CIA1 time-of-day clock. Needs 'clock'.
  test_sd=HH,MM,SS,PM      (test only) canned SD2IEC T-RB reply instead of the bus
  test_cham=HH,MM,SS       (test only) canned 24-hour Chameleon reading instead of the RTC
  debug / test_gate        (test only) keep probe/T-RB results at $02A7-$02B6 / skip the bus unless $C7F0 = $5A

Where the new code lives (all padding that nothing references):
  bank 1  $80C0-$80FF, $9A2C-$9A7F (tests only), $9E88-$9EDF (ROML); $A960-$A97F (label block tail), $B471-$B4B8,
          $B6DA-$B6FF (ROMH). MMC64 emulation is switched on from RAM (mmcon, $80E0: a 7-byte stub at $0152),
          because with the MMC64 on its BIOS ROM has priority over the FC3 ROM until $DF11 bit 0 is set.
  bank 14 $BE00-$BF7F  the SD2IEC part. Bank 1 copies a 14-byte stub to $0160 that switches to bank 14 ($4E), calls
          it and switches back to bank 1 ($41). Page 1 $0100-$0151 holds FC3's own bank-switch code; $0152-$01E9 is
          unused while the Desktop starts. The Tools builder must keep this bank 14 block free.
Bus safety: interrupts (VIC raster + CIA1 timer A) are off while the bus is used, because the Desktop's raster IRQ
rewrites $DD00. Before any KERNAL bus call, a timed ATN probe checks that the drives answer: a drive that is still
starting after a reset misses the ATN edge and would make the KERNAL wait for ever. A drive that is present but not
ready gets up to 5 more tries ~0.45 s apart (only then, and only without a Chameleon, does the Desktop start later).
"""
import os, sys
try:
    from .asm6502 import assemble
except ImportError:                      # run as a script
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from asm6502 import assemble


class PatchError(Exception):
    pass


# what each patch does (shown in the app)
PATCH_INFO = {
    'fc3basic': 'Every way into FC3 BASIC (Desktop item, white button, RUN/STOP + reset): stack reset, IOINIT and CINT, Desktop clock flag off, blue / white colours (classic colours = plain BASIC)',
    'winnav':  'INFO windows: close box (X) and < / > page buttons instead of CONTINUE (needs dateset: its hooks live in the Date panel\'s RAM part)',
    'fastload': 'FC3 fast loader at 1 MHz: turbo, button mode and $D030 mirror ($D0F3 bits 7-5) off while FC3 loads, back afterwards (its transfer loop is timed; with turbo, loads come back damaged)',
    'frzturbo': 'Freezer menu at 1 MHz: its display interrupt switches the Chameleon turbo off (turbo, button mode and $D030 mirror, $D0F3 bits 7-5; the select box and screen split are timed with delay loops)',
    'buttons': 'Turbo Chameleon buttons: red (reset) always starts the Desktop; white (freeze) restarts the running SYSTEM program or JiffyDOS, else FC3 BASIC. The freezer stays in SYSTEM > FREEZER',
    'clock':   'Desktop clock shown from power-on',
    '24h':     '24-hour clock by default',
    'rtc':     'Read the time from the Chameleon RTC / SD2IEC at Desktop start (needs clock)',
    'date':    'Date in the menu bar: "dd.mm.yyyy hh:mm" (24-hour), from the Chameleon RTC or an SD2IEC (needs clock)',
    'dateset': 'Date panel in CLOCK > SETTINGS (USE also sets the Chameleon RTC; needs date)',
    'merge':   'PROJECT items at the end of UTILITIES (DLINK -> NOTE DLINK, TLINK -> NOTE TLINK); no PROJECT menu',
    'sticky':  'Click-to-open menus (stay open until you click elsewhere)',
    'version': 'Version texts (menu bar and INFO > VERSION window)',
}
PATCH_ORDER = ['clock', '24h', 'rtc', 'date', 'dateset', 'merge', 'sticky', 'version', 'buttons', 'frzturbo', 'fastload', 'fc3basic', 'winnav']
DEFAULT_VERSION = {'bar': '2.10', 'title': 'FC III+ CHAMELEON V2.10', 'line': 'Developed 1987-2026'}
VERSION_LIMITS = {'bar': 4, 'title': 24, 'line': 22, 'desktop': 4, 'clock': 3, 'date': 8}

EQU = r"""
LISTEN = $FFB1          ; KERNAL jump table, direct (not vectored) serial bus routines
SECOND = $FF93
CIOUT  = $FFA8
UNLSN  = $FFAE
TALK   = $FFB4
TKSA   = $FF96
ACPTR  = $FFA5
UNTLK  = $FFAB
STATUS = $90
FC3ALARM = $8DFE        ; original routine: 50/60 Hz bit + CIA alarm = 12:00 AM
STUB   = $0160          ; 14-byte bank-switch stub; page 1 $0100-$0151 holds FC3's own bank-switch code,
DEVN   = $016E          ; $0152-$01E9 is unused while the Desktop starts (stack grows down from ~$01EB)
HTMP   = $016F
BUF    = $0170          ; 9 bytes: T-RB reply
TRIES  = $0179
PMARK  = $017A          ; probe result: 1 = no device, 2 = device not ready
SDBANK = $4E            ; bank 14, 16 KB mode, NMI line high
DESKBANK = $41          ; bank 1, as FC3's own glue code writes it
SDCODE = $BE00
"""

COMMON = r"""
* = $9EC0
beinit:                 ; called from $8CE5 instead of "STX $C023 / STX $BE"
  stx $C023
  lda #$80              ; $BE bit 7 = clock shown
  sta $BE
  rts
"""

RTC = r"""
* = $9E88
rtcboot:                ; called from $9E73 (= $DE73) instead of JSR $8DFE, at every Desktop start
  jsr FC3ALARM
  lda $D01A             ; interrupts off while we read: the Desktop's raster IRQ rewrites $DD00
  pha                   ; (VIC bank bits share the port with the serial ATN/CLK/DATA lines)
  lda $DC0E
  pha
  and #$FE              ; CIA1 timer A stopped
  sta $DC0E
  lda #$00              ; VIC interrupts off
  sta $D01A
  jsr chamrtc
  bcc settod
  jsr sdfar
  bcs rtcdone
settod:                 ; A = hour BCD 1-12 + bit 7 PM, X = minute, Y = second (BCD)
  cmp #$12              ; CIA quirk (as FC3 does at bank 2 $85B1): 12 AM is written as $92, 12 PM as $12
  bne st1
  lda #$92
  bne st2
st1:
  cmp #$92
  bne st2
  lda #$12
  bne st2

* = $9EC8
st2:
  sta $DC0B             ; hours first (stops the clock) ...
  stx $DC0A
  sty $DC09
  lda #$00
  sta $DC08             ; ... tenths last (starts it)
rtcdone:
  pla                   ; restore timer A and the VIC interrupt mask
  sta $DC0E
  pla
  sta $D01A
  rts

* = $A960
h24cia:                 ; A = BCD hour 0-23 -> A = BCD 1-12 + bit 7 PM
  cmp #$12
  bcc ham
  beq h12
  sed
  sec
  sbc #$12
  cld
  ora #$80
  rts
h12:
  lda #$92
  rts
ham:
  cmp #$00
  bne hr
  lda #$12
hr:
  rts

* = $80C0
sdfar:                  ; run the SD2IEC part in bank 14 through a stub in RAM; C/X/Y kept, A = hour
  ldx #$0D
sdf1:
  lda sdstub,x
  sta STUB,x
  dex
  bpl sdf1
  jsr STUB
  lda HTMP
  rts
sdstub:                 ; copied to STUB; position independent
  lda #SDBANK
  sta $DFFF
  jsr SDCODE
  lda #DESKBANK
  sta $DFFF
  rts
"""

CHAM = r"""
* = $80E0
mmcon:                  ; MMC64 emulation on (with the RTC select bits) and its BIOS off, switched from RAM ($0152):
  ldx #$06              ; with the MMC64 on, its BIOS ROM has priority over the FC3 ROM until $DF11 bit 0 is set,
mo1:                    ; so no instruction may come from the cartridge between the two writes. A, X changed
  lda mostub,x
  sta $0152,x
  dex
  bpl mo1
  lda #$03
  jmp $0152
mostub:
  sta $D0F1
  sta $DF11
  rts

* = $B471
chamrtc:                ; carry clear + A/X/Y = time when a Chameleon RTC answered
  lda #$2A              ; config mode on
  sta $D0FE
  lda $D0FE             ; $FF = no Chameleon (plain C64 / VICE: VIC mirror)
  cmp #$FF
  bne ch1
  sec
  rts
ch1:
  lda $D0F1
  pha
  jsr mmcon             ; MMC64 emulation with RTC / flash select bits, BIOS off, card not selected
  lda #$13              ; BIOS off, 250 kHz, RTC selected
  sta $DF11
  lda #$92              ; PCF2123: read, starting at register 2 (seconds)
  jsr spi
  jsr spi0
  and #$7F              ; seconds (bit 7 = oscillator-stop flag)
  pha
  jsr spi0
  and #$7F              ; minutes
  pha
  jsr spi0
  and #$3F              ; hours, 24-hour BCD
  jsr h24cia
  sta HTMP
  lda #$03              ; deselect the RTC
  sta $DF11
  pla
  tax
  pla
  tay
  pla
  jmp chend

* = $B6DA
chend:
  sta $D0F1             ; restore the MMC64 / clock-port setting
  lda #$FF              ; config mode off
  sta $D0FE
  lda HTMP
  cpx #$60
  bcs chbad
  cpy #$60
  bcs chbad
  clc
  rts
chbad:
  sec
  rts
spi0:
  lda #$00
spi:
  sta $DF10
spw:
  lda $DF12             ; bit 0 = SPI busy
  lsr
  bcs spw
  lda $DF10
  rts
"""

# ---- bank 14: the SD2IEC part (runs with bank 14 mapped; self-contained; KERNAL direct bus routines only:
#      the vectored CLRCHN/CHKOUT/CHROUT/CLALL point into FC3 code at $DFxx that is only valid in another bank)
SD14_REAL_HEAD = r"""
* = SDCODE
sdrtc:                  ; C clear + HTMP/X/Y = time when an SD2IEC on 8-11 answered; C set otherwise
{GATE}  lda #$05              ; a drive that is present but still starting gets up to 5 more tries (~2 s)
  sta TRIES
prl:
  jsr probe
  bcc prgo
  lda PMARK             ; 1 = no device on the bus: give up at once
  cmp #$02
  bne sdnone
  ldx #$00              ; ~0.33 s pause, then a fresh ATN edge
  ldy #$00
prw2:
  dex
  bne prw2
  dey
  bne prw2
  dec TRIES
  bpl prl
  bmi sdnone
prgo:
  lda #$08
  sta DEVN
sdl:
  lda #$00
  sta STATUS
  sta BUF+8
  jsr sdtry
  bcc sdok
  inc DEVN
  lda DEVN
  cmp #$0C
  bcc sdl
sdnone:
{SDNONE}  sec
sdok:
{DEBUG}  rts
"""
# debug only: keep the probe/T-RB result for inspection ($02A7 = carry + 1, $02A8 = last device, $02A9.. = reply)
SD14_DEBUG = r"""  php
  lda #$00
  rol
  sta $02A7
  inc $02A6+1
  lda DEVN
  sta $02A8
  ldx #$08
dbg1:
  lda BUF,x
  sta $02A9,x
  dex
  bpl dbg1
  plp
"""
SD14_TEST_HEAD = r"""
* = SDCODE
sdrtc:                  ; TEST: canned T-RB reply
  ldy #$08
tsl:
  lda canned,y
  sta BUF,y
  dey
  bpl tsl
  jmp sdchk
canned:
  .byte $02, $26, $11, $24, {HH}, {MM}, {SS}, {PM}, $0D
"""
SD14_BODY = r"""
probe:                  ; timed ATN handshake on the whole bus, no byte sent; C clear = drives present and ready
  lda $DD00
  ora #$18              ; ATN and CLK pulled low
  and #$DF              ; DATA released
  sta $DD00
  ldx #$00              ; ~3 ms for a listener to pull DATA low
pr1:
  bit $DD00             ; bit 7 = DATA in (1 = released)
  bpl pr2
  dex
  bne pr1
  lda #$01              ; step 1 failed: nobody pulled DATA (no drive)
  bne prfail
pr2:
  lda $DD00             ; release CLK: "talker ready"
  and #$EF
  sta $DD00
  ldy #$28              ; ~110 ms for all listeners to release DATA (a drive still starting never does)
  ldx #$00
pr3:
  bit $DD00
  bmi prok
  dex
  bne pr3
  dey
  bne pr3
  lda #$02              ; step 2 failed: DATA held low (a drive still starting)
prfail:
  sta PMARK
{PDEBUG}  sec
  .byte $24             ; BIT zp: skips the CLC
prok:
  clc
  lda $DD00
  and #$E7              ; release ATN and CLK: the drives go back to idle
  sta $DD00
  ldx #$00              ; ~1.3 ms settle time before the real ATN
prw:
  dex
  bne prw
  rts

sdtry:                  ; DEVN = device; STATUS and BUF+8 cleared by the caller
  lda DEVN
  jsr LISTEN
  lda #$6F              ; secondary address 15 (command channel)
  jsr SECOND
  bit STATUS            ; bit 7 = device not present
  bmi sdnp
  ldy #$00
sdc:
  lda sdcmd,y
  jsr CIOUT
  iny
  cpy #$04
  bne sdc
  jsr UNLSN
  lda DEVN
  jsr TALK
  lda #$6F
  jsr TKSA
  bit STATUS
  bmi sdnt
  ldy #$00
sdr:
  jsr ACPTR
  sta BUF,y
  iny
  cpy #$09
  bne sdr
  cmp #$0D              ; not an SD2IEC (e.g. "31,SYNTAX ERROR"): read on to the CR so a 1541's error LED is cleared
  beq sdend
sdrest:
  lda STATUS
  bne sdend
  jsr ACPTR
  cmp #$0D
  bne sdrest
sdend:
  jsr UNTLK
sdchk:                  ; reply: weekday, year, month, day, hour 1-12, minute, second, AM/PM flag, CR (BCD)
  lda BUF+8
  cmp #$0D
  bne sdbad
  ldx BUF+5
  cpx #$60
  bcs sdbad
  ldy BUF+6
  cpy #$60
  bcs sdbad
  lda BUF+4
  beq sdbad
  cmp #$13
  bcs sdbad
  pha
  lda BUF+7
  beq sdam
  pla
  ora #$80
  pha
sdam:
  pla
  sta HTMP
{SDDATE}  clc
  rts
sdnt:
  jsr UNTLK
  sec
  rts
sdnp:
  jsr UNLSN
sdbad:
  sec
  rts
sdcmd:
  .text "T-RB"
{SDDATECODE}"""
SDDEF_CODE = r"""
sddef:                  ; no RTC answered: C clear + HTMP/X/Y = the default time, once, with the default date
  lda $DBF6
  and #$0F
  cmp #$0A
  bne sdf1
  lda $DBF7
  and #$0F
  cmp #$05
  bne sdf1
  ldx #$08              ; a date is kept: resume the clock from the last hour / minute shown
  jsr sdget
  beq sdf12             ; 00 -> 12 AM
  cmp #$12
  bcc sdfam
  beq sdfpm             ; 12 -> 12 PM
  sed
  sec
  sbc #$12
  cld
sdfpm:
  ora #$80
  bne sdfam
sdf12:
  lda #$12
sdfam:
  sta HTMP
  lda $DBF4             ; kept minutes
  and #$0F
  asl
  asl
  asl
  asl
  sta $016E             ; (DEVN: free here; HTMP holds the hour)
  lda $DBF5
  and #$0F
  ora $016E
  tax
  ldy #$00
  clc
  rts
sdf1:
  lda #{DD}
  ldx #$02
  jsr sdput
  lda #{MM}
  ldx #$04
  jsr sdput
  lda #{YY}
  ldx #$06
  jsr sdput
  lda #{H24}            ; last hour / minute seen
  ldx #$08
  jsr sdput
  lda #$00
  sta $DBF4
  sta $DBF5
  lda #$0A
  sta $DBF6
  lda #$05
  sta $DBF7
  lda #{HCIA}
  sta HTMP
  ldx #{MIN}
  ldy #$00
  clc
  rts
sdget:                  ; colour RAM $DBF6+x, +x+1 -> A = BCD
  lda $DBF6,x
  and #$0F
  asl
  asl
  asl
  asl
  sta HTMP
  lda $DBF7,x
  and #$0F
  ora HTMP
  rts
"""
SDDATE_CODE = r"""
sddate:                 ; keep the T-RB date (BCD day, month, year) for the menu bar date (patch date)
  txa                   ; X / Y = minute / second for the caller
  pha
  tya
  pha
  lda BUF+3
  beq sdd9
  ldx #$02
  jsr sdput
  lda BUF+2
  ldx #$04
  jsr sdput
  lda BUF+1
  ldx #$06
  jsr sdput
  lda #$00              ; last hour seen: none yet
  ldx #$08
  jsr sdput
  lda #$0A              ; valid marks
  sta $DBF6
  lda #$05
  sta $DBF7
sdd9:
  pla
  tay
  pla
  tax
  rts
sdput:
  pha
  lsr
  lsr
  lsr
  lsr
  sta $DBF6,x
  pla
  and #$0F
  sta $DBF7,x
  rts
"""

TEST_CHAM = r"""
* = $9A2C
testcham:
  lda #{HH}
  jsr h24cia
  ldx #{MM}
  ldy #{SS}
  clc
  rts
"""

# ---- sticky menus (bank 1). The drop-down loop at $AD41-$ADA4 normally ends when the button is released. With this
# patch a menu opened by a click stays open: phase 0 = first press held (a release over an item still selects it, so
# press-drag-release keeps working; a release elsewhere keeps the menu open), phase 1 = open with the button up (moving
# over other titles does nothing), phase 2 = the next press: its release selects the item under the pointer, or closes
# the menu on empty space; a press on another title switches to that menu (FC3's own code at $ADB4 / $AE9D does that).
STICKY = r"""
PHASE  = $C03F          ; free byte in the Desktop's RAM page
BUTTON = $03C8          ; 0 = pressed, 1 = released
CURITEM = $C00F         ; highlighted item (0 = none)
* = $9A2C
stickyopen:             ; replaces JSR $AD2F at $AE60
  lda #$00
  sta PHASE
  jmp $AD2F
* = $9A34
stickychk:              ; replaces LDA $03C8 at $ADA1 (followed by BEQ $AD41): Z set = keep the menu open
  ldx PHASE
  lda BUTTON
  cpx #$02
  beq skph2
  cpx #$01
  beq skph1
  cmp #$00              ; phase 0: still held
  beq skcont
  lda CURITEM           ; released over an item: select it
  bne skexit
  inc PHASE             ; released elsewhere: stay open
  bne skcont
skph1:
  cmp #$00
  bne skcont
  inc PHASE             ; pressed again
skcont:
  lda #$00
skexit:
  rts
skph2:
  cmp #$00              ; held: stay; released: close / select
  rts
* = $9A60
stickybar:              ; replaces CMP #$08 / BCC $ADB4 at $AD46; A = pointer y
  cmp #$08
  bcs sbitems
  lda PHASE
  cmp #$01
  beq sbnone
  jmp $ADB4             ; over the title bar while a button is down: FC3's own handling (switch menus)
sbnone:
  jmp $AD82             ; open and button up: just no item highlighted
sbitems:
  jmp $AD4A
"""


def mixed(text):
    """PETSCII for the Desktop's mixed-case font: A-Z upper -> $C1-$DA, a-z lower -> $41-$5A, others as is."""
    out = bytearray()
    for ch in text:
        c = ord(ch)
        out.append(c - 0x41 + 0xC1 if 'A' <= ch <= 'Z' else c - 0x20 if 'a' <= ch <= 'z' else c)
    return out.hex()


def version_bytes(version=None):
    """byte patches for the version texts; texts are written in place (space padded), so they have length limits"""
    v = dict(DEFAULT_VERSION, **(version or {}))
    for k, n in VERSION_LIMITS.items():
        if k not in v:
            continue
        if len(v[k]) > n:
            raise PatchError('version %s text %r is longer than %d characters' % (k, v[k], n))
        if any(not (32 <= ord(c) < 127) for c in v[k]):
            raise PatchError('version %s text %r: use plain ASCII' % (k, v[k]))
    bar = bytes(ord(c) - 0x41 + 0xC1 if 'A' <= c <= 'Z' else ord(c) for c in v['bar'].upper().ljust(4)).hex()
    out = [
        (1, 0xA85E, 'D6322E30', bar),                                   # menu bar "DESKTOP V2.0" -> "DESKTOP <bar>"
        (2, 0x9B3E, 'D4C8C520C6C9CEC1CC20C3C1D2D4D2C9C4C7C5A0C9C9C92B', mixed(v['title'].ljust(24))),
        (2, 0x9BF7, 'C44556454C4F50454420494E20313938372F32303135', mixed(v['line'].ljust(22))),
    ]
    # INFO > DESKTOP window (module versions), only when the project sets them
    if v.get('desktop'):
        out.append((2, 0x9CC0, 'D6C5D2D3C9CFCE2020322E30', mixed(('VERSION ' + v['desktop']).ljust(12))))
    if v.get('clock'):
        out.append((2, 0x9CF0, 'D6312E3020', mixed(('V' + v['clock']).ljust(5))))
    if v.get('date'):
        out.append((2, 0x9D53, 'C4C1D4C53A20CAC1CE2032303135', mixed(('DATE: ' + v['date']).ljust(14))))
    return out


BYTES = {
    'sticky': [(1, 0xAE60, '202FAD', '202C9A'), (1, 0xADA1, 'ADC803', '20349A'), (1, 0xAD46, 'C908906A', '4C609AEA')],
    'clock': [
        # other Desktop (re)entry paths: $BE init $10 -> $90. Not bank 1 $BD05 (ROM 1-20 had it): that is FC3's
        # BASIC-mode IRQ ($BD02: "$BD = $D4, $BE = $10" while BASIC waits for a key); with $90 the Desktop clock code
        # ran in BASIC's interrupts and could hang the machine after Desktop > BASIC.
        (1, 0xBFE5, '10', '90'), (1, 0xBFF6, '10', '90'),
        # cold start: "STX $C023 / STX $BE" -> "JSR beinit / NOP / NOP"
        (1, 0x8CE5, '8E23C086BE', '20C09EEAEA'),
        # CLOCK > TIME shown checked from the start (bank 0 menu record, copied to RAM $C102 at reset):
        # flags +6 bit 1 = checked, and the check glyph $1F in the label "TIME|    " at offset 8
        (0, 0xBE68, '20', '22'), (0, 0xBE88, '20', '1F'),
    ],
    '24h': [(2, 0x87B6, '00', '01')],
    'rtc': [(1, 0x9E73, '20FE8D', '20889E')],     # JSR $8DFE -> JSR rtcboot ($9E88)
}

# ---- patch frzturbo: the freezer's display interrupt at 1 MHz.
# The freezer (bank 3, Ultimax) splits its screen and colours the menu sprites (the select box) with cycle-counted
# delay loops in its raster interrupt ($FB00 = bank 3 $BB00, through the Ultimax IRQ vector). With the Chameleon
# turbo on, the loops end too early: the splits and the select box land on the wrong lines. The two hooks switch
# the turbo off ($D0F3 bit 7, config mode) for the interrupt and put the saved value back before its RTI.
# Without a Chameleon, $D0FE / $D0F3 are read-only VIC mirrors, so the writes do nothing.
FRZ_TURBO = r"""
* = $9E30
fta:
  sei
  pha
  txa
  pha
  tya
  pha
  lda #$2A
  sta $D0FE
  lda $D0F3
  pha
  and #$1F              ; turbo, button mode and $D030 mirror off: 1 MHz
  sta $D0F3
  lda #$FF
  sta $D0FE
  jmp $FB06
ftb:
  pla
  tax
  lda #$2A
  sta $D0FE
  stx $D0F3
  lda #$FF
  sta $D0FE
  pla
  tay
  pla
  tax
  pla
  rti
"""


def frzturbo_bytes():
    segs, sym = assemble(FRZ_TURBO)
    code = bytes(segs[0][1])
    ftb = sym['ftb']
    return [(3, 0x9E30, 'FF' * len(code), code.hex().upper()),
            (3, 0xBB00, '78488A489848', '4C309EEAEAEA'),
            (3, 0xBB86, '68A868AA6840', '4C%02X%02XEAEAEA' % (ftb & 0xFF, ftb >> 8))]


LIMITS = {
    1: [(0x80C0, 0x8100), (0x9A2C, 0x9A80), (0x9E88, 0x9EE0), (0xA960, 0xA980), (0xB471, 0xB4B9), (0xB6DA, 0xB700)],
    14: [(0xBE00, 0xBFF0)],                             # $BFF0-$BFFF: the stock SIMONS BASIC name
    2: [(0x9DBA, 0x9DD8), (0x9DF0, 0x9E00)],            # NOP padding left by the FC3+ 4.1 authors
    'debug14': [(0xBE00, 0xBFF0)],   # debug builds only
}
FREE_OK = (0x00, 0xFF)
FREE_OK_BANK2 = (0xEA,)

# ---- patch date: "dd.mm.yy hh mm" in the menu bar (bank 2 clock module, see README)
COLON_X = 299           # x of the blinking colon (the space between hours and minutes in the date text)
DATE_BUF = 0x01A0       # the text the Desktop draws (17 bytes); RTC registers $01B0-$01B6 (read before), $01B8-$01BC
DATE_TRAMP = 0x0152     # 14-byte bank-switch trampoline


def date_bytes(merged=False):
    out = [] if merged else [
        # menu titles narrower (cell widths, bank 0 bar entries +6), in multiples of 8: the drop-downs save and
        # restore the screen in 8-pixel columns. INFO 32->24, SYSTEM 48->40, CLOCK 40->32, TOOLS 40->32.
        # (Not needed with patch merge: without PROJECT the titles end at x=208.)
        (0, 0xBDC6, '20', '18'), (0, 0xBDD0, '30', '28'), (0, 0xBDEE, '28', '20'), (0, 0xBECE, '28', '20')]
    out += [
        # clock area: columns 29-39 (was 31-39), text at x = 232 (was 272), text from the date hook
        (2, 0x81D6, 'A9F0858C858E', 'A9E0858C858E'), (2, 0x81EB, 'A20186FAA210A001', 'A20086FAA2E8A001'),   # x = $00E8 ($FA = x high), row 1
        (2, 0x81F8, 'A20DA0C2A90A2005DE', '20BA9DEAEAEAEAEAEA'),
        (2, 0x9DD8, 'A04F', 'A05F'), (2, 0x9DE4, 'A04F', 'A05F'),
    ]
    # the blinking colon (IRQ, bank 1 $8862-$88CD; was rows 3 and 6 at x=284): bit of COLON_X, rows 4 and 7
    col, bit = COLON_X // 8, 0x80 >> (COLON_X % 8)
    old = bytes.fromhex('a5be2980f066ad09dc2901d031ad1b212908f027ad1b412908f020ad1b2129f78d1b21ad1e2129f78d1e21ad1b41'
                        '29f78d1b41ad1e4129f78d1e414cce88ad1b212908d027ad1b412908d020ad1b2109088d1b21ad1e2109088d1e21'
                        'ad1b4109088d1b41ad1e4109088d1e41')
    new = bytearray(old)
    i = 0
    while i < len(new) - 2:
        a = new[i + 1] | new[i + 2] << 8
        if new[i] in (0xAD, 0x8D) and a in (0x211B, 0x211E, 0x411B, 0x411E):
            a = (0x2000 if a < 0x4000 else 0x4000) + col * 8 + (4 if (a & 0xFF) == 0x1B else 7)   # the ':' glyph's dots
            new[i + 1], new[i + 2] = a & 0xFF, a >> 8
            i += 3
            continue
        if new[i] in (0x29, 0x09) and new[i + 1] in (0x08, 0xF7):
            new[i + 1] = bit if new[i + 1] == 0x08 else (~bit & 0xFF)
            i += 2
            continue
        i += 1
    out.append((1, 0x8862, old.hex(), bytes(new).hex()))
    return out


MERGE_INSTALLS = [      # bank 2 handler install calls "LDX #menu / LDY #item ... LDA #$3D / JSR $DE05": (addr, old, new)
    (0x8117, (5, 1), (4, 1)), (0x8128, (5, 2), (4, 2)), (0x8139, (5, 3), (4, 3)),        # CLOCK: menu 5 -> 4
    (0x902A, (4, 1), (3, 1)), (0x9669, (4, 2), (3, 2)), (0x8904, (4, 3), (3, 3)),        # UTILITIES: menu 4 -> 3
    (0xAB67, (4, 4), (3, 4)), (0xA017, (4, 5), (3, 5)),
    (0xB400, (3, 1), (3, 6)), (0x9907, (3, 2), (3, 7)), (0x995C, (3, 3), (3, 8)),        # PROJECT -> UTILITIES 6-8
]


def dateset_bytes(date_at, nav=False):
    from . import dateset
    return dateset.template_bytes(date_panel_sym(date_at[1], date_at[0], nav))


def winnav_bytes(date_at):
    from . import dateset
    return dateset.nav_bytes(date_panel_sym(date_at[1], date_at[0], True))


def merge_bytes(labels):
    """patch merge: labels = (NOTE DLINK, NOTE TLINK) label addresses in bank 1 (the builder puts them in its label block)"""
    dl, tl = labels
    out = [
        (0, 0xBDCA, '74C0', '7EC0'),     # SYSTEM bar entry: next = UTILITIES (PROJECT left out)
        (0, 0xBE5A, '0000', 'C2C0'),     # TAPE (last UTILITIES item): next = NOTEPAD ($BE22, RAM $C0C2)
        (0, 0xBDE5, '29', '41'),         # UTILITIES height: 8 items
        (0, 0xBE2C, '14A8', '%02X%02X' % (dl & 0xFF, dl >> 8)),   # DLINK record label -> NOTE DLINK
        (0, 0xBE34, '1AA8', '%02X%02X' % (tl & 0xFF, tl >> 8)),   # TLINK record label -> NOTE TLINK
    ]
    for a, (m0, i0), (m1, i1) in MERGE_INSTALLS:
        out.append((2, a, 'A2%02XA0%02X' % (m0, i0), 'A2%02XA0%02X' % (m1, i1)))
    return out


DATE_HOOK = r"""
* = $9DBA
dhook:                  ; instead of "draw the clock text at $C20D": build the date text in a Tools bank, draw it
  php
  sei                   ; the IRQ vector goes through the FC3 glue at $DExx: no IRQ while a Tools bank is mapped
  ldx #$0D
dh1:
  lda $9DF0,x
  sta {TRAMP},x
  dex
  bpl dh1
  jsr {TRAMP}
  plp
  ldx #<{BUF}
  ldy #>{BUF}
  lda #$0A
  jmp $DE05
* = $9DF0
  lda #{BANK}           ; copied to {TRAMP}
  sta $DFFF
  jsr {CODE}
  lda #$42
  sta $DFFF
  rts
"""

DATE_HOOK2 = r"""
* = $9DBA
dhook:                  ; instead of "draw the clock text at $C20D": build the date text in a Tools bank, draw it
  jsr dsub
  ldx #<{BUF}
  ldy #>{BUF}
  lda #$0A
  jmp $DE05
dsub:                   ; also called at Desktop start through $9D95 (installs the Date panel's RAM part)
  php
  sei                   ; the IRQ vector goes through the FC3 glue at $DExx: no IRQ while a Tools bank is mapped
  ldx #$0D
dh1:
  lda $9DF0,x
  sta {TRAMP},x
  dex
  bpl dh1
  jsr {TRAMP}           ; X = $FF: the menu bar date
  plp
  rts
* = $9DF0
  lda #{BANK}           ; copied to {TRAMP}
  sta $DFFF
  jsr {CODE}
  lda #$42
  sta $DFFF
  rts
"""

# MMC64 emulation on (with the RTC select bits) and its BIOS off, for code in a Tools bank. With the MMC64 on, its
# BIOS ROM has priority over the FC3 ROM until $DF11 bit 0 is set, so the two writes run from a 7-byte stub pushed on
# the stack (sta $D0F1 / sta $DF11 / rts, A = $03), never from the cartridge. Interrupts off; A and X changed.
MMCON_STACK = r"""mmcon:
  lda #$60              ; rts         (pushed last byte first: the stub runs upwards)
  pha
  lda #$DF              ; sta $DF11
  pha
  lda #$11
  pha
  lda #$8D
  pha
  lda #$D0              ; sta $D0F1
  pha
  lda #$F1
  pha
  lda #$8D
  pha
  tsx                   ; the stub starts at $0101,x
  lda #>mmret-1         ; its RTS returns to mmret
  pha
  lda #<mmret-1
  pha
  lda #$01              ; and this RTS goes to the stub
  pha
  txa
  pha
  lda #$03
  rts
mmret:
  pla                   ; drop the stub
  pla
  pla
  pla
  pla
  pla
  pla
  rts
"""

DATE_CODE = r"""
BUF = {BUF}
CR = $DBF6              ; colour RAM, low nibbles: +0 $A, +1 $5 = valid; +2..+7 day, month, year (BCD digits);
                        ; +8, +9 the last hour seen (midnight roll-over without a Chameleon); $DBF4/5 its minutes
HR = $01B8              ; hour, 24-hour BCD
TMP = $01B9
DD = $01BA
MM = $01BB
YY = $01BC
REGS = $01B0            ; RTC registers 2-8
* = {ORG}
datecode:               ; runs with this Tools bank mapped (ROMH), interrupts off
  lda $C209             ; TOD hours (BCD 1-12, bit 7 = PM), copied by the clock module
  and #$1F
  sta HR
  lda $C209
  bpl dam
  lda HR
  cmp #$12
  beq hdone             ; 12 PM = 12
  sed
  clc
  adc #$12
  cld
  sta HR
  jmp hdone
dam:
  lda HR
  cmp #$12
  bne hdone
  lda #$00              ; 12 AM = 00
  sta HR
hdone:
  lda #$2A              ; Chameleon config mode
  sta $D0FE
  lda $D0FE
  cmp #$FF
  beq nocham
  lda $D0F1
  pha
  jsr mmcon             ; MMC64 emulation with the RTC select bits, BIOS off
  lda #$13              ; 250 kHz, RTC selected
  sta $DF11
  lda #$92              ; PCF2123: read from register 2
  jsr spi
  ldx #$00
rd1:
  jsr spi0
  sta REGS,x
  inx
  cpx #$07
  bne rd1
  lda #$03              ; RTC deselected
  sta $DF11
  pla
  sta $D0F1
  lda #$FF              ; config mode off
  sta $D0FE
  lda REGS+3            ; day 1-31
  and #$3F
  beq nocham
  cmp #$32
  bcs nocham
  ldx #$02
  jsr putbcd
  lda REGS+5            ; month 1-12
  and #$1F
  beq nocham
  cmp #$13
  bcs nocham
  ldx #$04
  jsr putbcd
  lda REGS+6            ; year
  ldx #$06
  jsr putbcd
  lda #$0A
  sta CR
  lda #$05
  sta CR+1
  jmp havedate
nocham:
  jsr valid             ; a date kept from the SD2IEC (or an earlier read)?
  bcc kept
  lda #{DD}             ; no: the default date
  ldx #$02
  jsr putbcd
  lda #{MM}
  ldx #$04
  jsr putbcd
  lda #{YY}
  ldx #$06
  jsr putbcd
  lda HR
  ldx #$08
  jsr putbcd
  lda #$0A
  sta CR
  lda #$05
  sta CR+1
kept:
  ldx #$08              ; hour went down since the last time (past midnight): next day
  jsr getbcd
  cmp HR
  beq havedate
  bcc havedate
  jsr nextday
havedate:
  lda HR
  ldx #$08
  jsr putbcd
  lda $C20A             ; and the minutes, at $DBF4/$DBF5 (a Desktop start without RTC resumes the clock from here)
  pha
  lsr
  lsr
  lsr
  lsr
  sta $DBF4
  pla
  and #$0F
  sta $DBF5
  ldy #$00
  ldx #$02
  jsr getbcd
  jsr emit2
  jsr dot
  ldx #$04
  jsr getbcd
  jsr emit2
  jsr dot
  lda #$20              ; century: 20yy
  jsr emit2
  ldx #$06
  jsr getbcd
  jsr emit2
tpart:
  lda #$20
  sta BUF,y
  iny
  lda HR
  jsr emit2
  lda #$3A              ; ':' (its dots blink: the Desktop's IRQ toggles them, see COLON_X)
  sta BUF,y
  iny
  lda $C20A             ; minutes
  jsr emit2
  lda #$00
  sta BUF,y
  rts
valid:                  ; C clear = a valid date is kept (marks $A, $5; day 01-31; month 01-12)
  lda CR
  and #$0F
  cmp #$0A
  bne vbad
  lda CR+1
  and #$0F
  cmp #$05
  bne vbad
  ldx #$02
  jsr getbcd
  beq vbad
  cmp #$32
  bcs vbad
  ldx #$04
  jsr getbcd
  beq vbad
  cmp #$13
  rts
vbad:
  sec
  rts
dot:
  lda #$2E              ; '.' (menu font: codes from $20 are ASCII, digits are $10-$19)
  sta BUF,y
  iny
  rts
emit2:                  ; A = BCD -> two digits (font codes $10-$19)
  pha
  lsr
  lsr
  lsr
  lsr
  ora #$10
  sta BUF,y
  iny
  pla
  and #$0F
  ora #$10
  sta BUF,y
  iny
  rts
putbcd:                 ; A = BCD -> CR+x, CR+x+1
  pha
  lsr
  lsr
  lsr
  lsr
  sta CR,x
  pla
  and #$0F
  sta CR+1,x
  rts
getbcd:                 ; CR+x, CR+x+1 -> A = BCD
  lda CR,x
  and #$0F
  asl
  asl
  asl
  asl
  sta TMP
  lda CR+1,x
  and #$0F
  ora TMP
  rts
nextday:
  ldx #$02
  jsr getbcd
  jsr bcd2bin
  sta DD
  ldx #$04
  jsr getbcd
  jsr bcd2bin
  sta MM
  ldx #$06
  jsr getbcd
  jsr bcd2bin
  sta YY
  inc DD
  ldx MM
  lda dim-1,x
  cpx #$02
  bne nx1
  lda YY                ; February: 29 days when the year is divisible by 4 (2000-2099)
  and #$03
  bne nx0
  lda #29
  bne nx1
nx0:
  lda #28
nx1:
  cmp DD
  bcs nxok
  lda #$01
  sta DD
  inc MM
  lda MM
  cmp #13
  bcc nxok
  lda #$01
  sta MM
  inc YY
  lda YY
  cmp #100
  bcc nxok
  lda #$00
  sta YY
nxok:
  lda DD
  jsr bin2bcd
  ldx #$02
  jsr putbcd
  lda MM
  jsr bin2bcd
  ldx #$04
  jsr putbcd
  lda YY
  jsr bin2bcd
  ldx #$06
  jmp putbcd
bcd2bin:
  pha
  and #$F0
  lsr
  sta TMP
  lsr
  lsr
  clc
  adc TMP
  sta TMP
  pla
  and #$0F
  clc
  adc TMP
  rts
bin2bcd:
  ldx #$00
  sec
bb1:
  sbc #10
  bcc bb2
  inx
  bcs bb1
bb2:
  adc #10
  sta TMP
  txa
  asl
  asl
  asl
  asl
  ora TMP
  rts
spi0:
  lda #$00
spi:
  sta $DF10
spw:
  lda $DF12
  lsr
  bcs spw
  lda $DF10
  rts
{MMCON}dim:
  .byte 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31
"""


DATE_DEFAULT = (8, 12, 26, 14, 0)     # 08.12.2026 14:00 when no RTC answers (and no date is kept)


def default_fill(src):
    d, m, y, h, mi = DATE_DEFAULT
    bcd = lambda v: '$%02X' % ((v // 10) << 4 | v % 10)
    h12 = 12 if h % 12 == 0 else h % 12                      # rtcboot wants BCD 1-12 + bit 7 PM (it does the
    hcia = '$%02X' % (((h12 // 10) << 4 | h12 % 10) | (0x80 if h >= 12 else 0))   # CIA's 12 AM/PM quirk itself)
    return (src.replace('{DD}', bcd(d)).replace('{MM}', bcd(m)).replace('{YY}', bcd(y)).replace('{H24}', bcd(h))
            .replace('{HCIA}', hcia).replace('{MIN}', bcd(mi)))


def date_code(org, bank=0, panel=False, nav=False):
    """the menu bar date code; with panel (patch dateset) also the CLOCK > SETTINGS Date panel and its RAM part"""
    src = default_fill(DATE_CODE).replace('{BUF}', '$%04X' % DATE_BUF).replace('{MMCON}', MMCON_STACK)
    if not panel:
        return assemble(src.replace('{ORG}', '$%04X' % org))[0][0][1]
    from . import dateset
    ram, rsym = dateset.ram_image(org, bank, nav)
    equ, _, body = src.partition('* = {ORG}')
    psrc = dateset.panel_source(rsym, DATE_DEFAULT[:3], nav, len(ram)).replace('CR = $DBF6\n', '')
    # X = $FF: from the clock (menu bar date) or, with $DBF3 = $C, from the Desktop start (install only: the clock
    # is not set yet then, so no date logic); X = 0-5: a Date panel function
    full = (equ + '* = $%04X\nentry:\n  cpx #$FF\n  bne panelgo\n  jsr install\n  lda $DBF3\n  and #$0F\n'
            '  cmp #$0C\n  bne clock\n  lda #$00\n  sta $DBF3\n  rts\nclock:\n  jmp datecode\npanelgo:\n  jmp panel\n'
            % org + body + psrc + 'rimg:\n' + bytes_lines(ram) + '\nrimgend:\n')
    return assemble(full)[0][0][1]


def date_panel_sym(org, bank, nav=False):
    from . import dateset
    return dateset.ram_image(org, bank, nav)[1]


def bytes_lines(b):
    return '\n'.join('  .byte ' + ', '.join('$%02X' % x for x in b[i:i + 16]) for i in range(0, len(b), 16))


def apply(d, patches, version=None, say=None, date_at=None, merge_labels=None):
    """apply ROM patches in place to a 16-bank FC3+ CRT image (bytearray); returns the assembler symbols"""
    say = say or (lambda *a: None)
    if not (d[:16] == b'C64 CARTRIDGE   ' and len(d) == 64 + 16 * 16400):
        raise PatchError('expected a 16-bank (256 KB) FC3+ CRT')

    def off(bank, addr):
        return 64 + bank * 16400 + 16 + (addr - 0x8000)

    names = [p.split('=')[0] for p in patches]
    if 'rtc' in names and 'clock' not in names:
        raise PatchError('rtc needs clock (shared code area)')
    if 'date' in names and 'clock' not in names:
        raise PatchError('date needs clock')
    if 'merge' in names and not merge_labels:
        raise PatchError('merge: its labels must be placed first (build it with the builder)')
    if 'dateset' in names and 'date' not in names:
        raise PatchError('dateset needs date')
    if 'winnav' in names and 'dateset' not in names:
        raise PatchError('winnav needs dateset (its hooks live in the Date panel\'s RAM part)')
    if 'date' in names and not date_at:
        raise PatchError('date: its code must be placed in a Tools bank first (build it with the builder)')
    tsd = [p.split('=')[1].split(',') for p in patches if p.startswith('test_sd=')]
    tch = [p.split('=')[1].split(',') for p in patches if p.startswith('test_cham=')]

    jobs = []       # (bank, source)
    if 'clock' in names:
        b1 = EQU + COMMON
        if 'rtc' in names:
            b1 += RTC + CHAM
            if tch:
                hh, mm, ss = tch[0]
                b1 += TEST_CHAM.format(HH='$' + hh, MM='$' + mm, SS='$' + ss)
        jobs.append((1, b1))
    if 'sticky' in names:
        jobs.append((1, STICKY))
    if 'rtc' in names:
        head = SD14_REAL_HEAD.replace('{DEBUG}', SD14_DEBUG if 'debug' in names else '')
        # test only: skip the bus unless $C7F0 = $5A (lets a test boot once without touching the drive)
        gate = '  lda $C7F0\n  cmp #$5A\n  beq gate1\n  sec\n  rts\ngate1:\n' if 'test_gate' in names else ''
        head = head.replace('{GATE}', gate)
        if tsd:
            hh, mm, ss, pm = tsd[0]
            head = SD14_TEST_HEAD.format(HH='$' + hh, MM='$' + mm, SS='$' + ss, PM='$' + pm)
        pdebug = '  sta $02B5\n  ldx $DD00\n  stx $02B6\n' if 'debug' in names else ''
        body = SD14_BODY.replace('{PDEBUG}', pdebug)
        dt = 'date' in names
        body = body.replace('{SDDATE}', '  jsr sddate\n' if dt else '').replace(
            '{SDDATECODE}', (SDDATE_CODE + default_fill(SDDEF_CODE)) if dt else '')
        head = head.replace('{SDNONE}', '  jsr sddef\n  bcc sdok\n' if dt else '')
        jobs.append((14, EQU + head + body))
    if 'date' in names:
        jobs.append((2, (DATE_HOOK2 if 'dateset' in names else DATE_HOOK).replace('{TRAMP}', '$%04X' % DATE_TRAMP).replace('{BUF}', '$%04X' % DATE_BUF)
                     .replace('{BANK}', '$%02X' % (0x40 | date_at[0])).replace('{CODE}', '$%04X' % date_at[1])))

    for name in names:
        for bank, addr, old, new in (version_bytes(version) if name == 'version' else
                                     date_bytes('merge' in names) if name == 'date' else
                                     merge_bytes(merge_labels) if name == 'merge' else
                                     dateset_bytes(date_at, 'winnav' in names) if name == 'dateset' else
                                     winnav_bytes(date_at) if name == 'winnav' else
                                     frzturbo_bytes() if name == 'frzturbo' else BYTES.get(name, [])):
            old, new = bytes.fromhex(old), bytes.fromhex(new)
            o = off(bank, addr)
            if d[o:o + len(old)] != old:
                raise PatchError('%s: bank %d $%04X holds %s, expected %s (patch already applied, or not an FC3+ 4.1 base?)' % (name, bank, addr, d[o:o+len(old)].hex(), old.hex()))
            d[o:o + len(new)] = new
            say('bank %2d $%04X  %s -> %s  (%s)' % (bank, addr, old.hex(), new.hex(), name))

    syms = {}
    for bank, src in jobs:
        segs, sym = assemble(src)
        syms[bank] = sym
        ranges = []
        for a, b in segs:
            e = a + len(b)
            lim = LIMITS['debug14'] if (bank == 14 and 'debug' in names) else LIMITS[bank]
            if not any(lo <= a and e <= hi for lo, hi in lim):
                raise PatchError('bank %d segment $%04X-$%04X outside the free areas' % (bank, a, e - 1))
            if any(a < e2 and a2 < e for a2, e2 in ranges):
                raise PatchError('bank %d segments overlap at $%04X' % (bank, a))
            ranges.append((a, e))
            o = off(bank, a)
            bad = [i for i, x in enumerate(d[o:o + len(b)]) if x not in FREE_OK + (FREE_OK_BANK2 if bank == 2 else ())]
            if bad:
                raise PatchError('bank %d $%04X: not free (patch already applied?)' % (bank, a + bad[0]))
            d[o:o + len(b)] = b
            say('bank %2d $%04X-$%04X  %3d bytes new code' % (bank, a, e - 1, len(b)))

    if tch:
        # TEST: rtcboot "JSR chamrtc" -> "JSR testcham"
        s1 = syms[1]
        call = bytes([0x20, s1['chamrtc'] & 0xff, s1['chamrtc'] >> 8])
        base = off(1, s1['rtcboot'])
        k = bytes(d[base:base + 47]).find(call)
        assert k > 0, 'JSR chamrtc not found in rtcboot'
        d[base + k + 1:base + k + 3] = bytes([s1['testcham'] & 0xff, s1['testcham'] >> 8])
        say('TEST: rtcboot calls testcham')

    return syms


def build(src_crt, out_crt, patches, quiet=False, version=None):
    """file wrapper: read src_crt, apply patches, write out_crt"""
    say = (lambda *a: None) if quiet else print
    d = bytearray(open(src_crt, 'rb').read())
    syms = apply(d, patches, version, say)
    open(out_crt, 'wb').write(d)
    say('wrote', out_crt)
    return syms


if __name__ == '__main__':
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2], sys.argv[3:])
