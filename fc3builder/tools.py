"""Helpers: settings file, VICE launcher, petcat (BASIC tokenizer)."""
import json, os, subprocess, shutil

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.path.join(APP_DIR, 'fc3builder_settings.json')
DEFAULTS = {
    'vice': r'C:\Programs\VICE\GTK3VICE-3.10-win64\bin\x64sc.exe',
    'petcat': r'C:\Programs\VICE\GTK3VICE-3.10-win64\bin\petcat.exe',
    'vice_mouse_port1': False,
    'last_project': '',
}


def load_settings():
    s = dict(DEFAULTS)
    if os.path.exists(SETTINGS_PATH):
        try:
            s.update(json.load(open(SETTINGS_PATH, encoding='utf-8')))
        except (OSError, ValueError):
            pass
    for k in ('last_project', 'default_project'):         # relative = relative to the app folder (a release)
        if s.get(k) and not os.path.isabs(s[k]):
            s[k] = os.path.join(APP_DIR, s[k])
    if not os.path.exists(s['vice']) and shutil.which('x64sc'):
        s['vice'] = shutil.which('x64sc')
    if not os.path.exists(s['petcat']) and shutil.which('petcat'):
        s['petcat'] = shutil.which('petcat')
    return s


def save_settings(s):
    with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
        json.dump(s, f, indent=2)


def run_vice(vice, crt, mouse_port1=False, extra=()):
    """start VICE with the cartridge (does not wait)"""
    if not os.path.exists(vice):
        raise FileNotFoundError('VICE not found: %s (set it in Settings)' % vice)
    args = [vice, '-cartcrt', crt]
    if mouse_port1:
        args += ['-controlport1device', '3', '-mouse']
    return subprocess.Popen(args + list(extra), cwd=os.path.dirname(vice))


def tokenize_basic(petcat, bas_path, prg_path):
    """BASIC V2 text (lowercase, petcat {codes}) -> PRG at $0801"""
    if not os.path.exists(petcat):
        raise FileNotFoundError('petcat not found: %s (set it in Settings)' % petcat)
    r = subprocess.run([petcat, '-w2', '-o', prg_path, '--', bas_path], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(prg_path):
        raise RuntimeError('petcat failed: %s' % (r.stderr or r.stdout).strip())
    return prg_path
