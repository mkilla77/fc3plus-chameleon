"""Multi Floppy Commander with Turbo (MFCWT, retrochicken64, gitlab.com/retro3872809/commodore-64/mfcwt) as a
program the FC3+ builder can place, from its original 64 KB Magic Desk cartridge (CRT type 19). The CRT is not
changed; everything is done on a copy.

MFCWT runs from its 8 ROM banks (8 KB each at $8000) and switches between them from inside the ROM code with
"LDA #n / STA $DE00": the next instruction then comes from the other bank at the next address. Here:
- the 8 banks become 8 ROM parts ("rom8k", each filling $8000-$9FFF of a free FC3 Tools bank);
- every "STA $DE00" becomes "STA $DFFF". "LDA #n" for a bank n gets the FC3 value of that part, $60 | FC3 bank
  (8 KB mode, NMI line released), filled in by the builder ("rompatch": [part, address, target part]);
  "LDA #$80" (cartridge off) becomes $70 (FC3 off, NMI line released, as FC3 BASIC switches it off);
- the up-arrow exit (2026: bank 0 $8EDF, copies "cartridge off / JMP $FCE2" to $033C) copies our routine from
  bank 0's free end instead: Chameleon turbo back as it was, the white-button marker cleared, FC3's cold start with
  "RUN/STOP held" (FC3 BASIC, as the white button does);
- a small start program (mfcwt_start.prg, $0810): saves the Chameleon turbo setting in colour RAM ($DBF1 =
  $D0F3 bits 7-4, $DBF2 = $9 while saved), switches turbo, button mode and $D030 mirror off (MFCWT's turbo
  loader / copier is timed for 1 MHz), maps part 0 and starts MFCWT through its cold start vector ($8000).
  Programs started from MFCWT run at 1 MHz too; its up-arrow exit puts the turbo back;
- copying with turbo on both drives fails on the Chameleon (TARGET WRITE ERROR): with turbo on both drives the
  copy now reads with turbo and writes at normal speed (fast read alone and fast write alone work there).

usage: python -I make_mfcwt.py <main.crt> <out dir> [<project label>]
   writes mfcwt_rom0.bin ... mfcwt_rom7.bin, mfcwt_start.prg and mfcwt_tool.json (the project entry)
"""
import json, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from fc3builder.asm6502 import assemble

START_AT = 0x0810
START = r"""
* = $0810
  sei
  lda #$2A              ; Chameleon config mode
  sta $D0FE
  lda $D0FE             ; $FF = no Chameleon
  cmp #$FF
  beq st2
  lda $DBF2             ; turbo saved already (white button restart)? keep that value
  and #$0F
  cmp #$09
  beq st1
  lda $D0F3
  lsr
  lsr
  lsr
  lsr
  sta $DBF1
  lda #$09
  sta $DBF2
st1:
  lda $D0F3             ; turbo, button mode, $D030 mirror off: 1 MHz
  and #$1F
  sta $D0F3
  lda #$FF
  sta $D0FE
st2:
  lda #$60              ; part 0 (bankpatch)
part0:
  sta $DFFF
  jmp ($8000)           ; MFCWT's cold start
"""
EXIT = r"""
* = $033C
  sei
  lda #$37
  sta $01
  lda #$2A              ; Chameleon turbo back, if the start program saved it
  sta $D0FE
  lda $DBF2
  and #$0F
  cmp #$09
  bne ex1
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
ex1:
  lda #$FF
  sta $D0FE
  lda #$00              ; no environment: the white button then gives FC3 BASIC
  sta $DBE8
  lda #$1B              ; FC3's cold start with "screen on" and "RUN/STOP held" -> FC3 BASIC
  pha
  lda #$7F
  pha
  lda #$40
  sta $DFFF
  jmp $8057
"""


def chips(path):
    d = open(path, 'rb').read()
    if d[:16] != b'C64 CARTRIDGE   ':
        raise SystemExit('%s: not a CRT file' % path)
    hl = struct.unpack('>I', d[16:20])[0]
    typ = struct.unpack('>H', d[22:24])[0]
    out, o = {}, hl
    while o + 16 <= len(d) and d[o:o + 4] == b'CHIP':
        ln, _, bank, load, size = struct.unpack('>IHHHH', d[o + 4:o + 16])
        out[bank] = (load, d[o + 16:o + 16 + size])
        o += ln
    return typ, out


def convert(path):
    typ, cs = chips(path)
    if typ != 19 or sorted(cs) != list(range(8)) or any(l != 0x8000 or len(b) != 0x2000 for l, b in cs.values()):
        raise SystemExit('%s: expected a 64 KB Magic Desk cartridge (8 banks of 8 KB at $8000)' % path)
    parts = [bytearray(cs[b][1]) for b in range(8)]
    rompatch, n_off = [], 0
    for k, p in enumerate(parts):
        i = 0
        while True:
            i = p.find(b'\x8D\x00\xDE', i)
            if i < 0:
                break
            if p[i - 2] != 0xA9:
                raise SystemExit('part %d $%04X: STA $DE00 without LDA #n in front' % (k, 0x8000 + i))
            n = p[i - 1]
            if n < 8:
                rompatch.append([k, 0x8000 + i - 1, n])
                p[i - 1] = 0x60
            elif n == 0x80:
                p[i - 1] = 0x70
                n_off += 1
            else:
                raise SystemExit('part %d $%04X: unexpected bank value $%02X' % (k, 0x8000 + i, n))
            p[i + 1:i + 3] = b'\xFF\xDF'
            i += 3
        for m in re.finditer(rb'[\x8E\x8C\x9D\x99][\x00-\xFF]\xDE', bytes(p)):
            if m.group()[1] == 0:
                raise SystemExit('part %d $%04X: another kind of $DE00 write' % (k, 0x8000 + m.start()))
    # the up-arrow exit: "LDX #n / LDA src,X / STA $033C,X / DEX / BPL / JMP $033C" copying a routine that switches
    # the cartridge off and resets ("LDA #$80 / STA $DE00 ... JMP $FCE2"; already converted above)
    p0 = parts[0]
    hits = [m.start() for m in re.finditer(rb'\xA2.\xBD..\x9D\x3C\x03\xCA\x10\xF7\x4C\x3C\x03', bytes(p0), re.S)]
    good = []
    for h in hits:
        src = (p0[h + 3] | p0[h + 4] << 8) - 0x8000
        body = bytes(p0[src:src + p0[h + 1] + 1])
        if b'\xA9\x70\x8D\xFF\xDF' in body and b'\x4C\xE2\xFC' in body:
            good.append(h)
    if len(good) != 1:
        raise SystemExit('MFCWT: up-arrow exit routine found %d times (another version?)' % len(good))
    h = good[0]
    ex = assemble(EXIT)[0][0][1]
    tail = len(p0) - len(p0.rstrip(b'\xff'))
    at = len(p0) - tail + 1                         # one $FF left in front
    if tail < len(ex) + 1 or len(ex) > 128:
        raise SystemExit('MFCWT: no room for the exit routine in bank 0 (%d free bytes)' % tail)
    p0[at:at + len(ex)] = ex
    p0[h + 1] = len(ex) - 1
    p0[h + 3:h + 5] = bytes([(0x8000 + at) & 0xFF, (0x8000 + at) >> 8])
    print('up-arrow exit: copy loop at $%04X now copies %d bytes from $%04X (FC3 BASIC, turbo back)'
          % (0x8000 + h, len(ex), 0x8000 + at))
    # "call a routine in bank Y" (2026: bank 0 $9037): copies "LDA #n / STA $DE00 / JSR x / LDA #0 / STA $DE00 /
    # RTS" to $033C, then "TYA / STA $033D" puts the raw bank number into its LDA. That becomes "JSR banky / NOP";
    # banky (behind the exit routine) does "LDA table,Y / STA $033D / RTS", the table holding each part's FC3 value
    # (rompatch entries, filled in by the builder)
    m = [x.start() for x in re.finditer(rb'\x98\x8D\x3D\x03\x68\x8D\x43\x03\x68\x8D\x42\x03\x4C\x3C\x03', bytes(p0))]
    if len(m) != 1:
        raise SystemExit('MFCWT: "TYA / STA $033D" bank call found %d times (another version?)' % len(m))
    hy = at + len(ex) + 1                           # helper: 7 bytes, then the 8-byte table
    tab = hy + 7
    if tab + 8 > len(p0) or p0[hy:tab + 8] != b'\xff' * (tab + 8 - hy):
        raise SystemExit('MFCWT: no room for the bank-Y helper in bank 0')
    p0[hy:hy + 7] = bytes([0xB9, (0x8000 + tab) & 0xFF, (0x8000 + tab) >> 8, 0x8D, 0x3D, 0x03, 0x60])
    for k in range(8):
        p0[tab + k] = 0x60
        rompatch.append([0, 0x8000 + tab + k, k])
    p0[m[0]:m[0] + 4] = bytes([0x20, (0x8000 + hy) & 0xFF, (0x8000 + hy) >> 8, 0xEA])
    print('bank call "TYA / STA $033D" at $%04X -> JSR $%04X (table at $%04X)' % (0x8000 + m[0], 0x8000 + hy,
                                                                             0x8000 + tab))
    # copying with turbo on both drives fails on the Chameleon ("TARGET WRITE ERROR", in Turbo 2 and in the original
    # turbo copy mode; fast read alone and fast write alone work). Before a copy MFCWT sets the target up for turbo
    # writing (2026: part 1 $925B) only when "LDA $8DF9,X / AND $0815" (turbo on for that drive) is not zero. The AND
    # becomes "JSR bothturbo": the same AND, then "no" when the source already reads with turbo ($0936 = 1, set
    # before). So with turbo on both drives: fast read, normal write.
    p1 = parts[1]
    m = [x.start() for x in re.finditer(rb'\xA9\x00\x8D\x39\x09\x8D\x3A\x09\x8D\x3B\x09\xAE\x15\x09\xBD\xF9\x8D'
                                        rb'\x2D\x15\x08\xD0\x03\x4C', bytes(p1))]
    if len(m) != 1:
        raise SystemExit('MFCWT: target turbo setup found %d times (another version?)' % len(m))
    tail = len(p1) - len(p1.rstrip(b'\xff'))
    bt = len(p1) - tail + 1
    both = bytes([0x2D, 0x15, 0x08,                 # and $0815     turbo on for the target drive?
                  0xF0, 0x05,                       # beq out       no: normal write
                  0xAD, 0x36, 0x09,                 # lda $0936     source reads with turbo?
                  0x49, 0x01,                       # eor #$01      yes -> 0: normal write
                  0x60])                            # out: rts
    if tail < len(both) + 1:
        raise SystemExit('MFCWT: no room for the both-turbo patch in part 1')
    p1[bt:bt + len(both)] = both
    p1[m[0] + 17:m[0] + 20] = bytes([0x20, (0x8000 + bt) & 0xFF, (0x8000 + bt) >> 8])
    print('target turbo setup at $%04X: no turbo write while the source reads with turbo (JSR $%04X)'
          % (0x8000 + m[0], 0x8000 + bt))
    print('%d bank switches inside the ROM (rompatch), %d "cartridge off" -> $70' % (len(rompatch), n_off))
    segs, sym = assemble(START)
    start = bytes(segs[0][1])
    prg = bytes([START_AT & 0xFF, START_AT >> 8]) + start
    bankpatch = [[sym['part0'] - 2 + 1, 0]]          # the "LDA #$60" operand in front of "STA $DFFF"
    return [bytes(p) for p in parts], prg, bankpatch, rompatch


def write(crt, out, label='FLOPPY COMMANDER', log=print):
    """convert 'crt' into the folder 'out' (ROM parts, start program, mfcwt_tool.json); -> the project entry, its
    paths relative to the projects folder"""
    os.makedirs(out, exist_ok=True)
    import builtins
    old_print, builtins.print = builtins.print, (lambda *a, **k: log(' '.join(str(x) for x in a)))
    try:
        parts, prg, bankpatch, rompatch = convert(crt)
    finally:
        builtins.print = old_print
    names = []
    for k, p in enumerate(parts):
        n = 'mfcwt_rom%d.bin' % k
        open(os.path.join(out, n), 'wb').write(p)
        names.append(n)
    open(os.path.join(out, 'mfcwt_start.prg'), 'wb').write(prg)
    rel = os.path.join('..', 'payloads', os.path.basename(os.path.normpath(out)))
    tool = {'label': label, 'prg': os.path.join(rel, 'mfcwt_start.prg'), 'start': 'jmp',
            'rom8k': [os.path.join(rel, n) for n in names], 'bankpatch': bankpatch, 'rompatch': rompatch}
    open(os.path.join(out, 'mfcwt_tool.json'), 'w').write(json.dumps(tool, indent=1) + '\n')
    log('mfcwt_start.prg $%04X-$%04X, 8 ROM parts, mfcwt_tool.json' % (START_AT, START_AT + len(prg) - 3))
    return tool


if __name__ == '__main__':
    crt, out = sys.argv[1:3]
    write(crt, out, sys.argv[3] if len(sys.argv) > 3 else 'FLOPPY COMMANDER')
