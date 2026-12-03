"""FC III+ Chameleon Patcher - the light app: builds the FC III+ Chameleon cartridge from your own files.

Give it your Final Cartridge III+ 4.1 CRT (and, if you like, JiffyDOS, the original files of the extra tools and the
C64 / 1541 ROMs for a Turbo Chameleon 64 ROM set), press Patch. Nothing is downloaded or sent anywhere; your files
are only read. Start: double-click fc3patcher.pyw, or  python fc3patcher.pyw
"""
import json, os, sys, threading, traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)
from fc3builder import light, builder

SETTINGS = os.path.join(APP_DIR, 'fc3patcher_settings.json')
GROUPS = [('Required', ['fc3base']),
          ('JiffyDOS (optional)', ['jiffydos_c64']),
          ('Extra tools (optional: each one you give is added, the others are left out)',
           ['mfcwt', 'dirmaster85', 'geos', 'tsb', 'sidplay']),
          ('Turbo Chameleon 64 ROM set (optional)', ['kernal', 'basic', 'chargen', 'dos1541', 'jiffydos_1541'])]
TYPES = {'fc3base': [('Cartridge', '*.crt')], 'mfcwt': [('Cartridge', '*.crt')], 'geos': [('Cartridge', '*.crt')],
         'tsb': [('Disk image or program', '*.d64 *.prg')],
         'sidplay': [('Program or disk image', '*.prg *.d64')],
         'dirmaster85': [('Program or disk image', '*.prg *.d64')]}
CREDITS = """FC III+ Chameleon %s by mKilla and Claude, 2026.
Based on the Final Cartridge III+ 4.1 (SAM and EDK, 2015) and the Final Cartridge III (Riska, 1987).

Built in (allowed to be passed on):
  our patches, windows and BASIC tools (C64 OS BOOT, GEOS BOOT, SAVE SETTINGS ...)
  SMON (c) 2022 Claus Schlereth - MIT licence (light\\licenses\\SMON_LICENSE)
  GUI64 2.3 (c) 2025 WebFritzi - CC BY-NC 4.0, changed for the FC3 (light\\licenses\\GUI64_License.txt)

From your own files (not included): Final Cartridge III+ 4.1, JiffyDOS (CMD), the C64 / 1541 ROMs
(Commodore), Multi Floppy Commander with Turbo (retrochicken64), GEOS 2.1e (Ilker Ficicilar; GEOS: Berkeley
Softworks), TSB NEO (Arndt Dettke), SIDPLAY64, DIR MASTER 8.5 (Coghen; Erol/Hitmen/Tempest).
Without DIR MASTER 8.5, FC3+'s own DIR MASTER is taken from your FC3+ CRT.
They all belong to their authors. Thank you!"""


class Tip:
    def __init__(self, widget, text):
        self.w, self.text, self.top = widget, text, None
        widget.bind('<Enter>', self.show)
        widget.bind('<Leave>', self.hide)

    def show(self, _e=None):
        if self.top:
            return
        x, y = self.w.winfo_rootx() + 20, self.w.winfo_rooty() + self.w.winfo_height() + 2
        self.top = tk.Toplevel(self.w)
        self.top.wm_overrideredirect(True)
        self.top.wm_geometry('+%d+%d' % (x, y))
        tk.Label(self.top, text=self.text, background='#ffffe0', relief='solid', borderwidth=1, justify='left',
                 wraplength=420, padx=4, pady=2).pack()

    def hide(self, _e=None):
        if self.top:
            self.top.destroy()
            self.top = None


def load_settings():
    try:
        return json.load(open(SETTINGS, encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_settings(s):
    try:
        json.dump(s, open(SETTINGS, 'w', encoding='utf-8'), indent=2)
    except OSError:
        pass


class Patcher:
    def __init__(self, root):
        self.root = root
        self.s = load_settings()
        self.rec = light.recipe()
        self.ver = light.version(self.rec)
        root.title('FC III+ Chameleon Patcher %s' % self.ver)
        root.minsize(900, 600)
        self.vars, self.states, self._jobs = {}, {}, {}
        self._widgets()
        for k in self.vars:
            self._check(k)

    def _widgets(self):
        r = self.root
        head = ttk.Frame(r, padding=(10, 8, 10, 0))
        head.pack(fill='x')
        ttk.Label(head, text='FC III+ Chameleon %s' % self.ver, font=('Segoe UI', 13, 'bold')).pack(side='left')
        ttk.Label(head, text='   builds the cartridge from your own files - nothing is downloaded or sent',
                  foreground='#555').pack(side='left')
        ttk.Button(head, text='Credits', command=self.credits).pack(side='right')
        body = ttk.Frame(r, padding=(10, 6))
        body.pack(fill='x')
        saved = self.s.get('inputs', {})
        for title, keys in GROUPS:
            g = ttk.LabelFrame(body, text=title, padding=(8, 4))
            g.pack(fill='x', pady=(0, 6))
            for row, k in enumerate(keys):
                name, what, use = light.INPUTS[k]
                lab = ttk.Label(g, text=name, width=35)
                lab.grid(row=row, column=0, sticky='w')
                Tip(lab, '%s\nFor: %s' % (what, use))
                v = tk.StringVar(value=saved.get(k, ''))
                self.vars[k] = v
                e = ttk.Entry(g, textvariable=v, width=58)
                e.grid(row=row, column=1, sticky='we', padx=4, pady=1)
                Tip(e, '%s\nFor: %s' % (what, use))
                ttk.Button(g, text='...', width=3, command=lambda k=k: self.browse(k)).grid(row=row, column=2)
                st = ttk.Label(g, text='', width=52)
                st.grid(row=row, column=3, sticky='w', padx=(6, 0))
                self.states[k] = st
                v.trace_add('write', lambda *a, k=k: self._later(k))
            g.columnconfigure(1, weight=1)
        out = ttk.Frame(body)
        out.pack(fill='x', pady=(2, 0))
        ttk.Label(out, text='Chameleon ROM set:').pack(side='left')
        self.cham = tk.StringVar(value=self.s.get('chameleon', 'stock'))
        for val, text in (('none', 'none'), ('stock', 'stock (recommended)'), ('jiffydos', 'JiffyDOS')):
            ttk.Radiobutton(out, text=text, value=val, variable=self.cham).pack(side='left', padx=4)
        ttk.Label(out, text='     Output folder:').pack(side='left')
        self.out = tk.StringVar(value=self.s.get('output') or os.path.join(APP_DIR, 'output'))
        ttk.Entry(out, textvariable=self.out, width=40).pack(side='left', fill='x', expand=True, padx=4)
        ttk.Button(out, text='...', width=3, command=self.browse_out).pack(side='left')
        bar = ttk.Frame(r, padding=(10, 4))
        bar.pack(fill='x')
        self.patch_btn = ttk.Button(bar, text='Patch', command=self.patch, width=18)
        self.patch_btn.pack(side='right')
        self.summary = ttk.Label(bar, text='', foreground='#555')
        self.summary.pack(side='left')
        self.log = ScrolledText(r, height=10, font=('Consolas', 9))
        self.log.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        self.say('Give at least your Final Cartridge III+ 4.1 CRT, then press Patch. Hover a name for what to give.')

    def say(self, *msg):
        self.log.insert('end', ' '.join(str(m) for m in msg) + '\n')
        self.log.see('end')

    def browse(self, k):
        name, what, _ = light.INPUTS[k]
        ft = TYPES.get(k, [('ROM image', '*.bin *.rom')])
        p = filedialog.askopenfilename(title='%s - %s' % (name, what), filetypes=ft + [('All files', '*.*')])
        if p:
            self.vars[k].set(os.path.normpath(p))

    def browse_out(self):
        p = filedialog.askdirectory(title='Output folder')
        if p:
            self.out.set(os.path.normpath(p))

    def _later(self, k):
        if self._jobs.get(k):
            self.root.after_cancel(self._jobs[k])
        self._jobs[k] = self.root.after(400, lambda: self._check(k))

    def _check(self, k):
        self._jobs[k] = None
        ok, text = light.check(k, self.vars[k].get().strip())
        self.states[k].configure(text=('OK: ' if ok else '' if ok is None else 'NO: ') + text,
                                 foreground='#070' if ok else '#888' if ok is None else '#b00')
        self._summary()

    def _good(self):
        return {k: v.get().strip() for k, v in self.vars.items()
                if v.get().strip() and self.states[k].cget('text').startswith('OK')}

    def _summary(self):
        good = self._good()
        extra = GROUPS[2][1]
        tools = [k for k in extra if k in good]
        self.summary.configure(text='%s; JiffyDOS %s; %d of %d extra tools' % (
            'FC3+ CRT OK' if 'fc3base' in good else 'FC3+ CRT missing', 'yes' if 'jiffydos_c64' in good else 'no',
            len(tools), len(extra)))

    def _save(self):
        self.s['inputs'] = {k: v.get().strip() for k, v in self.vars.items()}
        self.s['chameleon'] = self.cham.get()
        self.s['output'] = self.out.get().strip()
        save_settings(self.s)

    def patch(self):
        good = self._good()
        bad = [light.INPUTS[k][0] for k, v in self.vars.items() if v.get().strip() and k not in good]
        if 'fc3base' not in good:
            messagebox.showerror('Patch', 'The Final Cartridge III+ 4.1 CRT is required (and must show OK).')
            return
        if bad and not messagebox.askyesno('Patch', 'Not usable, will be left out:\n  %s\n\nPatch anyway?'
                                           % '\n  '.join(bad)):
            return
        cham = self.cham.get()
        need = ['basic', 'chargen'] + (['kernal', 'dos1541'] if cham == 'stock' else ['jiffydos_c64', 'jiffydos_1541'])
        if cham != 'none' and any(k not in good for k in need):
            miss = [light.INPUTS[k][0] for k in need if k not in good]
            if not messagebox.askyesno('Chameleon ROM set', 'For the %s set these are missing:\n  %s\n\nPatch without '
                                       'the ROM set?' % (cham, '\n  '.join(miss))):
                return
            cham = 'none'
        out = self.out.get().strip()
        if not out:
            return
        self._save()
        overwrite = False
        name = os.path.join(out, 'fc3plus_cham_%s' % self.ver)
        there = [p for p in (name + '.crt', name + '.rom', os.path.join(out, 'CHAM64')) if os.path.exists(p)]
        if there:
            if not messagebox.askyesno('Patch', 'Replace these in %s?\n  %s' % (out, '\n  '.join(
                    os.path.basename(p) for p in there))):
                return
            overwrite = True
        self.patch_btn.state(['disabled'])
        self.say('--- patching ...')
        self.root.config(cursor='watch')

        def work():
            try:
                res = light.patch(good, out, cham, overwrite)
                self.root.after(0, lambda: self._done(res, None))
            except builder.BuildError as e:
                self.root.after(0, lambda e=e: self._done(None, str(e)))
            except Exception:
                self.root.after(0, lambda t=traceback.format_exc(): self._done(None, t))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, res, err):
        self.root.config(cursor='')
        self.patch_btn.state(['!disabled'])
        if err:
            self.say('ERROR:', err)
            messagebox.showerror('Patch', err[:600])
            return
        written, rep, used, left = res
        for k, text in used:
            self.say('  %-34s %s' % (light.INPUTS[k][0], text))
        if left:
            self.say('left out (no file given): %s' % ', '.join(left))
        self.say(builder.format_report(rep).splitlines()[-1].strip())
        for w in written:
            self.say('wrote', w)
        msg = ('Done: %s\n\nVICE: %s\nTurbo Chameleon 64: copy %s to the SD card as CHAM64\\SLOT3.ROM' %
               (os.path.dirname(written[0]), os.path.basename(written[0]), os.path.basename(written[1])))
        if len(written) > 2:
            msg += '\n(or the whole CHAM64 folder - keep a copy of the old files first)'
        messagebox.showinfo('Patch', msg)

    def credits(self):
        messagebox.showinfo('Credits', CREDITS % self.ver)


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use('vista' if sys.platform == 'win32' else 'clam')
    except tk.TclError:
        pass
    Patcher(root)
    root.mainloop()


if __name__ == '__main__':
    main()
