"""Desktop windows started from a menu item: a fixed text window (e.g. INFO > SYSTEM) and the Chameleon clock window.

How they run (all found in the FC3+ 4.1 Desktop):
- The item's handler is the shared launcher in bank 2 (interrupts off, `$DFFF` = this bank, JMP entry).
- The code lives in a Tools bank at $A000-$BFFF (ROMH: the Chameleon's MMC64 BIOS can map over $8000 while the RTC is
  read). It builds the window description in RAM at DESC = $CC5A, over the TLINK texts and the VERSION window, which
  bank 2 copies there at Desktop start (bank 2 $9A92-$9D72 -> $CAD2-$CDB2).
- A 55-byte routine copied to $0168 switches back to bank 2 (the $DExx glue and the IRQ vector are only valid with an
  FC3 bank mapped), turns interrupts on and opens the window with Desktop function $4A (modal: it returns after
  CONTINUE). Then it maps the Tools bank again (interrupts off) and jumps to 'nextpage' in ROM, which copies the next
  page in and jumps back to $0168, or, after the last page, to the routine's end: bank 2, interrupts on, restore
  $CC5A-$CDB2 from bank 2 $9C1A with the bank 2 copy helper ($BFF7), return to the menu. Page counter at $019F.
Window description: [first record][left button][right button][0], then records x, y, style, text, $00, ..., $00.
Right button $CB16 = the Desktop's "CONTINUE" text. Styles: $82 title, $81 heading, $01 plain.
The window has a fixed size: 9 rows; rows 1-7 up to 36 characters, rows 8-9 up to 21 (next to CONTINUE).
A text window may have several pages: CONTINUE on one page opens the next (the RAM routine maps the Tools bank
again, with interrupts off, to copy the next page in).

With patch winnav (nav=True) a window has a close box (X, top right) and, with several pages, "<" / ">" buttons
instead of CONTINUE: $4A's left button ("<", returns X = $00) and right button (">", X = $FF) are FC3's own; the
close box is a third gadget that FC3 doesn't know. Two hooks in bank 1's $4A wait loop (the dateset RAM part,
$CE80+) draw it once (FC3's gadget routine $914A) and test it before the right button; a hit takes FC3's button
path and returns the record's byte $0F = $58. They act only on windows marked as ours: header byte 6 = $58
(ignored by FC3 while byte 7 = 0) and close record byte 0 = $C3.
Description with nav: [first record][left][right][$58][0], close record (16 bytes: $C3, 0, x, y, w, h, label,
flags $1D like FC3's buttons, 0 x 6, $58), its label (dx, dy, $81, "X", 0), drawn flag, "<" 0, ">" 0, records.
Rows 8-9 sit next to the arrows: x = 34 after a "<" (else 12), 30 characters next to one arrow, 24 between two.
"""
from .asm6502 import assemble

DESC = 0xCC5A
DESC_MAX = 0xCDB2 - DESC + 1          # 345 bytes
RAMR = 0x0168
CONTINUE = 0xCB16
ROW_Y = [7, 18, 27, 36, 45, 54, 63, 72, 81]
MAX_ROWS = len(ROW_Y)
MAX_CHARS = [36] * 7 + [21] * 2   # rows 8-9 sit next to the CONTINUE button
NAV_MAGIC = 0x58                  # header byte 6 and the close box's return value
NAV_HDR = 8 + 16 + 5 + 1 + 4      # header, close record, its label, drawn flag, "<" 0 ">" 0
CLOSE_BOX = (179, 5, 9, 9)        # x, y, w, h in the window (200 x 100); drawn like FC3's buttons: x-3 .. x+w+3
CLOSE_LABEL = (2, 1)
TITLE_NAV_MAX = 24                # the title row ends left of the close box
ARROW_X, ARROW_CUT = 34, 6        # rows 8-9: x after a "<"; characters lost per arrow (of 36)


class WindowError(Exception):
    pass


def mixed(text):
    """Desktop mixed-case PETSCII: A-Z -> $C1-$DA, a-z -> $41-$5A"""
    out = bytearray()
    for ch in text:
        c = ord(ch)
        if not 32 <= c < 127:
            raise WindowError('character %r not allowed in window text' % ch)
        out.append(c - 0x41 + 0xC1 if 'A' <= ch <= 'Z' else c - 0x20 if 'a' <= ch <= 'z' else c)
    return bytes(out)


def nav_header(page=0, pages=1):
    """the nav header (NAV_HDR bytes) for page k of n: close box, "<" on pages 2.., ">" on all but the last"""
    lt, gt = DESC + NAV_HDR - 4, DESC + NAV_HDR - 2
    left = lt if page > 0 else 0
    right = gt if page < pages - 1 else 0
    first = DESC + NAV_HDR
    lab = DESC + 8 + 16
    x, y, w, h = CLOSE_BOX
    rec = bytes([0xC3, 0, x, y, w, h, lab & 0xFF, lab >> 8, 0x1D, 0, 0, 0, 0, 0, 0, NAV_MAGIC])
    return (bytes([first & 0xFF, first >> 8, left & 0xFF, left >> 8, right & 0xFF, right >> 8, NAV_MAGIC, 0]) + rec
            + bytes(CLOSE_LABEL) + bytes([0x81]) + mixed('X') + b'\x00' + b'\x00' + mixed('<') + b'\x00'
            + mixed('>') + b'\x00')


def description(lines, nav=False, page=0, pages=1):
    """lines: first = title; '#' prefix = heading style. -> (bytes, {name: offset}) ; '{name:n}' marks a field
    nav: close box + arrows (patch winnav); page / pages: which page of how many"""
    hdr = nav_header(page, pages) if nav else None
    hlen = len(hdr) if nav else 8
    left = nav and page > 0
    right = nav and page < pages - 1
    if not lines:
        raise WindowError('window text is empty')
    if len(lines) > MAX_ROWS:
        raise WindowError('window text has %d lines, the window shows %d' % (len(lines), MAX_ROWS))
    recs = bytearray()
    fields = {}
    for row, ln in enumerate(lines):
        style = 0x82 if row == 0 else 0x01
        if row and ln.startswith('#'):
            style, ln = 0x81, ln[1:]
        text = bytearray()
        while '{' in ln:                               # {name:width} = a field the code fills in
            pre, _, rest = ln.partition('{')
            spec, _, ln = rest.partition('}')
            name, _, width = spec.partition(':')
            text += mixed(pre)
            fields[name] = hlen + len(recs) + 3 + len(text)
            text += b' ' * int(width)
        text += mixed(ln)
        if nav:
            mx = TITLE_NAV_MAX if row == 0 else 36 - ARROW_CUT * ((left + right) if row >= 7 else 0)
            why = (', left of the close box' if row == 0 else ', next to the arrows' if mx < 36 else '')
        else:
            mx = MAX_CHARS[row]
            why = ', next to the CONTINUE button' if row >= 7 else ''
        if len(text) > mx:
            raise WindowError('line %d is %d characters long (max %d%s): %r' % (row + 1, len(text), mx, why, ln))
        x = ARROW_X if (left and row >= 7) else 12
        recs += bytes([x, ROW_Y[row], style]) + text + b'\x00'
    recs += b'\x00'
    first = DESC + 8
    if nav:
        d = hdr + recs
    else:
        d = bytes([first & 0xFF, first >> 8, 0, 0, CONTINUE & 0xFF, CONTINUE >> 8, 0, 0]) + recs
    if len(d) > DESC_MAX:
        raise WindowError('window text needs %d bytes, room is %d (shorten it)' % (len(d), DESC_MAX))
    return d, fields


def _bytes(b):
    return '\n'.join('  .byte ' + ', '.join('$%02X' % x for x in b[i:i + 16]) for i in range(0, len(b), 16))


def _copy_desc(label, n, tag=''):
    """code: copy n bytes from 'label' to DESC (tag: unique loop labels when a page is copied in two places)"""
    s = ''
    lp = label + tag
    if n >= 256:
        s += ('  ldy #$00\n%s_c1:\n  lda %s,y\n  sta $%04X,y\n  iny\n  bne %s_c1\n' % (lp, label, DESC, lp))
    r = n - 256 if n >= 256 else n
    if r:
        base = 256 if n >= 256 else 0
        src = '%s+$FF' % label if base else '%s-1' % label
        s += ('  ldy #$%02X\n%s_c2:\n  lda %s,y\n  sta $%04X,y\n  dey\n  bne %s_c2\n'
              % (r, lp, src, DESC + base - 1, lp))
    return s


TAIL = r"""
show:                   ; copy the routine below to RAMR and run it there
  lda #$00
  sta $019F             ; page counter
  ldx #ramr_end-ramr-1
sh1:
  lda ramr,x
  sta $0168,x
  dex
  bpl sh1
  jmp $0168
ramr:                   ; runs at $0168 (55 bytes, whatever the number of pages)
  lda #$42              ; bank 2 back (FC3 glue at $DExx, IRQ vector)
  sta $DFFF
  cli
  ldx #<DESC
  ldy #>DESC
  lda #$4A              ; Desktop: info window with CONTINUE, returns when it is closed
  jsr $DE05
  sei                   ; this Tools bank again: next page or done
  lda #{BANK}
  sta $DFFF
  jmp nextpage
rdone:
  lda #$42
  sta $DFFF
  cli
  ldx #$1A              ; restore $CC5A-$CDB2 (TLINK texts, VERSION window) from bank 2 $9C1A
  ldy #$9C
  stx $FC
  sty $FD
  ldx #$5A
  ldy #$CC
  stx $FE
  sty $FF
  ldx #$58              ; $158 + 1 bytes
  ldy #$01
  jmp $BFF7             ; bank 2 copy helper; its RTS returns to the menu
ramr_end:
nextpage:               ; in ROM: copy the next page and show it, or finish
{NAV}  inc $019F
  ldx $019F
{DISPATCH}  jmp $0168+rdone-ramr
"""
NAV_NEXT = r"""  cpx #$FF              ; X from $4A: $FF = ">", $00 = "<", $58 = close box
  beq npf
  txa
  bne npx
  dec $019F
  dec $019F
npf:
"""


def tail(pages=1, bank=0, nav=False):
    first = 0 if (nav and pages > 1) else 1     # one page (also the clock window): the close box is all there is
    disp = ''.join('  cpx #$%02X\n  bne np%d\n  jmp page%d\nnp%d:\n' % (k, k, k, k) for k in range(first, pages))
    return (TAIL.replace('{BANK}', '$%02X' % (0x40 | bank)).replace('{DISPATCH}', disp + ('npx:\n' if nav else ''))
            .replace('{NAV}', NAV_NEXT if nav else ''))


MAX_PAGES = 16            # the page chain has no fixed size; 16 keeps INFO windows short enough to read


def pages_of(spec):
    """a text window: a list of lines (one page) or a list of pages (lists of lines)"""
    if isinstance(spec, list) and spec and all(isinstance(x, str) for x in spec):
        return [spec]
    if isinstance(spec, list) and spec and all(isinstance(pg, list) and all(isinstance(x, str) for x in pg) for pg in spec):
        return spec
    raise WindowError('window must be a list of text lines, a list of pages, "chamclock" or "savesettings"')


def text_window(spec, org, bank=0, nav=False):
    pages = pages_of(spec)
    descs = []
    for k, pg in enumerate(pages):
        try:
            descs.append(description(pg, nav, k, len(pages))[0])
        except WindowError as e:
            raise WindowError(('page %d: %s' % (k + 1, e)) if len(pages) > 1 else str(e))
    src = 'DESC = $%04X\n* = $%04X\nentry:\n' % (DESC, org) + _copy_desc('d0', len(descs[0])) + '  jmp show\n'
    if len(pages) > MAX_PAGES:
        raise WindowError('%d pages, at most %d' % (len(pages), MAX_PAGES))
    src += tail(len(pages), bank, nav)
    for k in range(0 if nav else 1, len(pages)):
        src += 'page%d:\n' % k + _copy_desc('d%d' % k, len(descs[k]), 'p') + '  jmp $0168\n'
    for k, d in enumerate(descs):
        src += 'd%d:\n' % k + _bytes(d) + '\n'
    code = assemble(src)
    assert code[1]['ramr_end'] - code[1]['ramr'] <= 0x19F - 0x168
    return code[0][0][1]


CLOCK_LINES = ['Chameleon clock',
               'Time:   {time:8}',
               'Date:   {wday:3} {date:10}',
               'Desktop clock set from the RTC.',
               'Core ID: {core:3}     Turbo: {turbo:3}',
               'REU: {reu:3} (size code {size:1})   GeoRAM: {geo:3}',
               'Video: {video:4}']
NOCHAM_LINES = ['Chameleon clock',
                'No Chameleon found.',
                'This reads the Turbo Chameleon 64',
                'real-time clock (RTC) and sets the',
                'Desktop clock from it.']
WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', '---']

CLOCK = r"""
REGS = $0190            ; 7 RTC registers: sec, min, hour, day, weekday, month, year
CORE = $0197
TURBO = $0198
REUB = $0199
* = {ORG}
entry:
  lda #$2A              ; Chameleon config mode
  sta $D0FE
  lda $D0FE             ; $FF = no Chameleon
  cmp #$FF
  bne havecham
{COPY_NO}  jmp show
havecham:
  sta CORE
  lda $D0F3
  sta TURBO
  lda $D0F5
  sta REUB
  lda $D0F1
  pha
  jsr mmcon             ; MMC64 emulation with the RTC select bits, BIOS off, card not selected
  lda #$13              ; BIOS off, 250 kHz, RTC selected
  sta $DF11
  lda #$92              ; PCF2123: read from register 2 (seconds)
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
{COPY_YES}
  lda REGS+2            ; time hh:mm:ss
  and #$3F
  ldx #F_TIME
  jsr bcd2
  lda REGS+1
  and #$7F
  ldx #F_TIME+3
  jsr bcd2
  lda REGS
  and #$7F
  ldx #F_TIME+6
  jsr bcd2
  lda #$3A
  sta DESC+F_TIME+2
  sta DESC+F_TIME+5
  lda REGS+3            ; date dd.mm.20yy
  and #$3F
  ldx #F_DATE
  jsr bcd2
  lda REGS+5
  and #$1F
  ldx #F_DATE+3
  jsr bcd2
  lda #$32
  sta DESC+F_DATE+6
  lda #$30
  sta DESC+F_DATE+7
  lda REGS+6
  ldx #F_DATE+8
  jsr bcd2
  lda #$2E
  sta DESC+F_DATE+2
  sta DESC+F_DATE+5
  lda REGS+4            ; weekday
  and #$07
  sta $02
  asl
  adc $02
  tay
  ldx #$00
wd1:
  lda wdays,y
  sta DESC+F_WDAY,x
  iny
  inx
  cpx #$03
  bne wd1
  lda CORE              ; core ID, 3 digits
  ldx #F_CORE
  jsr dec3
  lda TURBO             ; turbo = $D0F3 bit 7
  ldx #F_TURBO
  jsr onoff
  lda REUB              ; REU = $D0F5 bit 7, size code bits 2-0, GeoRAM bit 6
  ldx #F_REU
  jsr onoff
  lda REUB
  and #$07
  ora #$30
  sta DESC+F_SIZE
  lda REUB
  asl
  ldx #F_GEO
  jsr onoff
  ldx #$03              ; video: PAL has raster lines 256-311, NTSC only 256-261/262; any line >= 288 seen = PAL.
vw1:                    ; ($02A6 is not used: the KERNAL's reset check often says NTSC when the Chameleon turbo is on)
  lda $D011
  bpl vw1
vw2:
  lda $D012
  cmp #$20
  bcc vw3
  ldx #$07
vw3:
  lda $D011
  bmi vw2
vn:
  ldy #$03
vd1:
  lda vtext,x
  sta DESC+F_VIDEO,y
  dex
  dey
  bpl vd1
  lda REGS              ; set the CIA 1 time of day (the Desktop clock) if the time is valid
  and #$7F
  cmp #$60
  bcs nos
  lda REGS+1
  and #$7F
  cmp #$60
  bcs nos
  lda REGS+2
  and #$3F
  cmp #$24
  bcs nos
  cmp #$12              ; 24-hour BCD -> CIA format (12 AM is written as $92, 12 PM as $12, like FC3 does)
  bcc am
  beq noon
  sed
  sec
  sbc #$12
  cld
  ora #$80
  bne hset
noon:
  lda #$12
  bne hset
am:
  cmp #$00
  bne hset
  lda #$92
hset:
  tay
  lda $DC0F
  pha
  and #$7F              ; write the clock, not the alarm
  sta $DC0F
  sty $DC0B             ; hours first (stops the clock) ...
  lda REGS+1
  and #$7F
  sta $DC0A
  lda REGS
  and #$7F
  sta $DC09
  lda #$00
  sta $DC08             ; ... tenths last (starts it)
  pla
  sta $DC0F
nos:
  jmp show
bcd2:                   ; A = BCD -> two digits at DESC+x
  pha
  lsr
  lsr
  lsr
  lsr
  ora #$30
  sta DESC,x
  pla
  and #$0F
  ora #$30
  sta DESC+1,x
  rts
dec3:                   ; A = 0-255 -> three digits at DESC+x
  ldy #$2F
  sec
d31:
  iny
  sbc #100
  bcs d31
  adc #100
  pha
  tya
  sta DESC,x
  pla
  ldy #$2F
  sec
d32:
  iny
  sbc #10
  bcs d32
  adc #$3A
  sta DESC+2,x
  tya
  sta DESC+1,x
  rts
onoff:                  ; A bit 7 -> "on " / "off" at DESC+x
  ldy #$00
  asl
  bcc oo1
  ldy #$03
oo1:
  lda ootext,y
  sta DESC,x
  lda ootext+1,y
  sta DESC+1,x
  lda ootext+2,y
  sta DESC+2,x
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


def clock_window(org, bank=0, nav=False):
    dy, fy = description(CLOCK_LINES, nav)
    dn, _ = description(NOCHAM_LINES, nav)
    eq = ''.join('F_%s = $%02X\n' % (k.upper(), v) for k, v in fy.items())
    if max(fy.values()) + 10 > 255:
        raise WindowError('clock window fields beyond 255 bytes')
    from .patches import MMCON_STACK          # MMC64 on from a stub on the stack (its BIOS outranks the FC3 ROM)
    src = ('DESC = $%04X\n' % DESC + eq + (CLOCK + MMCON_STACK).replace('{ORG}', '$%04X' % org)
           .replace('{COPY_NO}', _copy_desc('dno', len(dn))).replace('{COPY_YES}', _copy_desc('dyes', len(dy)))
           + tail(1, bank, nav) + 'dyes:\n' + _bytes(dy) + '\ndno:\n' + _bytes(dn) + '\nwdays:\n'
           + _bytes(b''.join(mixed(w) for w in WEEKDAYS)) + '\nootext:\n' + _bytes(mixed('offon '))
           + '\nvtext:\n' + _bytes(mixed('NTSCPAL ')) + '\n')
    return assemble(src)[0][0][1]


# ---- "savesettings": SYSTEM > SAVE SETTINGS (Turbo Chameleon 64). The Desktop starts with defaults from its own
# ROM: Preferences $C017-$C01D from bank 1 $8DF7-$8DFD (copy loop at $8D83), $C01E / $C01F from the immediates at
# bank 1 $8D18 / $8D1D, and the clock module's block $C200 from bank 2 $87B6 (24-hour flag $C200, alarm $C205-$C208).
# The cartridge's ROM image lives in the Chameleon's SDRAM (MMU slot $13, e.g. $00A00000) and can be written there:
# this code maps C64 $C000-$CFFF (MMU slot $0C) onto the first 4 KB of bank 1, then of bank 2, writes the current
# values over those defaults and maps $C000 back. Every later Desktop start uses them; an F4 ROM save in the
# Chameleon menu keeps them after power-off. $C01B (the input port) is left out: the mouse detection sets it.
# Interrupts are off (the launcher), and the values are copied to page 1 first: $C000-$CFFF is SDRAM while mapped.
SAVE_ITEMS = [(0xC017, 1, 0x8DF7), (0xC018, 1, 0x8DF8), (0xC019, 1, 0x8DF9), (0xC01A, 1, 0x8DFA),
              (0xC01C, 1, 0x8DFC), (0xC01D, 1, 0x8DFD), (0xC01E, 1, 0x8D18), (0xC01F, 1, 0x8D1D),
              (0xC200, 2, 0x87B6), (0xC205, 2, 0x87BB), (0xC206, 2, 0x87BC), (0xC207, 2, 0x87BD), (0xC208, 2, 0x87BE)]
SAVE_LINES = ['Settings saved',
              'Preferences, 24-hour clock and alarm',
              'time are now the Desktop\'s defaults,',
              'in the cartridge memory until power-',
              'off. To keep them: Chameleon menu,',
              'F4 (save the cartridge ROM) as',
              'CHAM64/SLOT3.ROM.']
NOSAVE_LINES = ['Settings not saved',
                'This needs a Turbo Chameleon 64: it',
                'writes the Preferences and the clock',
                'settings into the cartridge memory.']
SAVESET = r"""
VALS = $0190            ; the values, then the slot $13 / $0C addresses
ROMA = $01A0
OLDC = $01A4
CFGA = $01A8
* = {ORG}
entry:
  cld                   ; (the importer tells this window from the clock window by this byte)
  lda #$2A              ; Chameleon config mode
  sta $D0FE
  lda $D0FE             ; $FF = no Chameleon
  cmp #$FF
  bne havecham
{COPY_NO}  jmp show
havecham:
{GATHER}  lda $D0FA             ; MMU registers on
  sta CFGA
  ora #$02
  sta $D0FA
  lda #$13              ; cartridge ROM in SDRAM
  sta $D0AF
  ldx #$03
s1:
  lda $D0A0,x
  sta ROMA,x
  dex
  bpl s1
  lda #$0C              ; slot $0C (C64 $C000) as it is now
  sta $D0AF
  ldx #$03
s2:
  lda $D0A0,x
  sta OLDC,x
  dex
  bpl s2
  ldy #$40              ; bank 1, first 4 KB: ROM + $4000
  jsr map
{PUT1}  ldy #$80              ; bank 2, first 4 KB: ROM + $8000
  jsr map
{PUT2}  lda #$0C              ; slot $0C back
  sta $D0AF
  ldx #$03
s3:
  lda OLDC,x
  sta $D0A0,x
  dex
  bpl s3
  lda CFGA
  sta $D0FA
  lda #$FF              ; config mode off
  sta $D0FE
{COPY_YES}  jmp show
map:                    ; slot $0C -> ROM + Y * $100 (Y = $40: bank 1, $80: bank 2)
  lda #$0C
  sta $D0AF
  lda ROMA
  sta $D0A0
  tya
  clc
  adc ROMA+1
  sta $D0A1
  lda ROMA+2
  adc #$00
  sta $D0A2
  lda ROMA+3
  adc #$00
  sta $D0A3
  rts
"""


def savesettings_window(org, bank=0, nav=False):
    dy, _ = description(SAVE_LINES, nav)
    dn, _ = description(NOSAVE_LINES, nav)
    gather = ''.join('  lda $%04X\n  sta VALS+%d\n' % (a, k) for k, (a, b, r) in enumerate(SAVE_ITEMS))
    put = {1: '', 2: ''}
    for k, (a, b, r) in enumerate(SAVE_ITEMS):
        put[b] += '  lda VALS+%d\n  sta $%04X\n' % (k, 0xC000 + (r - 0x8000))
    src = ('DESC = $%04X\n' % DESC + SAVESET.replace('{ORG}', '$%04X' % org).replace('{GATHER}', gather)
           .replace('{PUT1}', put[1]).replace('{PUT2}', put[2])
           .replace('{COPY_NO}', _copy_desc('dno', len(dn))).replace('{COPY_YES}', _copy_desc('dyes', len(dy)))
           + tail(1, bank, nav) + 'dyes:\n' + _bytes(dy) + '\ndno:\n' + _bytes(dn) + '\n')
    return assemble(src)[0][0][1]


def window_code(spec, org, bank=0, nav=False):
    """spec: a list of lines or of pages (text window), 'chamclock' or 'savesettings'; nav: close box and arrows
    (patch winnav)"""
    if spec == 'chamclock':
        return clock_window(org, bank, nav)
    if spec == 'savesettings':
        return savesettings_window(org, bank, nav)
    return text_window(spec, org, bank, nav)
