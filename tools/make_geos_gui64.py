"""Turn two cartridge images into PRG files the FC3+ builder can place as SYSTEM programs.

GEOS 2.1e (Ilker Ficicilar, 2016): a 16 KB normal cartridge (CRT type 0). Its start code at $8009 copies a packed
GEOS from $80C0-$B6FF to $0800 and $B800-$BFFF to $9000, then unpacks it. It also runs from RAM, so the PRG is the
16 KB ROM loaded at $8000 and started at $8009, with a small init patch (see geos()); the project adds POKE
$DFFF,$F0 to hide the FC3 first, so its REU check doesn't see FC3 ROM at $DF00.

GUI64 2.3 (WebFritzi, CC BY-NC 4.0): a Magic Desk cartridge (CRT type 19). Bank 0 inits the KERNAL and BASIC, copies
banks 1-4 to RAM $033C-$7033, switches the cartridge off and runs $077B with SP=$FB. While running, GUI64 maps banks
5, 6 and 7 back in ("LDA #n / STA $DE00", then JSR into $8000-$9FFF; $80 = off, 0 + JMP ($8000) = reboot).
Here: banks 5-7 become three 8 KB ROM parts the builder puts at $8000 of free FC3 banks ("rom8k"), and every
"STA $DE00" becomes "STA $DFFF" with FC3 values: bank n -> $60 | FC3 bank (8 KB mode, NMI line high; filled in by
the builder, "bankpatch"), $80 -> $70 (cartridge off), 0 -> $40 (FC3 bank 0: JMP ($8000) restarts the FC3).
Our tool copier sits at $0340 and the builder clears $0800-$0802 before a JMP start, so the PRG loads at $0803 and
carries $033C-$0802 behind the image; a small mover at the end copies that part down and starts GUI64.

gui64_v23_win_fc3basic.prg is the same with Start > BASIC sent to FC3 BASIC (see fc3basic_exit).

usage: python -I make_geos_gui64.py <geos21e-4108.crt> <GUI64v2.3.win.crt> <out dir>
"""
import json, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from fc3builder.asm6502 import assemble


def chips(path):
    d = open(path, 'rb').read()
    if d[:16] != b'C64 CARTRIDGE   ':
        raise SystemExit('%s: not a CRT file' % path)
    hl = struct.unpack('>I', d[16:20])[0]
    typ = struct.unpack('>H', d[22:24])[0]
    out, o = [], hl
    while o + 16 <= len(d) and d[o:o + 4] == b'CHIP':
        ln, _, bank, load, size = struct.unpack('>IHHHH', d[o + 4:o + 16])
        out.append((bank, load, d[o + 16:o + 16 + size]))
        o += ln
    return typ, out


def geos(path):
    typ, cs = chips(path)
    if typ != 0 or len(cs) != 1 or cs[0][1] != 0x8000 or len(cs[0][2]) != 0x4000:
        raise SystemExit('%s: expected a 16 KB normal cartridge' % path)
    rom = cs[0][2]
    if rom[4:9] != b'\xc3\xc2\xcd80' or rom[0:2] != b'\x09\x80':
        raise SystemExit('%s: no CBM80 start at $8009' % path)
    # Running from RAM with the FC3 hidden needs two changes, in a routine in the unused bytes at $80B0 that replaces
    # its "JSR IOINIT" at $801E (the tool stub ran IOINIT just before; $80B0 is below the BASIC ROM, $B7xx isn't):
    # - $01 = $36: its copy loops read $A000-$BFFF, which is ROMH on the cartridge but BASIC ROM here;
    # - zero page $02-$FF = 0: its unpacker uses $22/$23 and $33/$34 without setting them (power-on RAM on a cartridge).
    init = bytes([0xA9, 0x36, 0x85, 0x01,       # LDA #$36 / STA $01
                  0xA9, 0x00, 0xA2, 0x02,       # LDA #0 / LDX #2
                  0x95, 0x00, 0xE8, 0xD0, 0xFB,  # STA $00,X / INX / BNE
                  0x60])                         # RTS
    if rom[0xB0:0xB0 + len(init)] != bytes([0xFF]) * len(init) or rom[0x1E:0x21] != bytes([0x20, 0xA3, 0xFD]):
        raise SystemExit('%s: not the GEOS 2.1e ROM this script knows ($80B0 free, JSR $FDA3 at $801E)' % path)
    rom = rom[:0x1E] + bytes([0x20, 0xB0, 0x80]) + rom[0x21:0xB0] + init + rom[0xB0 + len(init):]
    # no CBM80 signature in the RAM copy: the tool start ($DFFF = $30) raises an NMI, and the KERNAL's NMI handler
    # would jump through $8002 into $8009 before the copier has finished setting up
    rom = rom[:4] + bytes([0]) + rom[5:]
    return bytes([0x00, 0x80]) + rom


LOW, TOP, ENTRY = 0x033C, 0x7034, 0x077B
SPLIT = 0x0803                          # the builder writes 0 to $0800-$0802 before a JMP start

MOVER = r"""
* = {AT}
  sei
  lda #$70              ; cartridge off, FC3 register stays on (GUI64 maps its ROM parts through it)
  sta $DFFF
  ldx #$00
m1:
  lda {SRC}+$000,x
  sta $033C,x
  lda {SRC}+$100,x
  sta $043C,x
  lda {SRC}+$200,x
  sta $053C,x
  lda {SRC}+$300,x
  sta $063C,x
  inx
  bne m1
  ldx #{REST}
m2:
  lda {SRC}+$3FF,x
  sta $073B,x
  dex
  bne m2
  lda #$7F              ; as the GUI64 cartridge: CIA and VIC interrupts off
  sta $DC0D
  sta $DD0D
  lda $DC0D
  lda $DD0D
  lda #$00
  sta $D01A
  sta $0283
  lda #$A0
  sta $0284
  lda #$1B
  sta $D011
  ldx #$FB
  txs
  jmp {ENTRY}
"""


# GUI64's start-up (its ROM bank 6, $82B6: "TXA / BNE SetGlobals / JSR GetWiC64Time / JMP TODInit") fills its
# Clock ($71 hours in CIA format with the PM bit, $72 minutes, $73 seconds; BCD) and TODInit writes it to the CIA 1
# time of day, which the taskbar shows. chamtime replaces the JSR: with a Chameleon it reads the PCF2123 RTC like
# our ROM's Desktop-start patch, otherwise it goes on to GetWiC64Time as before. It sits in the free end of bank 6
# and runs from the cartridge ROM, so the MMC64 is switched on from a stub on the stack (MMCON_STACK, as in the
# Chameleon clock window: with the MMC64 on, its BIOS outranks the cartridge until $DF11 bit 0 is set).
DISPATCH, WICTIME, CLOCK_ZP = 0x82B6, 0x8381, 0x71
CHAMTIME = r"""
* = {AT}
chamtime:
  lda #$2A              ; Chameleon config mode
  sta $D0FE
  lda $D0FE             ; $FF = no Chameleon
  cmp #$FF
  bne ct1
  jmp {WIC}             ; no Chameleon: GUI64's WiC64 clock, as before
ct1:
  php
  sei
  lda $D0F1
  pha
  jsr mmcon             ; MMC64 on with the RTC select bits, BIOS off (A, X changed)
  lda #$13              ; BIOS off, 250 kHz, RTC selected
  sta $DF11
  lda #$92              ; PCF2123: read from register 2 (seconds)
  jsr spi
  jsr spi0
  and #$7F
  sta {CK}+2            ; seconds
  jsr spi0
  and #$7F
  sta {CK}+1            ; minutes
  jsr spi0
  and #$3F              ; hours, 24-hour BCD -> TOD format as GUI64's SetTOD: 0 -> $92, 1-12, 13-23 -> 1-11 + PM
  bne ct2
  lda #$92
  bne ct3
ct2:
  cmp #$13
  bcc ct3
  sed
  sbc #$12              ; carry is set
  cld
  ora #$80
ct3:
  sta {CK}
  lda #$03              ; deselect the RTC
  sta $DF11
  pla
  sta $D0F1             ; MMC64 / clock-port setting back
  lda #$FF              ; config mode off
  sta $D0FE
  lda {CK}+1            ; not a valid time (RTC never set): 00:00 as without a clock
  cmp #$60
  bcs ctbad
  lda {CK}+2
  cmp #$60
  bcc ctok
ctbad:
  lda #$00
  sta {CK}
  sta {CK}+1
  sta {CK}+2
ctok:
  plp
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


def chamtime_patch(rom6):
    """bank 6 with chamtime in its free end and the start-up's JSR GetWiC64Time pointing at it"""
    from fc3builder.patches import MMCON_STACK
    d = DISPATCH - 0x8000
    if rom6[d:d + 9] != bytes([0x8A, 0xD0, 0x06, 0x20, WICTIME & 0xFF, WICTIME >> 8, 0x4C, 0x27, 0x83]):
        raise SystemExit('GUI64 bank 6: start-up dispatch not at $%04X (another GUI64 version?)' % DISPATCH)
    at = 0x8000 + len(rom6.rstrip(b'\xff')) + 8
    segs = assemble((CHAMTIME + MMCON_STACK).replace('{AT}', '$%04X' % at).replace('{WIC}', '$%04X' % WICTIME)
                    .replace('{CK}', '$%02X' % CLOCK_ZP))[0]
    code = segs[0][1]
    if at + len(code) > 0xA000:
        raise SystemExit('GUI64 bank 6: no room for chamtime')
    r = bytearray(rom6)
    r[at - 0x8000:at - 0x8000 + len(code)] = code
    r[d + 4:d + 6] = bytes([at & 0xFF, at >> 8])
    return bytes(r), at


# Start menu > BASIC (2.3: $088F) ends "JSR / JSR / JSR / JMP ($A000)", BASIC's cold start with the cartridge off.
# The _fc3basic PRG sends it to FC3 BASIC instead: FC3's cold start with "screen on" and "RUN/STOP held" pushed, as
# the Chameleon's white button does (it goes on to the builder's fc3basic: blue screen, FC3 commands). The routine
# goes into the first run of 16+ zero bytes after an RTS (2.3: $04DD-$04FF, padding before the code at $0500). It
# also clears the buttons patch's environment marker ($DBE8), so white in that BASIC gives FC3 BASIC, not GUI64.
EXIT_FC3 = bytes([0x78,                         # SEI
                  0xA9, 0x00, 0x8D, 0xE8, 0xDB,   # LDA #0 / STA $DBE8   (no environment)
                  0xA9, 0x37, 0x85, 0x01,         # LDA #$37 / STA $01
                  0xA9, 0x1B, 0x48,               # LDA #$1B / PHA      ($D011: screen on)
                  0xA9, 0x7F, 0x48,               # LDA #$7F / PHA      ($DC01: RUN/STOP held)
                  0xA9, 0x40, 0x8D, 0xFF, 0xDF,   # LDA #$40 / STA $DFFF (FC3 bank 0)
                  0x4C, 0x57, 0x80])              # JMP $8057           (FC3 cold start after its two pushes)


def fc3basic_exit(image):
    """image ($033C-$7033): the Start menu's BASIC item -> FC3 BASIC; returns (image, exit address, routine address)"""
    m = list(re.finditer(rb'\x68\x68\x20..\x20..\x20..\x6C\x00\xA0', image, re.S))
    if len(m) != 1:
        raise SystemExit('GUI64: BASIC exit "PLA PLA JSR JSR JSR JMP ($A000)" found %d times (another version?)' % len(m))
    jmp = m[0].start() + 11
    g = 0
    while True:
        g = image.find(bytes(16), g + 1)
        if g < 0:
            raise SystemExit('GUI64: no free 16+ zero bytes after an RTS for the FC3 BASIC exit')
        if image[g - 1] == 0x60:
            break
    if image[g:g + len(EXIT_FC3)] != bytes(len(EXIT_FC3)):
        raise SystemExit('GUI64: the zero run at $%04X is too short' % (LOW + g))
    at = LOW + g
    r = bytearray(image)
    r[g:g + len(EXIT_FC3)] = EXIT_FC3
    r[jmp:jmp + 3] = bytes([0x4C, at & 0xFF, at >> 8])
    return bytes(r), LOW + jmp, at


def gui64(path, fc3exit=False):
    typ, cs = chips(path)
    if typ != 19:
        raise SystemExit('%s: expected a Magic Desk cartridge (type 19)' % path)
    banks = {b: data for b, load, data in cs}
    b0 = banks[0]
    # check the boot code we rely on: copy to $033C until $7034, then JMP $077B
    if b0[0x59:0x5B] != b'\xa9\x00' or b0[0x61:0x63] != b'\xa9\x3c' or b0[0x65:0x67] != b'\xa9\x03' \
            or b0[0x7C:0x7E] != b'\xc9\x34' or b0[0x82:0x84] != b'\xc9\x70' or b0[0xAA:0xAD] != b'\x4c\x7b\x07':
        raise SystemExit('%s: boot code differs from GUI64 2.3 (copy $033C-$7033, JMP $077B)' % path)
    stream = b''.join(banks[b] for b in range(1, 8))
    image = bytearray(stream[:TOP - LOW])
    # bank switches: "LDA #n / STA $DE00" -> "LDA #fc3 / STA $DFFF"
    md = {5: 0, 6: 1, 7: 2}
    patches = []                                    # (address in RAM, rom8k index) for the builder
    i = 0
    while True:
        i = image.find(bytes([0x8D, 0x00, 0xDE]), i)
        if i < 0:
            break
        if image[i - 2] != 0xA9:
            raise SystemExit('$%04X: STA $DE00 without LDA #n in front' % (LOW + i))
        n = image[i - 1]
        if n in md:
            patches.append((LOW + i - 1, md[n]))
            image[i - 1] = 0x60
        elif n == 0x80:
            image[i - 1] = 0x70
        elif n == 0x00:
            image[i - 1] = 0x40
        else:
            raise SystemExit('$%04X: unexpected bank value $%02X' % (LOW + i, n))
        image[i + 1:i + 3] = bytes([0xFF, 0xDF])
        i += 3
    image = bytes(image)
    if fc3exit:
        image, ja, ra = fc3basic_exit(image)
        print('BASIC exit: JMP ($A000) at $%04X -> FC3 BASIC routine at $%04X' % (ja, ra))
    low = image[:SPLIT - LOW]                       # $033C-$0802, 1223 bytes
    assert len(low) == 0x4C7
    src = TOP
    mover_at = src + len(low)
    segs = assemble(MOVER.replace('{AT}', '$%04X' % mover_at).replace('{SRC}', '$%04X' % src)
                    .replace('{REST}', '$%02X' % (len(low) - 0x400)).replace('{ENTRY}', '$%04X' % ENTRY))[0]
    code = b''.join(bytes(s[1]) for s in segs) if isinstance(segs, list) else bytes(segs)
    body = image[SPLIT - LOW:] + low + code
    # where each patched byte sits once the PRG is loaded ($033C-$0802 ride at $7034 until the mover runs)
    where = [(a if a >= SPLIT else TOP + a - LOW, k) for a, k in patches]
    rom6, ct = chamtime_patch(banks[6])
    print('chamtime (Chameleon RTC -> GUI64 clock) in bank 6 at $%04X' % ct)
    roms = [banks[5], rom6, banks[7]]
    return bytes([SPLIT & 0xFF, SPLIT >> 8]) + body, mover_at, where, roms


if __name__ == '__main__':
    g, u, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    p = geos(g)
    open(os.path.join(out, 'geos21e_4108.prg'), 'wb').write(p)
    print('geos21e_4108.prg  $8000-$%04X  start $8009' % (0x8000 + len(p) - 3))
    p, mv, where, roms = gui64(u)
    open(os.path.join(out, 'gui64_v23_win.prg'), 'wb').write(p)
    pf = gui64(u, fc3exit=True)[0]                  # the same, with Start > BASIC going to FC3 BASIC
    open(os.path.join(out, 'gui64_v23_win_fc3basic.prg'), 'wb').write(pf)
    print('gui64_v23_win_fc3basic.prg (Start > BASIC -> FC3 BASIC)')
    for k, r in enumerate(roms):
        open(os.path.join(out, 'gui64_v23_win_rom%d.bin' % (k + 5)), 'wb').write(r)
    print('gui64_v23_win.prg $%04X-$%04X  start $%04X (mover)' % (SPLIT, SPLIT + len(p) - 3, mv))
    print('rom8k: gui64_v23_win_rom5.bin, _rom6.bin, _rom7.bin')
    print('bankpatch:', json.dumps([[a, k] for a, k in where]))
