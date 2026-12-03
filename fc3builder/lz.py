"""Small byte-aligned LZ77 packer for C64 payloads, with a matching 6502 RAM-to-RAM depacker.

Stream format (tokens until the end marker):
  %0LLLLLLL           : L+1 literal bytes follow (1-128)
  %10LLLLLL d         : short match, length L+2 (2-65), distance d+1 (1-256)
  %11LLLLLL lo hi     : long match, length L+3 (3-66), distance hi*256+lo (1-65535)
  $C0 $00 $00         : end
The depacker copies forward byte by byte, so overlapping matches (distance < length) work.
"""
import os, sys

MAXLIT = 128
SHORT_MIN, SHORT_MAX, SHORT_DIST = 2, 65, 256
LONG_MIN, LONG_MAX, MAXDIST = 3, 66, 65535
MINMATCH, MAXMATCH = 2, 66


def pack(data):
    out = bytearray()
    lits = bytearray()
    heads = {}           # 3-byte key -> list of positions (most recent last)
    i, n = 0, len(data)

    def flush():
        while lits:
            chunk = lits[:MAXLIT]
            out.append(len(chunk) - 1)
            out.extend(chunk)
            del lits[:MAXLIT]

    def gain(length, dist):
        # bytes saved by a match versus sending the bytes as literals (token cost 2 short / 3 long)
        if dist <= SHORT_DIST and length >= SHORT_MIN:
            return min(length, SHORT_MAX) - 2
        if length >= LONG_MIN:
            return min(length, LONG_MAX) - 3
        return -1

    def longest(pos):
        best = (0, 0, -1)
        if pos + 2 > n:
            return best
        limit = min(MAXMATCH, n - pos)
        cands = heads.get(bytes(data[pos:pos + 2]), [])
        for p in reversed(cands[-64:]):
            dist = pos - p
            if dist > MAXDIST:
                break
            length = 2
            while length < limit and data[p + length] == data[pos + length]:
                length += 1
            g = gain(length, dist)
            if g > best[2]:
                best = (length, dist, g)
                if length == limit and dist <= SHORT_DIST:
                    break
        return best

    def insert(pos):
        if pos + 2 <= n:
            heads.setdefault(bytes(data[pos:pos + 2]), []).append(pos)

    while i < n:
        length, dist, g = longest(i)
        if g > 0:
            # one-step lazy matching: prefer a better match starting at the next byte
            if i + 1 < n and longest(i + 1)[2] > g + 1:
                lits.append(data[i])
                if len(lits) == MAXLIT:
                    flush()
                insert(i)
                i += 1
                continue
            flush()
            if dist <= SHORT_DIST and length >= SHORT_MIN and (length <= SHORT_MAX or dist > 0):
                length = min(length, SHORT_MAX)
                out.append(0x80 | (length - SHORT_MIN))
                out.append(dist - 1)
            else:
                length = min(length, LONG_MAX)
                out.append(0xC0 | (length - LONG_MIN))
                out.append(dist & 0xFF)
                out.append(dist >> 8)
            for k in range(length):
                insert(i + k)
            i += length
        else:
            lits.append(data[i])
            if len(lits) == MAXLIT:
                flush()
            insert(i)
            i += 1
    flush()
    out += b'\xC0\x00\x00'
    return bytes(out)


def unpack(stream):
    out = bytearray()
    i = 0
    while True:
        c = stream[i]; i += 1
        if c < 0x80:
            out += stream[i:i + c + 1]; i += c + 1
            continue
        if c < 0xC0:
            length, dist = (c & 0x3F) + SHORT_MIN, stream[i] + 1; i += 1
        else:
            length, dist = (c & 0x3F) + LONG_MIN, stream[i] | stream[i + 1] << 8; i += 2
            if dist == 0:
                return bytes(out)
        for _ in range(length):
            out.append(out[-dist])


# 6502 depacker, assembled at $0200 (BASIC input buffer, free while a tool starts; must stay below $0259).
# in: $FB/$FC = packed stream, $FD/$FE = destination; uses $F7/$F8. Y stays 0.
DEPACKER = r"""
* = $0200
depack:
  ldy #$00
dptok:
  jsr getb
  cmp #$80
  bcs dpm
  tax
  inx
dplit:
  jsr getb
  jsr putb
  dex
  bne dplit
  beq dptok
dpm:
  cmp #$C0
  bcs dplong
  and #$3F              ; short: carry clear, length L+2
  adc #$02
  tax
  jsr getb              ; distance-1 -> ref = dst - (d+1) = dst + ($FF00 | ~d)
  eor #$FF
  clc
  adc $FD
  sta $F7
  lda #$FF
  adc $FE
  sta $F8
  bne dpcp
dplong:
  and #$3F              ; long: carry set, length L+3
  adc #$02
  tax
  jsr getb
  sta $F7
  jsr getb
  sta $F8
  ora $F7
  beq dpend
  sec
  lda $FD
  sbc $F7
  sta $F7
  lda $FE
  sbc $F8
  sta $F8
dpcp:
  lda ($F7),y
  jsr putb
  inc $F7
  bne dp1
  inc $F8
dp1:
  dex
  bne dpcp
  beq dptok
dpend:
  rts
getb:
  lda ($FB),y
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
"""

if __name__ == '__main__':
    for f in sys.argv[1:]:
        d = open(f, 'rb').read()[2:]
        p = pack(d)
        assert unpack(p) == d
        print('%-40s %6d -> %6d (%d%%)' % (os.path.basename(f), len(d), len(p), 100 * len(p) // len(d)))
