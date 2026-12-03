"""The light patcher: builds the FC III+ Chameleon cartridge from the built-in recipe (light\\recipe.json, made by
tools\\make_light_recipe.py) and your own files. Used by fc3patcher.pyw.

Inputs: your licensed ROMs (FC3+ 4.1 CRT required; JiffyDOS, C64 and 1541 ROMs optional) and the original files
of the tools that can't be passed on (each optional; a missing one is left out of the cartridge, with its INFO
page). Programs are checked by sha1 (the versions tested here); GEOS and Multi Floppy Commander are converted from
their original cartridges.
"""
import copy, hashlib, json, os, re, shutil, sys, tempfile
from . import builder, d64, roms

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIGHT_DIR = os.path.join(APP_DIR, 'light')
RECIPE = os.path.join(LIGHT_DIR, 'recipe.json')
sys.path.insert(0, os.path.join(APP_DIR, 'tools'))

# key: (title, what to give, needed for)
INPUTS = {
    'fc3base': ('Final Cartridge III+ 4.1', 'CRT, 256 KB (FC_III_4.1.crt)',
                'required: the cartridge itself (and TOOLS > DIR MASTER, taken from it)'),
    'jiffydos_c64': ('JiffyDOS C64 KERNAL', '8 KB ROM image (JiffyDOS 6.01)', 'SYSTEM > JIFFYDOS (+ SMON)'),
    'mfcwt': ('Multi Floppy Commander with Turbo', 'its CRT (main_162.crt, gitlab.com/retro3872809)',
              'TOOLS > FLOPPY COMMANDER'),
    'geos': ('GEOS 2.1e cartridge', 'geos21e-4108.crt (Ilker Ficicilar, 2016)', 'SYSTEM > GEOS'),
    'tsb': ('TSB NEO (Tuned Simons BASIC)', 'tsbneo_260228.d64, or TSB.NEO + TSB.MON .prg', 'SYSTEM > TSB BASIC'),
    'sidplay': ('SIDPLAY64', 'sidplay64-normal.prg (or a .d64 with it)', 'TOOLS > SIDPLAY64'),
    'dirmaster85': ('DIR MASTER 8.5', '"dir master v8.5!.prg" (Coghen, improved by Erol/Hitmen/Tempest) or a .d64',
                    "TOOLS > DIR MASTER 8.5 (without it: FC3+'s own DIR MASTER)"),
    'kernal': ('C64 KERNAL (stock)', '8 KB ROM image (901227-03)', 'Chameleon ROM set'),
    'basic': ('C64 BASIC', '8 KB ROM image (901226-01)', 'Chameleon ROM set'),
    'chargen': ('C64 character ROM', '4 KB ROM image (901225-01)', 'Chameleon ROM set'),
    'dos1541': ('1541 drive ROM (stock)', '16 KB ROM image (1541-II 251968-03)', 'Chameleon ROM set'),
    'jiffydos_1541': ('JiffyDOS 1541 drive ROM', '16 KB ROM image (JiffyDOS 5.0 1541-II)', 'Chameleon JiffyDOS set'),
}
ROM_KEYS = [k for k in INPUTS if k in roms.ROLES]


class PatchError(builder.BuildError):
    pass


def recipe():
    return json.load(open(RECIPE, encoding='utf-8'))


def _entry(rec, key):
    return [t for t in rec['tools'] if t.get('_input') == key and not t.get('_convert')][0]


def _derived(t, inputs, work):
    """files of an entry made from another input (DIR MASTER from the FC3+ CRT) -> entry fields"""
    if t['_convert'] == 'dirmaster':
        import make_dirmaster
        try:
            p = make_dirmaster.write(inputs[t['_input']], os.path.join(work, 'dirmaster'))
        except SystemExit as e:
            raise PatchError('DIR MASTER: %s' % e)
        if hashlib.sha1(open(p, 'rb').read()).hexdigest() != list(t['_sha1'].values())[0]:
            raise PatchError('DIR MASTER in this FC3+ CRT is not the one tested here')
        return {'prg': p}
    raise PatchError('unknown converter %s' % t['_convert'])


def _programs(path, want):
    """{name: PRG bytes} for the wanted programs ({name: sha1}) found in 'path' (.prg, or a .d64 holding them),
    matched by content; -> (found, missing names)"""
    cands = []
    low = path.lower()
    if low.endswith('.d64'):
        try:
            cands = [f['data'] for f in d64.read(path)[1] if f.get('type') == 'PRG']
        except Exception as e:
            raise PatchError('cannot read the disk image: %s' % e)
    else:
        cands = [open(path, 'rb').read()]
        folder = os.path.dirname(path)
        for name in want:                          # TSB: the other file next to the one given
            q = os.path.join(folder, name)
            if os.path.exists(q) and os.path.normcase(q) != os.path.normcase(path):
                cands.append(open(q, 'rb').read())
    by_sha = {hashlib.sha1(c).hexdigest(): c for c in cands}
    found = {n: by_sha[h] for n, h in want.items() if h in by_sha}
    return found, [n for n in want if n not in found]


def _quiet(fn, *a, **k):
    import builtins
    old = builtins.print
    builtins.print = lambda *x, **y: None
    try:
        return fn(*a, **k)
    finally:
        builtins.print = old


def prepare(key, path, work, rec=None):
    """check an input and, for a tool, put its files into work\\<key>\\; -> (text, entry fields to use or None)"""
    rec = rec or recipe()
    if key in roms.ROLES:
        ok, text = roms.check(key, path)
        if not ok:
            raise PatchError(text)
        for t in rec['tools'] + [x['_else'] for x in rec['tools'] if x.get('_else')]:
            if t.get('_input') == key and t.get('_convert'):    # entries made from this input (DIR MASTER)
                _derived(t, {key: path}, work)
                text += ' + %s' % t['label']
        return text, None
    t = _entry(rec, key)
    out = os.path.join(work, key)
    os.makedirs(out, exist_ok=True)
    if key == 'mfcwt':
        import make_mfcwt
        try:
            tool = _quiet(make_mfcwt.write, path, out, t['label'], log=lambda *a: None)
        except SystemExit as e:
            raise PatchError('not a Multi Floppy Commander CRT this patcher can convert: %s' % e)
        fields = {'prg': os.path.join(out, 'mfcwt_start.prg'),
                  'rom8k': [os.path.join(out, os.path.basename(x)) for x in tool['rom8k']],
                  'bankpatch': tool['bankpatch'], 'rompatch': tool['rompatch']}
        tested = _parts_sha(out) == t.get('_parts_sha')
        return ('converted: the tested version (1.62)' if tested else
                'converted (%d bank switches), a version not tested here' % len(tool['rompatch'])), fields
    if key == 'geos':
        import make_geos_gui64
        try:
            prg = _quiet(make_geos_gui64.geos, path)
        except SystemExit as e:
            raise PatchError(str(e))
        name, h = list(t['_sha1'].items())[0]
        if hashlib.sha1(prg).hexdigest() != h:
            raise PatchError('converted, but not the GEOS 2.1e (4108) tested here')
        open(os.path.join(out, name), 'wb').write(prg)
        return 'converted: GEOS 2.1e (4108)', {'prg': os.path.join(out, name)}
    found, missing = _programs(path, t['_sha1'])
    if missing:
        raise PatchError('%s not found (the tested version, matched by content)' % ', '.join(missing))
    for n, data in found.items():
        open(os.path.join(out, n), 'wb').write(data)
    fields = {'prg': os.path.join(out, os.path.basename(t['prg']))}
    if t.get('extra_prgs'):
        fields['extra_prgs'] = [os.path.join(out, os.path.basename(x)) for x in t['extra_prgs']]
    return 'found: ' + ', '.join(sorted(found)), fields


def _parts_sha(out):
    """one sha1 over a converted MFCWT's 8 ROM parts (the recipe keeps the tested one)"""
    h = hashlib.sha1()
    for k in range(8):
        h.update(open(os.path.join(out, 'mfcwt_rom%d.bin' % k), 'rb').read())
    return h.hexdigest()


def check(key, path):
    """-> (ok, text) for the input window"""
    if not path:
        return None, 'not given' + (' (required)' if key == 'fc3base' else '')
    if not os.path.exists(path):
        return False, 'file not found'
    work = tempfile.mkdtemp(prefix='fc3patch_')
    try:
        return True, prepare(key, path, work)[0]
    except builder.BuildError as e:
        return False, str(e)
    except Exception as e:
        return False, 'cannot use it: %s' % e
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _renumber(pages):
    n = len(pages)
    return [[re.sub(r'\(\d+/\d+\)$', '(%d/%d)' % (k + 1, n), pg[0])] + pg[1:] for k, pg in enumerate(pages)]


def project(inputs, work, log=None):
    """the project for these inputs ({key: path}); tools whose input is missing are left out -> (proj, used, left out)"""
    log = log or (lambda *a: None)
    rec = recipe()
    have = {k for k, v in inputs.items() if v}
    if 'fc3base' not in have:
        raise PatchError('the Final Cartridge III+ 4.1 CRT is required')
    fields, used = {}, []
    for k in INPUTS:
        if k in have:
            text, f = prepare(k, inputs[k], work, rec)
            used.append((k, text))
            if f:
                fields[k] = f
    ok = have & (set(fields) | set(roms.ROLES))
    proj = {k: v for k, v in rec.items() if not k.startswith('_')}
    proj['base'] = inputs['fc3base']
    proj['jiffydos'] = inputs['jiffydos_c64'] if 'jiffydos_c64' in ok and rec.get('jiffydos') else ''
    tools, left = [], []
    for t in rec['tools']:
        need = t.get('_needs')
        if need and need not in ok:
            left.append(t['label'])
            if not t.get('_else'):
                continue
            t = t['_else']                         # e.g. FC3+'s DIR MASTER instead of DIR MASTER 8.5
        t = copy.deepcopy(t)
        if t.get('_convert'):
            t.update(_derived(t, inputs, work))
        elif '_input' in t:
            t.update(fields[t['_input']])
        if t.get('_page_needs') and isinstance(t.get('window'), list) and isinstance(t['window'][0], list):
            keep = [pg for pg in t['window'] if not any(pg[0].startswith(title) and key not in ok
                                                       for title, key in t['_page_needs'].items())]
            t['window'] = _renumber(keep) if len(keep) > 1 else keep[0]
        tools.append({k: v for k, v in t.items() if not k.startswith('_')})
    proj['tools'] = tools
    labels = {t['label'] for t in tools}
    proj['system_order'] = [x for x in rec.get('system_order', []) if x in labels or x in builder.SYSTEM_BUILTIN
                            or (x == 'JIFFYDOS' and proj['jiffydos'])]
    if not proj['jiffydos']:
        for k in ('jiffydos_extras', 'jiffydos_pokes', 'jiffydos_smon_key'):
            proj.pop(k, None)
    else:
        proj['jiffydos_extras'] = [x for x in rec.get('jiffydos_extras', []) if x in labels]
    return proj, used, left


def version(rec=None):
    return (rec or recipe()).get('version', {}).get('bar', '')


def patch(inputs, out_dir, chameleon='none', overwrite=False, log=None):
    """build the cartridge (.crt + .rom) into out_dir and, with chameleon = 'stock' / 'jiffydos', a CHAM64 set in
    out_dir\\CHAM64; -> (written paths, report, used inputs, left-out entries)"""
    log = log or (lambda *a: None)
    name = 'fc3plus_cham_%s' % version()
    crt = os.path.join(out_dir, name + '.crt')
    cham = os.path.join(out_dir, 'CHAM64')
    targets = [crt, os.path.splitext(crt)[0] + '.rom'] + ([cham] if chameleon != 'none' else [])
    exists = [p for p in targets if os.path.exists(p) and (not os.path.isdir(p) or os.listdir(p))]
    if exists and not overwrite:
        raise PatchError('already there: %s' % ', '.join(exists))
    work = tempfile.mkdtemp(prefix='fc3patch_')
    try:
        proj, used, left = project(inputs, work, log)
        rep, written = builder.build(proj, LIGHT_DIR, crt, write_bin=False)
        if chameleon != 'none':
            if os.path.isdir(cham):
                shutil.rmtree(cham)
            st = {'roms': {k: v for k, v in inputs.items() if k in roms.ROLES and v}}
            written += roms.chameleon_set(chameleon, cham, written[1], st)
        return written, rep, used, left
    finally:
        shutil.rmtree(work, ignore_errors=True)
