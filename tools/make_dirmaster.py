"""FC3+ 4.1's DIR MASTER as a program the builder can place anywhere (from your own FC3+ 4.1 CRT; it is FC3+ code,
so the result stays private and the light app makes it again from the CRT you give it).

In the FC3+ ROM (bank 7 $8000-$A1F5) DIR MASTER is a loader plus a RAM program: $8010 resets the machine, $8040 (run
from $0400) copies $8100-$A1FF to $0800-$28FF, then sets $AE/$AF and $2D/$2E = $0DFF, memory top $A0, the STOP vector's
low byte $0328 = $EA, screen on, switches the cartridge off and jumps to $0811 (the RAM copy is a BASIC program
"1991 SYS2065"). Here: that RAM program as a PRG at $0801, started with JMP $0811, the pointer settings as RAM POKEs.
In ROM 29 it took the place of SID RIPPER PRO (its stock bank 7 is used by Floppy Commander / GUI64 ROM parts).

usage: python -I make_dirmaster.py <FC_III_4.1.crt> <out dir>
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from fc3builder import builder

LOADER = bytes.fromhex('a2ff789ad820a3fd2050fd2015fd209980')       # $8010: the reset at the loader's start
COPY = bytes.fromhex('a90085fca98185fda90085fea90885ffa221')      # $8040: $8100 -> $0800, $21 pages
RAM_POKES = [[0x00AE, 0xFF, 0x0D], [0x002D, 0xFF, 0x0D], [0x0038, 0xA0], [0x0328, 0xEA]]


def extract(crt_path):
    """-> PRG bytes ($0801-$28FF) of DIR MASTER from an unmodified FC3+ 4.1 CRT"""
    c = open(crt_path, 'rb').read()
    err = builder.check_base(c)
    if err:
        raise SystemExit(err)
    b, a, e = builder.STOCK['DIR MASTER']
    bank = c[64 + b * builder.CHIP + 16:64 + b * builder.CHIP + 16 + builder.BANK]
    if bank[0x10:0x10 + len(LOADER)] != LOADER or bank[0x40:0x40 + len(COPY)] != COPY or \
            bank[0x8A:0x8D] != bytes.fromhex('4c1108'):
        raise SystemExit('DIR MASTER: not the loader this script knows (bank %d $8010 / $8040 / $808A)' % b)
    img = bank[0x100:0x2200]                                      # $0800-$28FF
    if img[1:3] != bytes.fromhex('0f08') or b'\x9e2065' not in img[:16]:
        raise SystemExit('DIR MASTER: the RAM copy is not "SYS2065" at $0801')
    return bytes([0x01, 0x08]) + img[1:]


def entry(prg_path):
    return {'label': 'DIR MASTER', 'prg': prg_path, 'start': '$0811', 'ram_pokes': RAM_POKES}


def write(crt_path, out):
    os.makedirs(out, exist_ok=True)
    p = os.path.join(out, 'dirmaster.prg')
    open(p, 'wb').write(extract(crt_path))
    return p


if __name__ == '__main__':
    p = write(sys.argv[1], sys.argv[2])
    rel = os.path.join('..', 'payloads', os.path.basename(os.path.normpath(sys.argv[2])), 'dirmaster.prg')
    print('%s: $0801-$%04X, start $0811' % (p, 0x0801 + os.path.getsize(p) - 3))
    print(json.dumps(entry(rel)))
