"""The light patcher: builds the FC III+ Chameleon cartridge from the built-in recipe (light\\recipe.json, made by
tools\\make_light_recipe.py). Used by fc3patcher.pyw.

Everything is included (light\\payloads\\: every program, already converted; light\\bundled\\: the Final Cartridge
III+ 4.1 CRT and the C64 / 1541 ROMs for the Chameleon ROM set) EXCEPT JiffyDOS, a commercial ROM. Your own
JiffyDOS files are the only inputs:
- JiffyDOS C64 KERNAL -> SYSTEM > JIFFYDOS (with SMON at $C000) and its INFO page;
- JiffyDOS 1541 ROM   -> the Chameleon JiffyDOS ROM set.
Without JiffyDOS the result is the CSDb / GitHub cartridge (the recipe's "_without" texts).
"""
import copy, json, os, re, shutil
from . import builder, roms

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIGHT_DIR = os.path.join(APP_DIR, 'light')
RECIPE = os.path.join(LIGHT_DIR, 'recipe.json')
BUNDLED_DIR = os.path.join(LIGHT_DIR, 'bundled')

# key: (title, what to give, needed for)
INPUTS = {
    'jiffydos_c64': ('JiffyDOS C64 KERNAL', '8 KB ROM image (JiffyDOS 6.01)', 'SYSTEM > JIFFYDOS (+ SMON)'),
    'jiffydos_1541': ('JiffyDOS 1541 drive ROM', '16 KB ROM image (JiffyDOS 5.0 1541-II), or 8 KB',
                      'the Chameleon JiffyDOS ROM set'),
}


class PatchError(builder.BuildError):
    pass


def recipe():
    return json.load(open(RECIPE, encoding='utf-8'))


def bundled(rec=None):
    """{role: path} of the included files (FC3+ CRT, C64 / 1541 ROMs)"""
    rec = rec or recipe()
    return {k: os.path.join(BUNDLED_DIR, f) for k, f in rec.get('_bundled', {}).items()}


def check(key, path):
    """-> (ok, text) for the input window (ok None = not given)"""
    if not path:
        return None, 'not given'
    if not os.path.exists(path):
        return False, 'file not found'
    try:
        return roms.check(key, path)
    except Exception as e:
        return False, 'cannot use it: %s' % e


def _renumber(pages):
    n = len(pages)
    return [[re.sub(r'\(\d+/\d+\)$', '(%d/%d)' % (k + 1, n), pg[0])] + pg[1:] for k, pg in enumerate(pages)]


def project(inputs, log=None):
    """the project for these inputs ({key: path}; only the JiffyDOS ones are yours) -> (proj, used, left out)"""
    rec = recipe()
    files = bundled(rec)
    files.update({k: v for k, v in inputs.items() if v})
    used = []
    for k in ('fc3base',) + tuple(INPUTS):
        if files.get(k):
            ok, text = roms.check(k, files[k])
            if not ok:
                raise PatchError('%s: %s' % (k, text))
            if k in INPUTS:
                used.append((k, text))
    ok = {k for k in files if files[k]}
    proj = {k: v for k, v in rec.items() if not k.startswith('_')}
    proj['base'] = files['fc3base']
    proj['jiffydos'] = files['jiffydos_c64'] if 'jiffydos_c64' in ok and rec.get('jiffydos') else ''
    tools, left = [], []
    for t in rec['tools']:
        need = t.get('_needs')
        if need and need not in ok:
            left.append(t['label'])
            continue
        t = copy.deepcopy(t)
        for key, repl in (t.get('_without') or {}).items():
            if key not in ok:
                t.update(repl)                      # e.g. INFO texts that name JiffyDOS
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
    return proj, used, left, files


def version(rec=None):
    return (rec or recipe()).get('version', {}).get('bar', '')


def patch(inputs, out_dir, chameleon='none', overwrite=False, log=None):
    """build the cartridge (.crt + .rom) into out_dir and, with chameleon = 'stock' / 'jiffydos', a CHAM64 set in
    out_dir\\CHAM64; -> (written paths, report, used inputs, left-out entries)"""
    name = 'fc3plus_cham_%s' % version()
    crt = os.path.join(out_dir, name + '.crt')
    cham = os.path.join(out_dir, 'CHAM64')
    targets = [crt, os.path.splitext(crt)[0] + '.rom'] + ([cham] if chameleon != 'none' else [])
    exists = [p for p in targets if os.path.exists(p) and (not os.path.isdir(p) or os.listdir(p))]
    if exists and not overwrite:
        raise PatchError('already there: %s' % ', '.join(exists))
    proj, used, left, files = project(inputs, log)
    if chameleon == 'jiffydos' and not all(files.get(k) for k in ('jiffydos_c64', 'jiffydos_1541')):
        raise PatchError('the JiffyDOS ROM set needs both JiffyDOS files (C64 KERNAL and 1541 ROM)')
    rep, written = builder.build(proj, LIGHT_DIR, crt, write_bin=False)
    if chameleon != 'none':
        if os.path.isdir(cham):
            shutil.rmtree(cham)
        st = {'roms': {k: v for k, v in files.items() if k in roms.ROLES and v}}
        written += roms.chameleon_set(chameleon, cham, written[1], st)
    return written, rep, used, left
