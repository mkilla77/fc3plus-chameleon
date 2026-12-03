"""Licensed ROMs: files you own and may not pass on (Final Cartridge III+, JiffyDOS, the Commodore ROMs).

The builder never ships them. You set each one once (app: Tools > Licensed ROMs; command line: fc3cli.py roms set
<name> <file>); the paths are kept in fc3builder_settings.json under "roms", on your PC only. A project then says
"rom:<name>" instead of a path (e.g. "base": "rom:fc3base", "jiffydos": "rom:jiffydos_c64"), so project files can be
shared without your ROMs or your folders in them.

The ROMs are also what a Turbo Chameleon 64 set needs (CHAM64 folder on the SD card): chameleon_set() writes one,
stock or with JiffyDOS, plus the FC3+ cartridge as SLOT3.ROM.
"""
import hashlib, os
from . import builder, tools as settings_io

# name: (title, sizes, used for)
ROLES = {
    'fc3base': ('Final Cartridge III+ 4.1 (CRT, 256 KB)', (64 + 16 * 16400,), 'build base of every cartridge'),
    'jiffydos_c64': ('JiffyDOS C64 KERNAL (8 KB)', (8192,), 'JIFFYDOS menu item; Chameleon JiffyDOS set'),
    'jiffydos_1541': ('JiffyDOS 1541 / 1541-II drive ROM (16 KB, or 8 KB)', (16384, 8192), 'Chameleon JiffyDOS set'),
    'kernal': ('C64 KERNAL, stock (8 KB)', (8192,), 'Chameleon set'),
    'basic': ('C64 BASIC (8 KB)', (8192,), 'Chameleon set'),
    'chargen': ('C64 character ROM (4 KB)', (4096,), 'Chameleon set'),
    'dos1541': ('1541 / 1541-II drive ROM, stock (16 KB)', (16384,), 'Chameleon set'),
}

# sha1 -> name, for the files known here (the ones this project was built and tested with)
KNOWN = {
    '4595ce94bfdabc863da9994a2a5db4f35a27e9c8': 'FC3+ 4.1 (256 KB CRT)',
    '31e73e66eccb28732daea8ec3ad1addd9b39a017': 'JiffyDOS 6.01 C64 KERNAL',
    'b1a5b826304d3df2a27d7163c6a81a532e040d32': 'JiffyDOS 5.0 1541-II',
    'db6cfaa6d9b78d58746c811de29f3b1f44d99ddf': 'JiffyDOS 5.0 1541 (8 KB, the $E000 chip)',
    '1d503e56df85a62fee696e7618dc5b4e781df1bb': 'KERNAL 901227-03',
    '79015323128650c742a3694c9429aa91f355905e': 'BASIC 901226-01',
    'adc7c31e18c7c7413d54802ef2f4193da14711aa': 'characters 901225-01',
    'd3b78c3dbac55f5199f33f3fe0036439811f7fb3': '1541-II DOS 251968-03',
    'ab16f56989b27d89babe5f89c5a8cb3da71a82f0': '1541 DOS 325302-01 + 901229-05',
}


class RomError(builder.BuildError):
    pass


def paths(settings=None):
    """{name: absolute path}; a relative path in the settings is relative to the app folder (a private release keeps
    its ROMs in licensed_roms\\ next to the app, so it works wherever it is unpacked)"""
    s = settings if settings is not None else settings_io.load_settings()
    return {k: (v if not v or os.path.isabs(v) else os.path.normpath(os.path.join(settings_io.APP_DIR, v)))
            for k, v in (s.get('roms') or {}).items()}


def lookup(name, settings=None):
    """the file set for 'name'; RomError if it isn't set or is gone"""
    if name not in ROLES:
        raise RomError('unknown licensed ROM "rom:%s" (known: %s)' % (name, ', '.join(ROLES)))
    p = paths(settings).get(name)
    if not p:
        raise RomError('licensed ROM "%s" (%s) is not set: Tools > Licensed ROMs, or fc3cli.py roms set %s <file>'
                       % (name, ROLES[name][0], name))
    if not os.path.exists(p):
        raise RomError('licensed ROM "%s": file not found: %s' % (name, p))
    return p


def check(name, path):
    """-> (ok, text): is the file at 'path' usable as 'name'?"""
    if not path:
        return False, 'not set'
    try:
        d = open(path, 'rb').read()
    except OSError as e:
        return False, 'cannot read: %s' % e.strerror
    title, sizes, _ = ROLES[name]
    if len(d) not in sizes:
        return False, '%d bytes, expected %s' % (len(d), ' or '.join('%d' % x for x in sizes))
    known = KNOWN.get(hashlib.sha1(d).hexdigest())
    up = bytes(c & 0x7F for c in d)
    err = None
    if name == 'fc3base':
        err = builder.check_base(d)
    elif name == 'jiffydos_c64':
        if b'JIFFYDOS' not in up:
            err = 'no "JIFFYDOS" text: not a JiffyDOS KERNAL'
        else:
            try:
                builder.jiffy_kernal(path)
            except builder.BuildError as e:
                err = str(e)
    elif name == 'jiffydos_1541':
        if b'IFFYDOS' not in up or b'154' not in up:
            err = 'no "JIFFYDOS ... 154x" text: not a JiffyDOS 1541 ROM'
    elif name == 'kernal':
        if b'COMMODORE 64 BASIC V2' not in up:
            err = 'no "COMMODORE 64 BASIC V2" text: not a stock C64 KERNAL' + (
                ' (this is JiffyDOS: use it as the JiffyDOS KERNAL)' if b'JIFFYDOS' in up else '')
    elif name == 'basic':
        if d[4:12] != b'CBMBASIC':
            err = 'no "CBMBASIC" at $A004: not the C64 BASIC ROM'
    elif name == 'dos1541':
        if b'BM DOS V2.6 154' not in up:
            err = 'no "CBM DOS V2.6 154x" text: not a stock 1541 ROM' + (
                ' (this is JiffyDOS: use it as the JiffyDOS 1541 ROM)' if b'IFFYDOS' in up else '')
    if err:
        return False, err
    return True, known or ('%s, %d bytes (not one of the files known here, but it looks right)' % (title, len(d)))


def status(settings=None):
    """[(name, title, path, ok, text)] for every role"""
    p = paths(settings)
    out = []
    for name, (title, _, _) in ROLES.items():
        ok, text = check(name, p.get(name, ''))
        out.append((name, title, p.get(name, ''), ok, text))
    return out


def set_path(name, path, settings=None):
    """check and remember 'path' for 'name' (saved in the settings file); -> the check text"""
    if name not in ROLES:
        raise RomError('unknown licensed ROM %r (known: %s)' % (name, ', '.join(ROLES)))
    s = settings if settings is not None else settings_io.load_settings()
    roms = dict(s.get('roms') or {})
    if path:
        path = os.path.abspath(path)
        ok, text = check(name, path)
        if not ok:
            raise RomError('%s: %s' % (path, text))
        app = os.path.normcase(os.path.abspath(settings_io.APP_DIR)) + os.sep
        roms[name] = os.path.relpath(path, settings_io.APP_DIR) if os.path.normcase(path).startswith(app) else path
    else:
        roms.pop(name, None)
        text = 'cleared'
    s['roms'] = roms
    settings_io.save_settings(s)
    return text


def name_of(path, settings=None):
    """the role a file is set for ("rom:<name>" can stand for it), or None"""
    if not path:
        return None
    a = os.path.normcase(os.path.abspath(path))
    for name, p in paths(settings).items():
        if p and os.path.normcase(os.path.abspath(p)) == a:
            return name
    return None


CHAMELEON_FILES = ('KERNAL.ROM', 'BASIC.ROM', 'CHARGEN.ROM', 'DRIVE1.ROM', 'DRIVE2.ROM', 'SLOT3.ROM')


def chameleon_set(variant, out_dir, slot3=None, settings=None):
    """write a Chameleon CHAM64 ROM set into 'out_dir': KERNAL / BASIC / CHARGEN.ROM, DRIVE1 / DRIVE2.ROM (the
    Chameleon's two emulated 1541s) and, if 'slot3' (a builder .rom, 1 MB) is given, SLOT3.ROM.
    variant 'stock': stock KERNAL and 1541 ROM; 'jiffydos': JiffyDOS KERNAL and JiffyDOS 1541 ROM (an 8 KB JiffyDOS
    1541 ROM is the $E000 chip: the lower 8 KB then come from the stock 1541 ROM). -> [written paths]"""
    if variant not in ('stock', 'jiffydos'):
        raise RomError('variant must be stock or jiffydos')
    get = lambda n: open(lookup(n, settings), 'rb').read()
    for n in ('basic', 'chargen') + (('kernal', 'dos1541') if variant == 'stock' else ('jiffydos_c64', 'jiffydos_1541')):
        ok, text = check(n, lookup(n, settings))
        if not ok:
            raise RomError('%s: %s' % (ROLES[n][0], text))
    files = {'BASIC.ROM': get('basic'), 'CHARGEN.ROM': get('chargen')}
    if variant == 'stock':
        files['KERNAL.ROM'] = get('kernal')
        drive = get('dos1541')
    else:
        files['KERNAL.ROM'] = get('jiffydos_c64')
        drive = get('jiffydos_1541')
        if len(drive) == 8192:
            low = get('dos1541')
            drive = low[:8192] + drive
    files['DRIVE1.ROM'] = files['DRIVE2.ROM'] = drive
    if slot3:
        d = open(slot3, 'rb').read()
        if len(d) != 1 << 20:
            raise RomError('%s: a Chameleon SLOT3.ROM is the builder\'s 1 MB .rom ("also write .rom")' % slot3)
        files['SLOT3.ROM'] = d
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for n in CHAMELEON_FILES:
        if n in files:
            p = os.path.join(out_dir, n)
            with open(p, 'wb') as f:
                f.write(files[n])
            out.append(p)
    return out
