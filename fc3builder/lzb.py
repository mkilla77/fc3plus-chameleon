"""Bit-oriented LZ packer ("lzb") for C64 payloads, with a matching 6502 RAM-to-RAM depacker.

Packs about 10-20 % smaller than lz.py: Elias-gamma lengths, a "repeat the last offset" match and an optimal-cost parse.

Stream: control bits come from bit bytes (read MSB first, a new bit byte is taken from the stream when the old one is
used up); literal bytes and offset low bytes are taken from the same stream in between, in the order the decoder needs
them.  gamma(v), v >= 1:  for each bit of v below its top bit, high to low: 0 then the bit; then a 1.

  start      : literal run (no flag bit)
  literal    : gamma(n), then n bytes                     -> after it: 0 = repeat match, 1 = new match
  repeat     : gamma(len), copy len bytes from the last offset   -> after it: 0 = literal, 1 = new match
  new match  : gamma(hi+1), byte lo, gamma(len-1); offset = hi*256+lo+1, len >= 2   -> after it: as repeat
  end        : new match with gamma(hi+1) = 256
The first "last offset" is 1.  The depacker copies forward byte by byte, so overlapping matches work.
"""
import os, sys

MAXLEN = 0xFFFF
MAXOFF = 254 * 256 + 256          # hi <= 254 (hi+1 = 256 is the end marker)


def gbits(v):
    return 2 * (v.bit_length() - 1) + 1


class _Bits:
    def __init__(self):
        self.out = bytearray()
        self.pos = -1
        self.mask = 0

    def bit(self, b):
        if self.mask == 0:
            self.out.append(0)
            self.pos = len(self.out) - 1
            self.mask = 0x80
        if b:
            self.out[self.pos] |= self.mask
        self.mask >>= 1

    def gamma(self, v):
        assert v >= 1
        for k in range(v.bit_length() - 2, -1, -1):
            self.bit(0)
            self.bit((v >> k) & 1)
        self.bit(1)

    def byte(self, b):
        self.out.append(b)


def _matchlen(data, p, i, limit):
    """length of the match of data[i:] against data[p:] (p < i), up to limit (slice compares run in C)"""
    if data[p] != data[i]:
        return 0
    lo, hi = 1, 1
    while hi < limit and data[p:p + min(hi * 2, limit)] == data[i:i + min(hi * 2, limit)]:
        lo = hi = min(hi * 2, limit)
    if hi < limit:
        hi = min(hi * 2, limit)
        while lo + 1 < hi:                           # data[p:p+lo] matches, data[p:p+hi] does not
            mid = (lo + hi) // 2
            if data[p:p + mid] == data[i:i + mid]:
                lo = mid
            else:
                hi = mid
    return lo


def pack(data, chain=48):
    data = bytes(data)
    n = len(data)
    if n == 0:
        raise ValueError('nothing to pack')
    INF = float('inf')
    # state L = the last token was a literal run, M = the last token was a match
    Lc = [INF] * (n + 1); Lrun = [0] * (n + 1); Loff = [1] * (n + 1); Lfrom = [None] * (n + 1)
    Mc = [INF] * (n + 1); Moff = [1] * (n + 1); Mfrom = [None] * (n + 1)
    Lc[1], Lrun[1], Loff[1], Lfrom[1] = 9, 1, 1, ('start',)
    heads = {}

    def relax_m(j, cost, off, frm):
        if cost < Mc[j]:
            Mc[j], Moff[j], Mfrom[j] = cost, off, frm

    for i in range(n):
        key = data[i:i + 3]
        if i >= 1:
            # literal: extend the run in L, or start a run after a match
            if Lc[i] < INF:
                r = Lrun[i]
                c = Lc[i] + 8 + gbits(r + 1) - gbits(r)
                if c < Lc[i + 1]:
                    Lc[i + 1], Lrun[i + 1], Loff[i + 1], Lfrom[i + 1] = c, r + 1, Loff[i], ('ext', i)
            if Mc[i] < INF:
                c = Mc[i] + 10
                if c < Lc[i + 1]:
                    Lc[i + 1], Lrun[i + 1], Loff[i + 1], Lfrom[i + 1] = c, 1, Moff[i], ('lit', i)
            limit = min(MAXLEN, n - i)
            # repeat match (only after a literal run)
            if Lc[i] < INF:
                off = Loff[i]
                if off <= i:
                    ln = _matchlen(data, i - off, i, limit)
                    for k in range(1, ln + 1):
                        if k > 64 and k != ln:
                            continue
                        relax_m(i + k, Lc[i] + 1 + gbits(k), off, ('rep', i, off))
            # new matches
            base = min(Lc[i], Mc[i])
            if base < INF and len(key) == 3:
                best = 1
                for p in reversed(heads.get(key, ())[-chain:]):
                    off = i - p
                    if off > MAXOFF:
                        break
                    ln = _matchlen(data, p, i, limit)
                    if ln <= best:
                        continue
                    oc = base + 1 + gbits((off - 1) // 256 + 1) + 8
                    for k in range(best + 1, ln + 1):
                        if k > 64 and k != ln:
                            continue
                        relax_m(i + k, oc + gbits(k - 1), off, ('new', i, off))
                    best = ln
                    if ln == limit:
                        break
            # two-byte matches at short offsets (not in the 3-byte chains)
            if base < INF and i + 2 <= n:
                for off in range(1, min(i, 256) + 1):
                    if data[i - off] == data[i] and data[i - off + 1] == data[i + 1]:
                        if i + 2 < n and i - off + 2 < i + 2 and data[i - off + 2] == data[i + 2]:
                            continue                 # a 3-byte match: the chain covers it
                        relax_m(i + 2, base + 1 + gbits(1) + 8 + gbits(1), off, ('new', i, off))
                        break
        if len(key) == 3:
            heads.setdefault(key, []).append(i)

    # walk back
    toks = []
    j, st = n, ('L' if Lc[n] <= Mc[n] else 'M')
    while j > 0:
        if st == 'L':
            frm = Lfrom[j]
            if frm[0] == 'start':
                toks.append(('lit', 0, j)); j = 0
            elif frm[0] == 'ext':
                # a run: walk to its start
                k = j
                while Lfrom[k][0] == 'ext':
                    k = Lfrom[k][1]
                frm = Lfrom[k]
                start = k - 1
                toks.append(('lit', start, j))
                if frm[0] == 'start':
                    j = 0
                else:
                    j, st = start, 'M'
            else:                                    # 'lit' (a run of 1 after a match)
                toks.append(('lit', j - 1, j)); j, st = j - 1, 'M'
        else:
            frm = Mfrom[j]
            kind, i0, off = frm
            toks.append((kind, i0, j, off))
            j = i0
            st = 'L' if kind == 'rep' else ('L' if Lc[i0] <= Mc[i0] else 'M')
            # a new match may come from either state: re-decide by which state the walk-back can use
            if kind == 'new':
                st = 'L' if Lc[i0] <= Mc[i0] else 'M'
    toks.reverse()

    # emit (merge literal runs that ended up adjacent, check the grammar)
    w = _Bits()
    last = 1
    prev = None
    merged = []
    for t in toks:
        if t[0] == 'lit' and merged and merged[-1][0] == 'lit':
            merged[-1] = ('lit', merged[-1][1], t[2])
        else:
            merged.append(t)
    for t in merged:
        if t[0] == 'lit':
            if prev is not None:
                w.bit(0)
            a, b = t[1], t[2]
            w.gamma(b - a)
            for x in data[a:b]:
                w.byte(x)
        elif t[0] == 'rep' and prev == 'lit' and t[3] == last:
            w.bit(0)
            w.gamma(t[2] - t[1])
        else:
            off = t[3]
            ln = t[2] - t[1]
            if ln < 2:                               # a 1-byte "repeat" that can't be sent: send as literal
                raise AssertionError('bad token')
            w.bit(1)
            w.gamma((off - 1) // 256 + 1)
            w.byte((off - 1) & 0xFF)
            w.gamma(ln - 1)
            last = off
        prev = 'lit' if t[0] == 'lit' else 'match'
    w.bit(1)
    w.gamma(256)
    return bytes(w.out)


def unpack(stream):
    out = bytearray()
    pos = 0
    bitb = 0x80

    def getb():
        nonlocal pos
        b = stream[pos]; pos += 1
        return b

    def getbit():
        nonlocal bitb
        bitb = (bitb << 1) & 0x1FF
        if bitb & 0xFF == 0:
            b = getb()
            c = b >> 7
            bitb = ((b << 1) | 1) & 0xFF
            return c
        c = bitb >> 8
        bitb &= 0xFF
        return c

    def gamma():
        v = 1
        while not getbit():
            v = (v << 1) | getbit()
        return v

    last = 1

    def copy(off, ln):
        for _ in range(ln):
            out.append(out[-off])

    n = gamma()
    for _ in range(n):
        out.append(getb())
    state = 'L'
    while True:
        bit = getbit()
        if state == 'L' and bit == 0:
            copy(last, gamma())
            state = 'M'
            continue
        if state == 'M' and bit == 0:
            n = gamma()
            for _ in range(n):
                out.append(getb())
            state = 'L'
            continue
        hi = gamma()
        if hi == 256:
            return bytes(out)
        last = (hi - 1) * 256 + getb() + 1
        copy(last, gamma() + 1)
        state = 'M'


# 6502 depacker, assembled at its RAM buffer (the '* = $0200' line is replaced).
# in: $FB/$FC = packed stream, $FD/$FE = destination; uses $F7/$F8 and its own variables. Y stays 0.
DEPACKER = r"""
* = $0200
depack:
  ldy #$00
  lda #$80
  sta bitb
  lda #$00
  sta olo
  sta ohi
dplit:
  jsr gamma             ; literal run
dpl1:
  lda ($FB),y
  jsr gbin
  jsr putb
  jsr dec16
  bne dpl1
  jsr getbit
  bcs dpnew
  jsr gamma             ; repeat match
  jsr copy
dpaft:
  jsr getbit
  bcc dplit
dpnew:
  jsr gamma             ; new match: gamma(hi+1)
  lda vhi
  bne dpend
  ldx vlo
  dex
  stx ohi
  lda ($FB),y
  sta olo
  jsr gbin
  jsr gamma             ; gamma(len-1)
  inc vlo
  bne dpn1
  inc vhi
dpn1:
  jsr copy
  jmp dpaft
dpend:
  rts
copy:
  clc                   ; ref = dst + ~(offset-1) = dst - offset
  lda olo
  eor #$FF
  adc $FD
  sta $F7
  lda ohi
  eor #$FF
  adc $FE
  sta $F8
cp1:
  lda ($F7),y
  jsr putb
  inc $F7
  bne cp2
  inc $F8
cp2:
  jsr dec16
  bne cp1
  rts
gamma:
  lda #$01
  sta vlo
  lda #$00
  sta vhi
gm1:
  jsr getbit
  bcs gm2
  jsr getbit
  rol vlo
  rol vhi
  jmp gm1
gm2:
  rts
getbit:
  asl bitb
  bne gt1
  lda ($FB),y
  jsr gbin
  sec
  rol a
  sta bitb
gt1:
  rts
gbin:
  inc $FB
  bne gb1
  inc $FC
gb1:
  rts
putb:
  sta ($FD),y
  inc $FD
  bne pb1
  inc $FE
pb1:
  rts
dec16:
  lda vlo
  bne dc1
  dec vhi
dc1:
  dec vlo
  lda vlo
  ora vhi
  rts
bitb:
  .byte $00
olo:
  .byte $00
ohi:
  .byte $00
vlo:
  .byte $00
vhi:
  .byte $00
"""

if __name__ == '__main__':
    for f in sys.argv[1:]:
        d = open(f, 'rb').read()[2:]
        p = pack(d)
        assert unpack(p) == d
        print('%-40s %6d -> %6d (%d%%)' % (os.path.basename(f), len(d), len(p), 100 * len(p) // len(d)))
