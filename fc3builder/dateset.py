"""Patch dateset (needs date): a Date panel in CLOCK > SETTINGS, between Time and Alarm.

The settings window (bank 2 clock module, opened by `$8198` with Desktop function `$30`) is described in RAM at `$C217`
(copied from bank 2 `$87B6` at Desktop start): window x, y, w, h, title, and a chain of gadget records:
  16 bytes: next, x, y, w, h, data, type, 0, 0, handler, icon (dx, dy, graphic), 0     (buttons: $11 arrow, $15 text)
  18 bytes: ... type $63/$61 (a field part; bit 1 = selected), draw callback at +9, group list at +16
The Date panel adds 6 gadget records (USE, up, down, day, month, year), their text and small handler stubs in free RAM
at $CE80 (untouched by the Desktop and its modules), installed at Desktop start (the clock module's template copy
calls `$9D95`) and checked again on every clock redraw. The panel logic runs in a Tools bank (the date code's bank);
Desktop calls go through `dcall` in RAM, which maps bank 2 for the call and the Tools bank back (interrupts off).
USE writes the date to the colour-RAM store (menu bar date) and to the Chameleon's PCF2123; Time > USE also writes
the time to the PCF2123.
"""
from .asm6502 import assemble

PANEL_RAM = 0xCE80
P = 79                  # the Date panel's x in the window
DELTA = 89              # the Alarm panel moves right by this much
D = P + 6               # day field x (month D+15, year D+30)
FY = 0x20               # field y
WIN_X, WIN_W = 38, 155 + DELTA
A = 79 + DELTA          # the Alarm panel's x
# panel labels (function $19 font: A-Z $61-$7A, a-z $41-$5A): Time, Date, Alarm
LABELS = [(3 + 5, [0x74, 0x49, 0x4D, 0x45]), (P + 5, [0x64, 0x41, 0x54, 0x45]), (A + 5, [0x61, 0x4C, 0x41, 0x52, 0x4D])]

RAM_SRC = r"""
* = $CE80
rec_use:                ; USE button (shares the "USE" text and button type with Time / Alarm)
  .byte <rec_up, >rec_up, {PX68}, $11, $0F, $06, $14, $C3, $15, $00, $00, <h_use, >h_use, $00, $00, $00
rec_up:
  .byte <rec_down, >rec_down, {PX70}, $1D, $0A, $05, $00, $00, $11, $00, $00, <h_up, >h_up, $23, $C3, $00
rec_down:
  .byte <rec_day, >rec_day, {PX70}, $24, $0A, $05, $00, $00, $11, $00, $00, <h_down, >h_down, $27, $C3, $00
rec_day:                ; field parts: day (selected first), month, year
  .byte <rec_mon, >rec_mon, {DX}, {FY}, $0C, $08, $00, $00, $63, $00, $00, $00, $00, $00, $00, $00, <group, >group
rec_mon:
  .byte <rec_year, >rec_year, {DX15}, {FY}, $0C, $08, $00, $00, $61, $00, $00, $00, $00, $00, $00, $00, <group, >group
rec_year:
  .byte $00, $00, {DX30}, {FY}, $18, $08, $00, $00, $61, $00, $00, $00, $00, $00, $00, $00, <group, >group
group:
  .byte <rec_day, >rec_day, <rec_mon, >rec_mon, <rec_year, >rec_year, $00, $00
dtext:                  ; 3 spare, "dd.mm.yyyy", 0 (function $19 font: digits $10-$19, '.' $2E, a-z $41-$5A, A-Z $61-$7A)
  .byte $01, $01, $01, $10, $18, $2E, $11, $12, $2E, $12, $10, $12, $16, $00
tramp:                  ; X = panel function: run it in the Tools bank (interrupts off), back to bank 2
  php
  sei
  lda #{BANK}
  sta $DFFF
  jsr {ENTRY}
  lda #$42
  sta $DFFF
  plp
  rts
dcall:                  ; A = Desktop function, X/Y = its arguments; called from the Tools bank
  sta dcfn+1
  lda #$42
  sta $DFFF
dcfn:
  lda #$00
  jsr $DE05
  sei
  pha
  lda #{BANK}
  sta $DFFF
  pla
  rts
h_open:                 ; CLOCK > SETTINGS: the original set-up, then fill in the date
  jsr $8485
  ldx #$00
  jmp tramp
h_up:
  ldx #$01
  jmp tramp
h_down:
  ldx #$02
  jmp tramp
h_use:
  ldx #$03
  jmp tramp
h_frames:               ; end of the frame drawing ($8480): the last frame, then the Date panel's frames
  lda #$06
  jsr $DE05
  ldx #$04
  jmp tramp
h_tuse:                 ; Time > USE: the original, then the Chameleon RTC
  jsr $83C1
  ldx #$05
  jmp tramp
tmp:
  .byte $00, $00, $00, $00, $00, $00, $00, $00
mark:
  .byte $44, {MARK2}
{NAV}"""

# patch winnav: hooks in FC3's window function $4A (bank 1), called by JSR from its wait loop; see windows.py
NAV_RAM = r"""
w_draw:                 ; bank 1 $B2D9 (wait loop): JSR $DE65 -> here. Our window: draw the close box once
  jsr w_ours
  bne wd9
  ldy #$1D              ; drawn flag (header 8 + record 16 + label 5)
  lda ($94),y
  bne wd9
  lda #$01
  sta ($94),y
  jsr w_box             ; like FC3's buttons ($4A at bank 1 $B228): clear the box area,
  jsr $8237
  jsr w_rec             ; the gadget (rounded frame, label),
  jsr $914A
  jsr w_box             ; the outer frame
  jsr $83A5
wd9:
  jmp $DE65
w_box:                  ; position x-3 / y-3 in the window ($91F2), X / Y = size w+7 / h+7
  ldx #{CX3}
  ldy #{CY3}
  jsr $91F2
  ldx #{CW7}
  ldy #{CH7}
  rts
w_hit:                  ; bank 1 $B2F6 (mouse pressed, left button missed or absent): the close box first
  jsr w_ours
  bne wh9
  jsr w_rec
  jsr $9117             ; gadget -> $9B, $C00F-$C013
  jsr $94B1             ; mouse inside? (C = 1)
  bcc wh9
  pla
  pla
  jmp $B30A             ; FC3's button path: highlight, release, return the record's byte $0F ($58)
wh9:
  ldy #$05              ; what the JSR replaced: the right button's text pointer
  lda ($94),y
  rts
w_ours:                 ; Z = 1: our window (header byte 7 = 0, byte 6 = $58, close record byte 0 = $C3)
  ldy #$07
  lda ($94),y
  bne wo9
  dey
  lda ($94),y
  cmp #$58
  bne wo9
  ldy #$08
  lda ($94),y
  cmp #$C3
wo9:
  rts
w_rec:                  ; X / Y = the close record (header + 8)
  lda $94
  clc
  adc #$08
  tax
  lda $95
  adc #$00
  tay
  rts
"""

CODE_SRC = r"""
CR = $DBF6
panel:                  ; X = function
  txa
  asl
  tay
  lda ptab+1,y
  pha
  lda ptab,y
  pha
  rts
ptab:
  .byte <p_open-1, >p_open-1, <p_up-1, >p_up-1, <p_down-1, >p_down-1
  .byte <p_use-1, >p_use-1, <p_frames-1, >p_frames-1, <p_tuse-1, >p_tuse-1
install:                ; the panel's RAM part, if it is not there (marker)
  lda {MARK}
  cmp #$44
  bne ins1
  lda {MARK}+1
  cmp #{MARK2}
  beq ins9
ins1:
{COPY}ins9:
  rts

p_open:                 ; today's date into the field (kept date, else the default), day selected
  jsr pvalid
  bcc po1
  lda #{DEFD}
  sta {TMP}
  lda #{DEFM}
  sta {TMP}+1
  lda #{DEFY}
  sta {TMP}+2
  jmp po2
po1:
  ldx #$02
  jsr pget
  sta {TMP}
  ldx #$04
  jsr pget
  sta {TMP}+1
  ldx #$06
  jsr pget
  sta {TMP}+2
po2:
  jsr puttext
  lda #$63
  sta {DAY}+8
  lda #$61
  sta {MON}+8
  sta {YEAR}+8
  rts

p_up:
  jsr gettext
  jsr which
  beq upday
  bmi upyear
  inc {TMP}+1           ; month
  lda {TMP}+1
  cmp #13
  bcc fix
  lda #$01
  sta {TMP}+1
  bne fix
upyear:
  inc {TMP}+2
  lda {TMP}+2
  cmp #100
  bcc fix
  lda #$00
  sta {TMP}+2
  beq fix
upday:
  inc {TMP}
  jsr mdays
  cmp {TMP}
  bcs fix
  lda #$01
  sta {TMP}
  bne fix
p_down:
  jsr gettext
  jsr which
  beq dnday
  bmi dnyear
  dec {TMP}+1
  bne fix
  lda #12
  sta {TMP}+1
  bne fix
dnyear:
  dec {TMP}+2
  bpl fix
  lda #99
  sta {TMP}+2
  bne fix
dnday:
  dec {TMP}
  bne fix
  jsr mdays
  sta {TMP}
fix:                    ; day within the month, then show it
  jsr mdays
  cmp {TMP}
  bcs fx1
  sta {TMP}
fx1:
  jsr puttext
  jmp redraw

which:                  ; Z = day selected, N = year, else month
  lda {DAY}+8
  and #$02
  bne whd
  lda {MON}+8
  and #$02
  bne whm
  lda #$FF
  rts
whd:
  lda #$00
  rts
whm:
  lda #$01
  rts

redraw:                 ; clear the field, draw the text, highlight the selected part
  ldx #{DX}
  ldy #{FY}
  lda #$25
  jsr {DCALL}
  ldx #56
  ldy #$09
  lda #$08
  jsr {DCALL}
  jsr dtextout
  jsr which
  beq rdd
  bmi rdy
  ldx #<{MON}
  ldy #>{MON}
  bne rdh
rdy:
  ldx #<{YEAR}
  ldy #>{YEAR}
  bne rdh
rdd:
  ldx #<{DAY}
  ldy #>{DAY}
rdh:
  lda #$22
  jsr {DCALL}
  lda #$38
  jmp {DCALL}

p_use:                  ; keep the date for the menu bar, write it to the Chameleon RTC
  jsr gettext
  lda {TMP}
  jsr bin2bcd
  ldx #$02
  jsr pput
  lda {TMP}+1
  jsr bin2bcd
  ldx #$04
  jsr pput
  lda {TMP}+2
  jsr bin2bcd
  ldx #$06
  jsr pput
  lda #$0A
  sta CR
  lda #$05
  sta CR+1
  lda #$FF              ; the menu bar clock redraws at once
  sta $C216
  jsr chamon
  bcs pu9
  lda #$15              ; PCF2123: write from register 5: day, weekday, month, year
  jsr spi
  lda {TMP}
  jsr bin2bcd
  jsr spi
  jsr weekday
  jsr spi
  lda {TMP}+1
  jsr bin2bcd
  jsr spi
  lda {TMP}+2
  jsr bin2bcd
  jsr spi
  jsr chamoff
pu9:
  rts

p_tuse:                 ; Time > USE set the CIA clock: the same time into the Chameleon RTC
  jsr chamon
  bcs pt9
  lda $DC0B             ; hours (BCD 1-12 + PM) -> 24-hour
  pha
  and #$1F
  sta {TMP}+5
  pla
  bpl pt1
  lda {TMP}+5
  cmp #$12
  beq pt2
  sed
  clc
  adc #$12
  cld
  sta {TMP}+5
  jmp pt2
pt1:
  lda {TMP}+5
  cmp #$12
  bne pt2
  lda #$00
  sta {TMP}+5
pt2:
  lda $DC0A
  sta {TMP}+6
  lda $DC09
  sta {TMP}+7
  lda $DC08             ; (unlatch)
  lda #$12              ; PCF2123: write from register 2: seconds, minutes, hours
  jsr spi
  lda {TMP}+7
  jsr spi
  lda {TMP}+6
  jsr spi
  lda {TMP}+5
  jsr spi
  jsr chamoff
pt9:
  rts

p_frames:               ; the Date panel's frames and its label
  ldx #{P}
  ldy #$0D
  lda #$25
  jsr {DCALL}
  ldx #86
  ldy #$20
  lda #$06
  jsr {DCALL}
  ldx #{P3}
  ldy #$1E
  lda #$25
  jsr {DCALL}
  ldx #62
  ldy #$0C
  lda #$06
  jsr {DCALL}
  ldx #{P68}
  ldy #$1B
  lda #$25
  jsr {DCALL}
  ldx #$0E
  ldy #$10
  lda #$06
  jsr {DCALL}
  ldy #$00
pf0:
  lda label,y           ; x of the next label ($FF = end)
  cmp #$FF
  beq pf2
  sty {TMP}+4
  tax
  lda #{LSTYLE}
  sta $A3
  ldy #{LY}
  lda #$25
  jsr {DCALL}
  ldy {TMP}+4
pf1:
  iny
  lda label,y
  beq pf3
  sty {TMP}+4
  tax
  lda #$19
  jsr {DCALL}
  ldy {TMP}+4
  jmp pf1
pf3:
  iny
  bne pf0
pf2:
dtextout:               ; the date text in the field (also when the window is drawn)
  lda #$01
  sta $A3
  ldx #{DX1}
  ldy #{FY1}
  lda #$25
  jsr {DCALL}
  ldy #$00
rt1:
  lda {DTEXT}+3,y
  beq rt2
  sty {TMP}+4
  tax
  lda #$19
  jsr {DCALL}
  ldy {TMP}+4
  iny
  bne rt1
rt2:
  rts
label:
  .byte {LABEL}, $FF

gettext:                ; dtext -> TMP day, month, year (binary)
  lda {DTEXT}+3
  ldx {DTEXT}+4
  jsr d2bin
  sta {TMP}
  lda {DTEXT}+6
  ldx {DTEXT}+7
  jsr d2bin
  sta {TMP}+1
  lda {DTEXT}+11
  ldx {DTEXT}+12
  jsr d2bin
  sta {TMP}+2
  rts
d2bin:                  ; A, X = digit codes -> A = 10 * A + X
  and #$0F
  sta {TMP}+3
  asl
  asl
  clc
  adc {TMP}+3
  asl
  sta {TMP}+3
  txa
  and #$0F
  clc
  adc {TMP}+3
  rts
puttext:                ; TMP -> dtext "dd.mm.20yy"
  lda {TMP}
  ldx #$03
  jsr putdig
  lda {TMP}+1
  ldx #$06
  jsr putdig
  lda #$12
  sta {DTEXT}+9
  lda #$10
  sta {DTEXT}+10
  lda {TMP}+2
  ldx #$0B
putdig:                 ; A = 0-99 -> two digit codes at dtext+x
  stx {TMP}+5           ; (bin2bcd uses X)
  jsr bin2bcd
  ldx {TMP}+5
  pha
  lsr
  lsr
  lsr
  lsr
  ora #$10
  sta {DTEXT},x
  pla
  and #$0F
  ora #$10
  sta {DTEXT}+1,x
  rts
mdays:                    ; A = days in the month TMP+1 of the year TMP+2
  ldx {TMP}+1
  lda dimt-1,x
  cpx #$02
  bne dm9
  lda {TMP}+2
  and #$03
  bne dm8
  lda #29
  rts
dm8:
  lda #28
dm9:
  rts
dimt:
  .byte 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31
weekday:                ; A = weekday 0-6 (Sunday = 0) of TMP (2000-2099)
  lda {TMP}+2
  lsr
  lsr
  clc
  adc {TMP}+2
  adc {TMP}
  ldx {TMP}+1
  adc mofs-1,x
  adc #$06
  cpx #$03
  bcs wd1
  tay
  lda {TMP}+2
  and #$03
  bne wd0
  dey
wd0:
  tya
wd1:
  sec
wd2:
  sbc #$07
  bcs wd2
  adc #$07
  rts
mofs:
  .byte 0, 3, 3, 6, 1, 4, 6, 2, 5, 0, 3, 5
pvalid:                 ; C clear = a valid date is kept
  lda CR
  and #$0F
  cmp #$0A
  bne pv9
  lda CR+1
  and #$0F
  cmp #$05
  bne pv9
  clc
  rts
pv9:
  sec
  rts
pget:                   ; CR+x, +x+1 (BCD digits) -> A binary
  lda CR,x
  and #$0F
  sta {TMP}+3
  asl
  asl
  clc
  adc {TMP}+3
  asl
  sta {TMP}+3
  lda CR+1,x
  and #$0F
  clc
  adc {TMP}+3
  rts
pput:                   ; A = BCD -> CR+x, +x+1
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
chamon:                 ; C clear = Chameleon found; RTC selected (config mode, MMC64 SPI)
  lda #$2A
  sta $D0FE
  lda $D0FE
  cmp #$FF
  bne co1
  sec
  rts
co1:
  lda $D0F1
  sta {TMP}+4
  jsr mmcon             ; MMC64 emulation with the RTC select bits, BIOS off (date code)
  lda #$13
  sta $DF11
  clc
  rts
chamoff:
  lda #$03
  sta $DF11
  lda {TMP}+4
  sta $D0F1
  lda #$FF
  sta $D0FE
  rts
"""


def ram_image(entry, bank, nav=False):
    from .windows import CLOSE_BOX
    cx, cy, cw, ch = CLOSE_BOX
    nav_ram = (NAV_RAM.replace('{CX3}', str(cx - 3)).replace('{CY3}', str(cy - 3)).replace('{CW7}', str(cw + 7))
               .replace('{CH7}', str(ch + 7)))
    src = (RAM_SRC.replace('{NAV}', nav_ram if nav else '').replace('{MARK2}', '$36' if nav else '$35').replace('{BANK}', '$%02X' % (0x40 | bank)).replace('{ENTRY}', '$%04X' % entry)
           .replace('{PX68}', str(P + 68)).replace('{PX70}', str(P + 70)).replace('{DX}', str(D))
           .replace('{DX15}', str(D + 15)).replace('{DX30}', str(D + 30)).replace('{FY}', str(FY)))
    segs, sym = assemble(src)
    return segs[0][1], sym


COPY1 = """  ldx #$00
ins2:
  lda rimg,x
  sta {RAM},x
  inx
  cpx #<rimgend-rimg
  bne ins2
"""
COPY2 = """  ldx #$00               ; more than 255 bytes: 256, then the rest
ins2:
  lda rimg,x
  sta {RAM},x
  inx
  bne ins2
ins3:
  lda rimg+$100,x
  sta {RAM}+$100,x
  inx
  cpx #<rimgend-rimg
  bne ins3
"""


def panel_source(ram_sym, defaults, nav=False, size=0):
    dd, mm, yy = defaults
    s = CODE_SRC.replace('{COPY}', COPY2 if size > 255 else COPY1).replace('{MARK2}', '$36' if nav else '$35')
    rep = {'{MARK}': ram_sym['mark'], '{RAM}': PANEL_RAM, '{TMP}': ram_sym['tmp'], '{DAY}': ram_sym['rec_day'],
           '{MON}': ram_sym['rec_mon'], '{YEAR}': ram_sym['rec_year'], '{DTEXT}': ram_sym['dtext'],
           '{DCALL}': ram_sym['dcall']}
    for k, v in rep.items():
        s = s.replace(k, '$%04X' % v)
    for k, v in {'{DX}': D, '{DX1}': D + 1, '{FY}': FY, '{FY1}': FY + 1, '{P}': P, '{P3}': P + 3, '{P5}': P + 5,
                 '{P68}': P + 68, '{LY}': 0x11, '{LSTYLE}': 1, '{DEFD}': dd, '{DEFM}': mm, '{DEFY}': yy}.items():
        s = s.replace(k, str(v))
    lab = ', '.join(', '.join(['$%02X' % x] + ['$%02X' % c for c in codes] + ['$00']) for x, codes in LABELS)
    return s.replace('{LABEL}', lab)


def nav_bytes(ram_sym):
    """patch winnav: the two JSRs in FC3's window function $4A (bank 1)"""
    a = lambda v: '%02X%02X' % (v & 0xFF, v >> 8)
    return [(1, 0xB2D9, '2065DE', '20' + a(ram_sym['w_draw'])),
            (1, 0xB2F6, 'A005B194', '20' + a(ram_sym['w_hit']) + 'EA')]


def template_bytes(ram_sym):
    """FC3 changes: (bank, addr, old hex, new hex)"""
    a = lambda v: '%02X%02X' % (v & 0xFF, v >> 8)
    # Alarm panel at A, laid out like Time and Date (was mirrored: USE and arrows on the left)
    alarm = [(0x8831, 0x54, A + 53), (0x8841, 0x54, A + 58), (0x8851, 0x54, A + 58),      # USE, up, down
             (0x8861, 0x66, A + 6), (0x8873, 0x75, A + 21), (0x8895, 0x83, A + 35)]       # hour, minute, am/pm
    out = [(2, 0x87CF, '99', '%02X' % WIN_X), (2, 0x87D1, '9B', '%02X' % WIN_W),        # window x, width
           (2, 0x8893, '0000', a(PANEL_RAM)),                                          # last gadget -> Date panel
           (2, 0x882A, 'C183', a(ram_sym['h_tuse']))]                                  # Time USE handler
    out += [(2, ad, '%02X' % v, '%02X' % n) for ad, v, n in alarm]
    out += [(2, 0x8280, '66', '%02X' % (A + 6)), (2, 0x857E, '67', '%02X' % (A + 7)),      # Alarm text
            (2, 0x842C, '4F', '%02X' % A), (2, 0x8462, '52', '%02X' % (A + 56)),            # Alarm frames
            (2, 0x8474, '63', '%02X' % (A + 3)),
            (2, 0x87E8, '1BC3', '0000'), (2, 0x883C, '1FC3', '0000'),          # no clock / bell pictures: labels
            (2, 0x8480, 'A9064C05DE', '4C' + a(ram_sym['h_frames']) + 'EAEA'),        # frames: + Date panel
            (2, 0x8198, '208584', '20' + a(ram_sym['h_open'])),                        # window opening
            (2, 0x8114, '20F7BF', '20959D'),                                           # Desktop start: install
            # Desktop start: the template copy, then the date code with the "install only" flag ($DBF3 = $C)
            (2, 0x9D95, 'EAEAEAEAEAEAEAEAEAEAEA', '20F7BFA90C8DF3DB4C' + a(0x9DBA + 12))]
    return out
