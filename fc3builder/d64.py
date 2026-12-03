"""Read .d64 disk images (read only): directory listing and file extraction."""
import os, re

SPT = [21] * 17 + [19] * 7 + [18] * 6 + [17] * 5
TYPES = {0: 'DEL', 1: 'SEQ', 2: 'PRG', 3: 'USR', 4: 'REL'}


def _off(t, s):
    return (sum(SPT[:t - 1]) + s) * 256


def _chain(img, t, s):
    data, seen = bytearray(), set()
    while t and (t, s) not in seen and 1 <= t <= 35:
        seen.add((t, s))
        b = img[_off(t, s):_off(t, s) + 256]
        data += b[2:] if b[0] else b[2:b[1] + 1]
        t, s = b[0], b[1]
    return bytes(data)


def petscii_name(raw):
    return ''.join(chr(c) if 32 <= c < 127 else chr(c - 0x60) if 0xC1 <= c <= 0xDA else '_' for c in raw)


def read(path):
    """-> (disk name, [dict(name, raw_name, type, blocks, data, load, end)])"""
    img = open(path, 'rb').read()
    if len(img) not in (174848, 175531):
        raise ValueError('%s is not a 35-track .d64 image' % os.path.basename(path))
    bam = img[_off(18, 0):_off(18, 0) + 256]
    files, t, s, seen = [], 18, 1, set()
    while t and (t, s) not in seen:
        seen.add((t, s))
        blk = img[_off(t, s):_off(t, s) + 256]
        for e in range(8):
            ent = blk[e * 32:e * 32 + 32]
            ftype = ent[2] & 7
            if not ent[2] & 0x80 or ftype not in (1, 2, 3):
                continue
            raw = ent[5:21].rstrip(b'\xa0')
            data = _chain(img, ent[3], ent[4])
            load = data[0] | data[1] << 8 if len(data) >= 2 else 0
            files.append({'name': petscii_name(raw), 'raw_name': raw, 'type': TYPES[ftype],
                          'blocks': ent[30] | ent[31] << 8, 'data': data, 'load': load,
                          'end': load + len(data) - 3 if len(data) >= 2 else 0})
        t, s = blk[0], blk[1]
    return petscii_name(bam[0x90:0xA0].rstrip(b'\xa0')), files


def safe_filename(name):
    return re.sub(r'[^A-Za-z0-9 ._+-]', '_', name).strip() or 'noname'
