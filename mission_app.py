"""Native API mission runner with the same loop controls as the Ninja Saga app."""

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from sage_exam import SPECIAL_CLASSES, ExamRunner
from sage_login import SageClient
from sage_runner import MissionRunner, eudemon_auto, hunt_label, hunt_loop, run_loop

# Remembered login for this PC only; the file is gitignored, never committed.
CREDENTIALS_PATH = Path(__file__).with_name('login.json')


def load_saved_login(path=None):
    try:
        data = json.loads(Path(path or CREDENTIALS_PATH).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return '', ''
    return str(data.get('username') or ''), str(data.get('password') or '')


def tp_missions(missions, done):
    """TP set is 1,2,3 twice; #2 of each triple is premium-only, so run 1,3,1,3."""
    tp = [m for m in missions if str(m.get('grade', '')).lower() == 'tp']
    return [m for i, m in enumerate(tp) if i % 3 != 1 and not done(m)]


def pick_a60(missions):
    """Last grade-A level-60 mission in the catalog."""
    rows = [m for m in missions if str(m.get('grade', '')).upper() == 'A' and str(m.get('level')) == '60']
    return rows[-1] if rows else None


def save_login(username, password, path=None):
    path = path or CREDENTIALS_PATH
    try:
        Path(path).write_text(json.dumps({'username': username, 'password': password}), encoding='utf-8')
        os.chmod(path, 0o600)
    except OSError:
        return False
    return True

# ExpManager.character_xp from the inspected client: total XP needed at each level.
CHARACTER_XP = {
    1: 15, 2: 304, 3: 493, 4: 711, 5: 961,
    6: 1247, 7: 1574, 8: 1945, 9: 2366, 10: 2843,
    11: 3382, 12: 3989, 13: 4673, 14: 5542, 15: 6306,
    16: 7273, 17: 8537, 18: 9569, 19: 10922, 20: 12433,
    21: 14117, 22: 15992, 23: 18080, 24: 20401, 25: 22981,
    26: 25845, 27: 29024, 28: 32548, 29: 36454, 30: 40780,
    31: 45569, 32: 50867, 33: 56725, 34: 63201, 35: 70354,
    36: 78254, 37: 86973, 38: 96593, 39: 107202, 40: 118899,
    41: 131790, 42: 145991, 43: 161632, 44: 178850, 45: 197801,
    46: 218652, 47: 241587, 48: 266806, 49: 294530, 50: 325000,
    51: 358478, 52: 395253, 53: 435640, 54: 479982, 55: 528656,
    56: 582073, 57: 640648, 58: 704980, 59: 775497, 60: 858822,
    61: 973598, 62: 1030523, 63: 1132364, 64: 1243956, 65: 1366211,
    66: 1500266, 67: 1646789, 68: 1807388, 69: 1983211, 70: 2175702,
    71: 3857490, 72: 5539279, 73: 7221067, 74: 8902856, 75: 10584644,
    76: 34958287, 77: 38667739, 78: 42377192, 79: 46086644, 80: 49796096,
    81: 69149957, 82: 73172858, 83: 77195758, 84: 81218659, 85: 85241560,
}


def xp_remaining(level, xp):
    """XP left before the next level, matching the in-game XP bar denominator."""
    level = int(level)
    need = CHARACTER_XP.get(level)
    return None if need is None or level >= max(CHARACTER_XP) else max(0, need - int(xp))



def exam_name(exam):
    return {'chunin': 'Chunin', 'jounin': 'Jounin', 'special': 'Special Jounin',
            'tutor': 'Senior Ninja Tutor'}.get(exam, exam.title())


def connect(username, password):
    client = SageClient()
    client.login(username, password)
    characters = client.characters()
    if not characters:
        raise ValueError('Login berhasil, tetapi akun belum memiliki karakter')
    client.load_character(characters[0]['id'])
    return MissionRunner(client)


class MissionApp:
    def __init__(self, root, connector=connect, loop_runner=run_loop, exam_runner=ExamRunner, hunt_runner=hunt_loop,
                 auto_runner=eudemon_auto):
        self.root, self.connector, self.loop_runner, self.exam_runner, self.hunt_runner, self.auto_runner = (
            root, connector, loop_runner, exam_runner, hunt_runner, auto_runner)
        self.game = None
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.busy = self.running = self.closing = False
        self._credentials = None
        self._resume = None
        self._relogin_attempts = 0
        self._relogin_scheduled = False
        self._relogin_attempts = 0
        self.selected = None
        self.level_hint = ''
        root.title('Ninja Sage · Mission Runner')
        root.geometry('1060x920')
        root.minsize(900, 650)
        root.configure(background='#101722')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#101722')
        style.configure('TLabel', background='#101722', foreground='#e5edf5', font=('Segoe UI', 10))
        style.configure('Title.TLabel', font=('Segoe UI', 22, 'bold'))
        style.configure('Muted.TLabel', foreground='#a7b7ca')
        style.configure('TButton', padding=(14, 8), font=('Segoe UI', 10))
        style.configure('TRadiobutton', background='#101722', foreground='#e5edf5', padding=8)
        style.configure('Treeview', rowheight=30, font=('Segoe UI', 10))
        style.configure('Treeview.Heading', font=('Segoe UI', 10, 'bold'))
        outer = ttk.Frame(root, padding=24)
        outer.pack(fill='both', expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(6, weight=1)
        ttk.Label(outer, text='MISSION RUNNER', style='Title.TLabel').grid(row=0, sticky='w')
        ttk.Label(outer, text='Ninja Sage API · login, pilih mission, jalankan dan pantau hasil', style='Muted.TLabel').grid(row=1, sticky='w', pady=(2, 16))
        self.login_frame = ttk.Frame(outer)
        self.login_frame.grid(row=2, sticky='ew', pady=(0, 16))
        self.username, self.password = tk.StringVar(), tk.StringVar()
        saved_user, saved_secret = load_saved_login()
        self.username.set(saved_user)
        self.password.set(saved_secret)
        if saved_user and saved_secret:
            self._credentials = (saved_user, saved_secret)
        ttk.Label(self.login_frame, text='Username').grid(row=0, column=0, sticky='w')
        ttk.Label(self.login_frame, text='Password').grid(row=0, column=1, sticky='w', padx=12)
        self.user_entry = ttk.Entry(self.login_frame, textvariable=self.username, width=28)
        self.user_entry.grid(row=1, column=0, sticky='ew')
        self.password_entry = ttk.Entry(self.login_frame, textvariable=self.password, show='*', width=28)
        self.password_entry.grid(row=1, column=1, padx=12)
        self.password_entry.bind('<Return>', lambda event: self.login())
        self.login_button = ttk.Button(self.login_frame, text='Masuk', command=self.login)
        self.login_button.grid(row=1, column=2)
        ttk.Label(self.login_frame, text='Password dan sesi hanya digunakan di memori.', style='Muted.TLabel').grid(row=2, columnspan=3, sticky='w', pady=(7, 0))
        account = ttk.Frame(outer)
        account.grid(row=3, sticky='ew', pady=(0, 16))
        account.columnconfigure(1, weight=1)
        self.character_choice = ttk.Combobox(account, state='disabled', width=28)
        self.character_choice.grid(row=0, column=0, sticky='w')
        self.character_choice.bind('<<ComboboxSelected>>', self.change_character)
        self.profile_text = tk.StringVar(value='Belum masuk')
        ttk.Label(account, textvariable=self.profile_text).grid(row=0, column=1, padx=14, sticky='w')
        self.logout_button = ttk.Button(account, text='Keluar akun', command=self.logout)
        self.logout_button.grid(row=0, column=2)
        controls = ttk.Frame(outer)
        controls.grid(row=4, sticky='ew')
        controls.columnconfigure(1, weight=1)
        ttk.Label(controls, text='Kategori').grid(row=0, column=0, sticky='w')
        ttk.Label(controls, text='Mission').grid(row=0, column=1, padx=14, sticky='w')
        self.grade = tk.StringVar(value='C')
        self.grade_choice = ttk.Combobox(controls, textvariable=self.grade, state='disabled', width=13)
        self.grade_choice.grid(row=1, column=0, sticky='w')
        self.grade_choice.bind('<<ComboboxSelected>>', lambda event: self.refresh_missions())
        self.mission_text = tk.StringVar(value='Masuk untuk melihat mission')
        self.mission_choice = ttk.Menubutton(controls, textvariable=self.mission_text, direction='below', takefocus=True)
        self.mission_choice.grid(row=1, column=1, padx=(14, 0), sticky='ew')
        self.mission_menu = tk.Menu(self.mission_choice, tearoff=False)
        self.mission_choice.configure(menu=self.mission_menu)
        self.reason = tk.StringVar()
        ttk.Label(controls, textvariable=self.reason, style='Muted.TLabel', wraplength=900).grid(row=2, columnspan=2, sticky='w', pady=7)
        loops = ttk.Frame(outer)
        loops.grid(row=5, sticky='ew', pady=16)
        loops.columnconfigure(3, weight=1)
        self.mode = tk.StringVar(value='3')
        self.mode_buttons = []
        for i, (label, value) in enumerate((('Sekali (1x)', '1'), ('Loop 3x', '3'), ('Loop 10x', '10'), ('Until Stop', 'until'))):
            button = ttk.Radiobutton(loops, text=label, variable=self.mode, value=value)
            button.grid(row=0, column=i)
            self.mode_buttons.append(button)
        self.start_button = ttk.Button(loops, text='▶ Start', command=self.start)
        self.start_button.grid(row=0, column=4, padx=8)
        self.stop_button = ttk.Button(loops, text='■ Stop', command=self.request_stop)
        self.stop_button.grid(row=0, column=5)
        exam = ttk.Frame(loops)
        exam.grid(row=1, column=0, columnspan=6, sticky='w', pady=(12, 0))
        ttk.Label(exam, text='Exam').grid(row=0, column=0, sticky='w')
        self.exam_kind = tk.StringVar(value='Chunin')
        self.exam_kind_choice = ttk.Combobox(exam, textvariable=self.exam_kind, values=('Chunin', 'Jounin', 'Special Jounin', 'Senior Ninja Tutor'), state='readonly', width=18)
        self.exam_kind_choice.grid(row=0, column=1, padx=(8, 16))
        self.exam_kind_choice.bind('<<ComboboxSelected>>', lambda event: self.render_exam_stages())
        ttk.Label(exam, text='Stage').grid(row=0, column=2, sticky='w')
        self.exam_stage = tk.StringVar(value='Stage 1')
        self.exam_stage_choice = ttk.Combobox(exam, textvariable=self.exam_stage, values=[f'Stage {i}' for i in range(1, 6)], state='readonly', width=10)
        self.exam_stage_choice.grid(row=0, column=3, padx=8)
        ttk.Label(exam, text='Class').grid(row=1, column=0, sticky='w', pady=(6, 0))
        self.exam_class = tk.StringVar(value=list(SPECIAL_CLASSES)[0])
        self.exam_class_choice = ttk.Combobox(exam, textvariable=self.exam_class, values=tuple(SPECIAL_CLASSES), state='readonly', width=22)
        self.exam_class_choice.grid(row=1, column=1, padx=(8, 16), pady=(6, 0))
        self.exam_button = ttk.Button(exam, text='Auto Exam', command=self.auto_exam)
        self.exam_button.grid(row=0, column=4)
        self.render_exam_stages()
        hunt = ttk.Frame(loops)
        hunt.grid(row=2, column=0, columnspan=6, sticky='w', pady=(8, 0))
        ttk.Label(hunt, text='Hunt').grid(row=0, column=0, sticky='w')
        self.hunt_source = tk.StringVar(value='Hunting House')
        self.hunt_source_choice = ttk.Combobox(hunt, textvariable=self.hunt_source, values=('Hunting House', 'Eudemon'), state='readonly', width=14)
        self.hunt_source_choice.grid(row=0, column=1, padx=(8, 16))
        self.hunt_source_choice.bind('<<ComboboxSelected>>', lambda event: self.load_hunt_targets())
        self.hunt_options = []
        self.hunt_target = tk.StringVar(value='Belum dimuat')
        self.hunt_target_choice = ttk.Combobox(hunt, textvariable=self.hunt_target, state='readonly', width=52)
        self.hunt_target_choice.grid(row=0, column=2, padx=(0, 8))
        self.hunt_button = ttk.Button(hunt, text='Hunt', command=self.auto_hunt)
        self.hunt_button.grid(row=0, column=3)
        self.auto_button = ttk.Button(hunt, text='Auto Eudemon', command=self.auto_hunt_eudemon)
        self.auto_button.grid(row=0, column=4, padx=(8, 0))
        logs = ttk.Frame(outer)
        logs.grid(row=6, sticky='nsew')
        logs.rowconfigure(1, weight=1)
        logs.columnconfigure(0, weight=1)
        header = ttk.Frame(logs)
        header.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0, 8))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text='LOG PER CLEAR', font=('Segoe UI', 11, 'bold')).grid(row=0, column=0, sticky='w')
        ttk.Button(header, text='Bersihkan Log', command=self.clear_log).grid(row=0, column=1, sticky='e')
        columns = ('clear', 'mission', 'seconds', 'xpGain', 'goldGain', 'level', 'xp', 'gold')
        self.table = ttk.Treeview(logs, columns=columns, show='headings', height=6)
        for key, label, width in zip(columns, ('Clear', 'Mission', 'Detik API', '+XP', '+Gold', 'Level', 'Sisa XP', 'Saldo gold'), (50, 260, 95, 75, 75, 60, 100, 100)):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=45, anchor='w' if key == 'mission' else 'e', stretch=key in ('mission', 'gold'))
        self.table.grid(row=1, sticky='nsew')
        scrollbar = ttk.Scrollbar(logs, orient='vertical', command=self.table.yview)
        scrollbar.grid(row=1, column=1, sticky='ns')
        self.table.configure(yscrollcommand=scrollbar.set)
        ttk.Label(logs, text='Stop menunggu mission aktif dan verifikasi server selesai. Efek battle yang belum didukung dikunci sebelum Start.', style='Muted.TLabel', wraplength=970).grid(row=2, sticky='w', pady=(8, 0))
        self.status = tk.StringVar(value='Masukkan akun untuk mulai. Mission tidak berjalan otomatis setelah login.')
        status_frame = ttk.Frame(outer)
        status_frame.grid(row=7, sticky='ew', pady=(8, 0))
        status_frame.columnconfigure(0, weight=1)
        self.status_text = tk.Text(status_frame, height=4, wrap='word', relief='flat', borderwidth=0,
                                   background='#161f2b', foreground='#e5edf5', insertbackground='#e5edf5',
                                   selectbackground='#31537a', font=('Consolas', 9))
        self.status_text.grid(row=0, column=0, sticky='nsew')
        status_scroll = ttk.Scrollbar(status_frame, orient='vertical', command=self.status_text.yview)
        status_scroll.grid(row=0, column=1, sticky='ns')
        self.status_text.configure(yscrollcommand=status_scroll.set)
        self.status_text.insert('end', self.status.get() + '\n')
        self.status_text.configure(state='disabled')
        self.status.trace_add('write', self._append_status)
        self.spinner = ttk.Progressbar(outer, mode='indeterminate')
        self.spinner.grid(row=8, sticky='ew', pady=(4, 0))
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.update_controls()
        root.after(100, self.poll)

    def launch(self, operation, event):
        if self.busy:
            return
        self.busy = True
        self.spinner.start(12)
        self.update_controls()
        def worker():
            try:
                self.events.put((event, operation()))
            except ValueError as error:
                self.events.put(('error', str(error)))
            except Exception as error:
                self.events.put(('error', f'Operasi gagal ({type(error).__name__}): {str(error)[:200]}. Tidak dicoba ulang.'))
        threading.Thread(target=worker, daemon=False).start()

    def login(self):
        if self.busy:
            return
        user, secret = self.username.get().strip(), self.password.get()
        self.password.set('')
        if not user or not secret:
            self.status.set('Isi username dan password terlebih dahulu.')
            return
        self._credentials = (user, secret)
        self._relogin_attempts = 0
        self.status.set('Login dan memuat profil serta katalog battle...')
        def operation():
            nonlocal secret
            try:
                return self.connector(user, secret)
            finally:
                secret = ''
        self.launch(operation, 'connected')

    def logout(self):
        if self.busy:
            return
        self.game = self.selected = None
        self.hunt_options = []
        self.hunt_target_choice.configure(values=())
        self.hunt_target.set('Belum dimuat')
        self.character_choice.set('')
        self.profile_text.set('Belum masuk')
        self.mission_menu.delete(0, 'end')
        self.level_hint = ''
        self.mission_text.set('Masuk untuk melihat mission')
        self.reason.set('')
        self.login_frame.grid()
        self.status.set('Sesi lokal dibuang.')
        self.update_controls()

    def change_character(self, event=None):
        if self.busy or not self.game:
            return
        client = self.game.client
        identifier = client._characters[self.character_choice.current()]['id']
        def operation():
            self.game.usable = False
            client.load_character(identifier)
            return MissionRunner(client)
        self.launch(operation, 'connected')

    def render_profile(self, *, prefer_ready=False):
        c = self.game.character
        left = xp_remaining(c['character_level'], c['character_xp'])
        self.profile_text.set(f"Lv {c['character_level']} · Sisa XP {'MAX' if left is None else format(left, ',')} · Gold {c['character_gold']:,}")
        rows = self.game.client._characters
        self.character_choice.configure(values=[f"{r['name']} · {r['id']}" for r in rows])
        for i, row in enumerate(rows):
            if str(row['id']) == str(c['character_id']):
                self.character_choice.current(i)
                break
        self.refresh_missions(prefer_ready=prefer_ready)

    def refresh_missions(self, *, prefer_ready=False):
        if not self.game:
            return
        profile = self.game.client.character
        level = int(profile['character_data']['character_level']) if profile else None
        categories = {}
        for mission in self.game.missions:
            can_pick = level is not None and int(mission['level']) <= level
            try:
                blocked = self.game.reason(mission) if can_pick else None
            except Exception:
                blocked = 'Profil atau mission tidak dapat diperiksa'
            categories.setdefault(mission['grade'].upper(), []).append((mission, blocked))
        self.grade_choice.configure(values=sorted(categories))
        grade = self.grade.get()
        if grade not in categories:
            grade = 'C' if 'C' in categories else min(categories, default='')
        ready = [key for key, rows in categories.items() if any(reason == '' for _, reason in rows)]
        if prefer_ready and ready and grade not in ready:
            grade = ready[0]
        self.grade.set(grade)
        rows = categories.get(grade, [])
        next_level = min((int(m['level']) for m, blocked in rows if blocked is None), default=None)
        self.level_hint = ''
        if level is None:
            self.level_hint = 'Profil karakter belum aktif.'
        elif next_level is not None:
            self.level_hint = f'Misi mulai Lv {next_level} belum terbuka untuk karakter Lv {level}.'
        self.mission_menu.delete(0, 'end')
        done = set()
        for mission, blocked in rows:
            label = f"Lv {mission['level']} · {mission['name']}"
            if blocked is None:
                self.mission_menu.add_command(label=f'{label} [Belum terbuka]', state='disabled')
            elif self.game.daily_done(mission):
                done.add(mission['id'])
                self.mission_menu.add_command(label=f'{label} [Selesai hari ini]', state='disabled')
            else:
                self.mission_menu.add_command(label=f'[Terkunci] {label}' if blocked else label,
                                              command=lambda m=mission, reason=blocked: self.choose_mission(m, reason))
        choices = [(m, blocked) for m, blocked in rows if blocked is not None and m['id'] not in done]
        preferred = [row for row in choices if not row[1]] or choices
        selected_id = (self.selected or {}).get('id')
        self.choose_mission(*next((row for row in preferred if row[0]['id'] == selected_id),
                                 next(iter(preferred), (None, ''))))

    def start_pipeline(self):
        """TP (premium slots skipped) -> Auto Eudemon up to Lv 80 -> grade-A Lv 60 Until Stop."""
        if not self.game or self.busy:
            return
        game = self.game
        tp = tp_missions(game.missions, game.daily_done)
        mission = pick_a60(game.missions)
        blocked = game.reason(mission) if mission else 'Mission grade A level 60 tidak ada di katalog'
        if mission and not blocked:
            self.grade.set('A')
            self.refresh_missions(prefer_ready=True)
            self.choose_mission(mission, blocked)
        self.mode.set('until')
        steps = []
        if tp:
            steps.append(f'{len(tp)} misi TP')
        steps.append('Auto Eudemon s/d Lv 80')
        if mission and not blocked:
            steps.append(f"{mission['name']} (A Lv 60) Until Stop")
        self.stop_event.clear()
        self.running = True
        self.status.set('Urutan otomatis: ' + ' → '.join(steps) + '...')
        target = mission if mission and not blocked else None

        def operation():
            emit = lambda kind, data: self.events.put((kind, data))
            result = {'tp': 0, 'eudemon': 0, 'mission': 0, 'stopped': False}
            for row in tp:
                if self.stop_event.is_set():
                    break
                emit('status', f"TP: {row['name']} (Lv {row['level']})...")
                try:
                    summary = run_loop(self.game, row, 1, self.stop_event, emit, missions=[])
                except ValueError as error:
                    if not self.game.usable:
                        raise
                    emit('status', f"TP {row['name']} dilewati: {error}")
                    continue
                result['tp'] += summary.get('completed', 0)
            if not self.stop_event.is_set():
                emit('status', 'Tahap TP selesai. Mulai Auto Eudemon sampai Lv 80...')
                try:
                    hunt = eudemon_auto(self.game, self.stop_event, emit, max_level=80, wait_reset=False)
                    result['eudemon'] = hunt.get('completed', 0)
                except ValueError as error:
                    if not self.game.usable:
                        raise
                    emit('status', f"Auto Eudemon berhenti: {error}")
            if not self.stop_event.is_set() and target is not None:
                emit('status', f"Auto Eudemon selesai. Lanjut {target['name']} Until Stop...")
                result['mission'] = run_loop(self.game, target, None, self.stop_event, emit).get('completed', 0)
            result['stopped'] = self.stop_event.is_set()
            return result

        self.launch(operation, 'pipeline_done')

    def choose_mission(self, mission, blocked):
        self.selected = mission if not blocked else None
        if mission:
            self.mission_text.set(f"Lv {mission['level']} · {mission['name']}")
            message = f'Terkunci: {blocked}.' if blocked else 'Mission siap.'
        else:
            self.mission_text.set('Lihat daftar mission')
            message = '' if self.level_hint else 'Katalog tidak memuat mission untuk ditampilkan.'
        self.reason.set(f'{message} {self.level_hint}'.strip())
        self.update_controls()

    def start(self):
        if self.busy or not self.game or not self.selected:
            return
        self._resume = None
        game, mission = self.game, self.selected
        blocked = game.reason(mission)
        if blocked:
            self.refresh_missions()
            self.status.set(f'Start dibatalkan: {blocked}')
            return
        mode = self.mode.get()
        count = {'1': 1, '3': 3, '10': 10, 'until': None}.get(mode)
        if mode not in ('1', '3', '10', 'until'):
            return
        self.stop_event.clear()
        self.running = True
        alternatives = []
        if mode == 'until':
            level = int(game.character['character_level'])
            alternatives = [m for m in game.missions
                            if m['grade'].upper() == mission['grade'].upper() and int(m['level']) <= level
                            and m['id'] != mission['id'] and not game.reason(m)]
        self.status.set(f"Menyiapkan {mission['name']}...")
        def operation():
            return self.loop_runner(self.game, mission, count, self.stop_event,
                                    lambda kind, data: self.events.put((kind, data)), missions=alternatives)
        self.launch(operation, 'finished')

    def render_exam_stages(self):
        total = {'Special Jounin': 13, 'Senior Ninja Tutor': 6}.get(self.exam_kind.get(), 5)
        self.exam_stage_choice.configure(values=[f'Stage {i}' for i in range(1, total + 1)])
        if int(self.exam_stage.get().split()[-1]) > total:
            self.exam_stage.set(f'Stage {total}')
        self.exam_class_choice.configure(state='readonly' if self.exam_kind.get() == 'Special Jounin' and not self.busy else 'disabled')

    def auto_exam(self):
        if self.busy or not self.game:
            return
        exam = {'Chunin': 'chunin', 'Jounin': 'jounin', 'Special Jounin': 'special',
                'Senior Ninja Tutor': 'tutor'}[self.exam_kind.get()]
        try:
            stage = int(self.exam_stage.get().split()[-1])
        except ValueError:
            return
        class_skill = SPECIAL_CLASSES[self.exam_class.get()] if exam == 'special' else None
        client = self.game.client

        def operation():
            result = self.exam_runner(client).run(exam, stage, lambda kind, data: self.events.put((kind, data)), class_skill)
            # Promotion/rank rewards change the profile; reload before enabling Start again.
            try:
                client.load_character(client.character['character_data']['character_id'])
            except ValueError:
                pass
            return result

        self.status.set(f'Memeriksa {self.exam_kind.get()} exam...')
        self.launch(operation, 'exam_done')

    def load_hunt_targets(self):
        if self.busy or not self.game:
            return
        game, source = self.game, self.hunt_source.get()
        def operation():
            try:
                targets = game.hunting_targets() if source == 'Hunting House' else game.eudemon_targets()
                return {'targets': targets}
            except ValueError as error:
                return {'targets': [], 'error': str(error)}
        self.status.set(f'Membaca target {source}...')
        self.launch(operation, 'hunt_targets')

    def auto_hunt(self):
        if self.busy or not self.game:
            return
        index = self.hunt_target_choice.current()
        if not 0 <= index < len(self.hunt_options):
            return
        target = self.hunt_options[index]
        self.stop_event.clear()
        self.running = True
        if isinstance(target.get('material'), int):
            self.status.set(f"Berburu {hunt_label(target)} · Kari Badge {target['material']}x, butuh {target.get('cost', 5)}x...")
        else:
            self.status.set(f"Berburu {hunt_label(target)}...")
        operation = lambda: self.hunt_runner(self.game, target, self.stop_event,
                                             lambda kind, data: self.events.put((kind, data)))
        self._resume = {'operation': operation, 'event': 'hunt_done'}
        self.launch(operation, 'hunt_done')

    def refresh_hunt_labels(self):
        if not self.hunt_options:
            return
        index = self.hunt_target_choice.current()
        self.hunt_target_choice.configure(values=[hunt_label(t) for t in self.hunt_options])
        if 0 <= index < len(self.hunt_options):
            self.hunt_target_choice.current(index)
            self.hunt_target.set(hunt_label(self.hunt_options[index]))
        elif self.hunt_options:
            self.hunt_target_choice.current(0)
            self.hunt_target.set(hunt_label(self.hunt_options[0]))

    def auto_hunt_eudemon(self):
        if self.busy or not self.game:
            return
        self.stop_event.clear()
        self.running = True
        self.hunt_source.set('Eudemon')
        self.status.set('Auto Eudemon: mulai dari boss level terendah...')
        operation = lambda: self.auto_runner(self.game, self.stop_event,
                                             lambda kind, data: self.events.put((kind, data)))
        self._resume = {'operation': operation, 'event': 'auto_done'}
        self.launch(operation, 'auto_done')

    def resume_after_login(self):
        if not self._resume or not self.game or not self.game.usable or self.busy:
            return
        resume = self._resume
        self._resume = None
        self.status.set('Sesi pulih; melanjutkan operasi yang terputus...')
        self.running = True
        self.launch(resume['operation'], resume['event'])

    def _schedule_relogin(self):
        if self._relogin_scheduled or not self._credentials:
            return
        self._relogin_scheduled = True
        delay = 10
        self.status.set(self.status.get() + f' Login ulang otomatis dalam {delay} detik...')
        self.root.after(delay * 1000, self.auto_relogin)

    def auto_relogin(self):
        self._relogin_scheduled = False
        if self.busy:
            self.root.after(2000, self.auto_relogin)
            return
        if not self._credentials:
            self.status.set('Sesi berakhir dan kredensial tidak tersimpan; login manual.')
            return
        if self._relogin_attempts >= 5:
            self._resume = None
            self.status.set('Login ulang otomatis gagal 5x; login manual, lalu Start lagi.')
            return
        self._relogin_attempts += 1
        user, secret = self._credentials
        self.status.set(f'Login ulang otomatis ({self._relogin_attempts}/5) setelah sesi berakhir...')
        self.launch(lambda: self.connector(user, secret), 'connected')

    def request_stop(self):
        if self.running:
            self.stop_event.set()
            self.status.set('Stop diminta — menunggu hasil mission aktif dan verifikasi akhir...')
            self.update_controls()

    def close(self):
        if not self.busy:
            self.root.destroy()
            return
        self.closing = True
        self.request_stop()
        self.status.set('Menutup setelah operasi aktif dan verifikasi selesai...')

    def update_controls(self):
        idle = not self.busy
        for widget in (self.login_button, self.user_entry, self.password_entry):
            widget.configure(state='normal' if idle else 'disabled')
        self.logout_button.configure(state='normal' if idle and self.game else 'disabled')
        self.character_choice.configure(state='readonly' if idle and self.game else 'disabled')
        self.grade_choice.configure(state='readonly' if idle and self.game else 'disabled')
        self.mission_choice.configure(state='normal' if idle and self.mission_menu.index('end') is not None else 'disabled')
        for button in self.mode_buttons:
            button.configure(state='normal' if idle else 'disabled')
        for widget in (self.exam_kind_choice, self.exam_stage_choice):
            widget.configure(state='readonly' if idle and self.game else 'disabled')
        self.exam_class_choice.configure(state='readonly' if idle and self.game and self.exam_kind.get() == 'Special Jounin' else 'disabled')
        self.hunt_source_choice.configure(state='readonly' if idle and self.game else 'disabled')
        self.hunt_target_choice.configure(state='readonly' if idle and self.game and self.hunt_options else 'disabled')
        self.hunt_button.configure(state='normal' if idle and self.game and self.hunt_options else 'disabled')
        self.auto_button.configure(state='normal' if idle and self.game else 'disabled')
        self.exam_button.configure(state='normal' if idle and self.game else 'disabled')
        ready = idle and self.game and self.selected and self.game.usable
        self.start_button.configure(state='normal' if ready else 'disabled')
        self.stop_button.configure(state='normal' if self.running and not self.stop_event.is_set() else 'disabled')

    def clear_log(self):
        self.table.delete(*self.table.get_children())
        self.status.set('Log dibersihkan.')

    def _append_status(self, *args):
        self.status_text.configure(state='normal')
        self.status_text.insert('end', self.status.get() + '\n')
        self.status_text.see('end')
        self.status_text.configure(state='disabled')

    def poll(self):
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == 'status':
                    self.status.set(data)
                    continue
                if kind == 'exam_stage':
                    c = self.game.character if self.game else {}
                    self.table.insert('', 'end', values=('-', f"{exam_name(data['exam'])} Stage {data['stage']}", '-', '-', '-',
                                                         c.get('character_level', ''), '', c.get('character_gold', '')))
                    self.table.yview_moveto(1)
                    continue
                if kind == 'auto_targets':
                    self.hunt_source.set('Eudemon')
                    self.hunt_options = data
                    self.refresh_hunt_labels()
                    continue
                if kind == 'hunt':
                    suffix = f" (sisa {data['remaining']}x)" if isinstance(data.get('remaining'), int) else ''
                    self.table.insert('', 'end', values=(data['hunt'], f"Hunt · {data['name']}{suffix}", '-',
                                                         data.get('xpGained', ''), data.get('goldGained', ''),
                                                         data['level'], '', data['gold']))
                    self.refresh_hunt_labels()
                    self.table.yview_moveto(1)
                    continue
                if kind == 'hunt_targets':
                    targets = data.get('targets', []) if isinstance(data, dict) else data
                    error = data.get('error') if isinstance(data, dict) else None
                    self.hunt_options = targets
                    self.hunt_target_choice.configure(values=[hunt_label(t) for t in targets])
                    self.hunt_target.set(hunt_label(targets[0]) if targets else 'Tidak ada target')
                    self.busy = self.running = False
                    self.spinner.stop()
                    self.update_controls()
                    if not targets:
                        self.status.set(f'Login berhasil; target hunting belum bisa dimuat: {error or "tidak ada target dari server"}. Ganti sumber untuk coba lagi.')
                        self.resume_after_login()
                        continue
                    material = targets[0].get('material')
                    if isinstance(material, int):
                        self.status.set(f'{len(targets)} target Hunting House dimuat · Kari Badge {material}x (Easy 5, Hard 10 per berburu).')
                    else:
                        self.status.set(f'{len(targets)} target Eudemon dimuat · total sisa {sum(t.get("tries", 0) for t in targets)}x.')
                    self.resume_after_login()
                    continue
                if kind == 'clear':
                    left = xp_remaining(data['level'], data['xp'])
                    self.table.insert('', 'end', values=(data['clear'], data['name'], data['clearSeconds'], data['xpGained'], data['goldGained'], data['level'], 'MAX' if left is None else f'{left:,}', data['gold']))
                    self.table.yview_moveto(1)
                    continue
                uncertain_mission = kind == 'error' and self.running and self.game and not self.game.usable
                self.busy = self.running = False
                self.spinner.stop()
                if kind == 'connected':
                    self.game = data
                    self._relogin_attempts = 0
                    if self._credentials:
                        save_login(*self._credentials)
                    self.login_frame.grid_remove()
                    self.render_profile(prefer_ready=True)
                    if self._resume:
                        self.resume_after_login()
                    else:
                        self.start_pipeline()
                elif kind == 'exam_done':
                    self.render_profile(prefer_ready=True)
                    name = exam_name(data['exam'])
                    mapping = {0: 'terkunci', 1: 'terbuka', 2: 'selesai'}
                    board = ', '.join(f"S{i + 1}:{mapping.get(s, s)}" for i, s in enumerate(data['statuses']))
                    if data['promoted']:
                        message = f"{name} selesai · gelar diambil"
                    elif data['completed']:
                        message = f"{name} · {len(data['completed'])} stage diproses (stage {', '.join(map(str, data['completed']))})"
                    else:
                        message = f"{name} stage {data['stage']} sudah selesai sebelumnya; pilih stage berikutnya atau Stage {len(data['statuses'])}"
                    self.status.set(f"{message} · {board}.")
                elif kind == 'auto_done':
                    self.render_profile()
                    if data.get('reason'):
                        message = f"Auto Eudemon berhenti · {data['completed']} berburu · +{data['xpGained']:,} XP, +{data['goldGained']:,} gold. {data['reason']}"
                    elif data['completed']:
                        message = (f"Auto Eudemon selesai · {data['completed']} berburu · +{data['xpGained']:,} XP, "
                                   f"+{data['goldGained']:,} gold.")
                        if data['stopped']:
                            message += ' Dihentikan.'
                    else:
                        message = 'Auto Eudemon berhenti tanpa berburu; lihat status terakhir.'
                    self.status.set(message)
                elif kind == 'pipeline_done':
                    self.render_profile()
                    if data.get('stopped'):
                        self.status.set(f"Pipeline dihentikan · TP {data['tp']} · Eudemon {data['eudemon']} · Misi {data['mission']} clear.")
                    else:
                        self.status.set(f"Pipeline selesai · TP {data['tp']} · Eudemon {data['eudemon']} · Misi {data['mission']} clear.")
                elif kind == 'hunt_done':
                    self.render_profile()
                    if data['completed']:
                        message = (f"Hunting selesai · {data['completed']} berburu · +{data['xpGained']:,} XP, "
                                   f"+{data['goldGained']:,} gold.")
                        if data['stopped']:
                            message += ' Dihentikan.'
                        elif data.get('error'):
                            message += f" Berhenti: {data['error']}"
                    else:
                        message = f"Hunting gagal (0 berburu) · {data.get('error') or 'tidak ada hasil dari server'}."
                    self.status.set(message)
                elif kind == 'finished':
                    self.render_profile()
                    if data.get('exhausted') and not data['stopped']:
                        self.status.set(f"Berhenti · server menolak masuk misi · {data['completed']} clear terkonfirmasi. Cek sesi/akun di klien resmi.")
                    else:
                        self.status.set(f"{'Dihentikan' if data['stopped'] else 'Selesai'} · {data['completed']} clear terkonfirmasi.")
                else:
                    if uncertain_mission:
                        data += '. Jangan ulang misi. Cek status misi, XP, dan gold di klien resmi.'
                    self.status.set(data)
                    lowered = data.lower()
                    if ('login ulang' in data or 'Profil berubah' in data or 'Sesi misi terkunci' in data
                            or 'timeout' in lowered or 'timed out' in lowered
                            or (self.game and not self.game.usable)):
                        self._schedule_relogin()
                    if self.game:
                        try:
                            if self.game.client.character:
                                self.render_profile()
                            else:
                                self.profile_text.set('Profil karakter belum aktif')
                                self.refresh_missions()
                        except Exception:
                            pass
                if kind in ('finished', 'exam_done', 'hunt_done', 'auto_done') and self.game and self.game.usable:
                    self._resume = None
                if kind != 'connected' and self.game and not getattr(self.game, 'usable', True):
                    self._schedule_relogin()
                self.update_controls()
            except Exception as error:
                self.busy = self.running = False
                self.spinner.stop()
                self.status.set(f'Kesalahan internal ({type(error).__name__}); kontrol diaktifkan kembali. Coba lagi.')
                try:
                    self.update_controls()
                except Exception:
                    pass
        if self.closing:
            self.root.destroy()
            return
        self.root.after(100, self.poll)

def main():
    root = tk.Tk()
    MissionApp(root)
    root.mainloop()


if __name__ == '__main__':
    main()
