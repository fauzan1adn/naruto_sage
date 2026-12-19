"""Ninja Sage mission execution and cooperative loop; no automatic RPC retries."""

import base64
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlparse

from curl_cffi import requests

from sage_api import RateLimited, RequestTimeout, call, is_rate_limited, load_asset, load_library, load_missions
from sage_battle import plan_battle, simulate

START_METHOD = 'fuibT2JjslH3Bop4.V6O6ozj6VApW'
FINISH_METHOD = 'fuibT2JjslH3Bop4.MEdycJA0XtIK'

# TP missions reset server-side once per day; the server gives no status, so track local clears.
DAILY_GRADES = {'tp'}
CLEARS_PATH = Path(__file__).with_name('daily-clears.json')


def reset_date(now=None):
    """The 'game day' flips at RESET_HOUR; before it, yesterday's daily state still applies."""
    now = now or datetime.now()
    day = now.date()
    return day - timedelta(days=1) if now.hour < RESET_HOUR else day


def load_daily_clears():
    try:
        data = json.loads(CLEARS_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_daily_clears(data):
    try:
        CLEARS_PATH.write_text(json.dumps(data, indent=1), encoding='utf-8')
    except OSError:
        pass


class MissionUnavailable(ValueError):
    """Server refused entry before any battle started; safe to retry."""

    def __init__(self, message, rate_limited=False):
        super().__init__(message)
        self.rate_limited = rate_limited


RETRY_DELAY = 8
MAX_ATTEMPTS = 3
RATE_LIMIT_DELAY = 60
RATE_LIMIT_MAX = 600
# Daily resets (TP missions etc.) happen at this local hour, not midnight.
RESET_HOUR = int(os.environ.get('NH_RESET_HOUR', '14'))
# A short pause between clears keeps the sustained request rate under the server limit.
MISSION_GAP = max(0, int(os.environ.get('NH_MISSION_GAP', '5')))

# Hunting House / Eudemon Garden, taken from the inspected client and Battle.as.
GAMEDATA_URL = 'https://ns-assets.ninjasage.id/static/lib/gamedata.bin'
HUNTING_GET = '6w9FD5b8kCLXnjJx.W7zr7ibEo1oo'
HUNTING_START = '6w9FD5b8kCLXnjJx.YJnehZL7yHr8'
HUNTING_FINISH = '6w9FD5b8kCLXnjJx.0HexSxz1cWHM'
EUDEMON_GET = 'GNxtbr40DTfVVzci.pVRcjs55z9uP'
EUDEMON_START = 'GNxtbr40DTfVVzci.RyC3uUaQgYvm'
EUDEMON_FINISH = 'GNxtbr40DTfVVzci.woRENzcRDAAK'
HUNT_MAX = 40


def _is_rate_limited(value):
    """Server throttling shows up as 429 / 'rate limit' anywhere in the rejection."""
    return is_rate_limited(value)


def _text(value):
    """AMF may deliver strings as ByteArray; normalize for hashing and display."""
    if hasattr(value, 'getvalue'):
        value = value.getvalue()
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value).decode('utf-8', 'replace')
    return '' if value is None else str(value)


def hunt_label(target):
    """Combobox/status label; Eudemon remaining tries are shown live."""
    if 'tries' in target:
        return f"{target['name']} · sisa {target['tries']}x"
    return target['name']


def load_eudemon_bosses():
    for row in load_asset(GAMEDATA_URL):
        if isinstance(row, dict) and row.get('id') == 'eudemon':
            return [b for b in (row.get('data') or {}).get('bosses', [])
                    if isinstance(b, dict) and isinstance(b.get('id'), list) and b['id']]
    return []


class MissionRunner:
    def __init__(self, client):
        if client.character is None:
            raise ValueError('Pilih karakter terlebih dahulu')
        self.client = client
        self.usable = True
        self.missions = load_missions()
        base = 'https://ns-assets.ninjasage.id/static/lib/'
        names = ('enemy', 'skills', 'skill-effect', 'weapon-effect', 'back_item-effect', 'accessory-effect')
        self.assets = {name: {row['skill_id'] if name == 'skill-effect' else row['id']: row
                              for row in load_asset(base + name + '.bin')} for name in names}
        self.assets['library'] = {row['id']: row for row in load_library()}
        self.assets['set-effect'] = load_asset(base + 'set-effect.bin')
        self._skill_sizes = {}

    @property
    def character(self):
        return self.client.character['character_data']

    def _daily(self):
        if not hasattr(self, '_daily_cache'):
            self._daily_cache = load_daily_clears()
        return self._daily_cache

    def daily_done(self, mission):
        if str(mission.get('grade', '')).lower() not in DAILY_GRADES:
            return False
        key = f"{self.character['character_id']}:{reset_date().isoformat()}"
        return mission['id'] in self._daily().get(key, [])

    def mark_daily(self, mission):
        if str(mission.get('grade', '')).lower() not in DAILY_GRADES:
            return
        key = f"{self.character['character_id']}:{reset_date().isoformat()}"
        self._daily()[key] = sorted(set(self._daily().get(key, [])) | {mission['id']})
        save_daily_clears(self._daily())

    def reason(self, mission):
        if not self.usable:
            return 'Sesi misi terkunci karena hasil belum terverifikasi'
        if self.daily_done(mission):
            return 'Sudah selesai hari ini; tersedia lagi besok'
        try:
            plan_battle(self.client.character, mission, self.assets)
        except ValueError as error:
            return str(error)
        return ''

    def _loaded_skills(self):
        cdn = self.client.client_info['cdn']
        parsed = urlparse(cdn or '')
        if parsed.scheme != 'https' or parsed.hostname != 'ns-assets.ninjasage.id':
            raise ValueError('Alamat aset server tidak sesuai')
        loaded = []
        for identifier in filter(None, self.client.character['character_sets'].get('skills', '').split(',')):
            if not re.fullmatch(r'skill_[0-9]+', identifier):
                raise ValueError('ID skill tidak valid')
            key = (cdn, identifier)
            if key not in self._skill_sizes:
                response = requests.get(cdn.rstrip('/') + '/skills/' + identifier + '.swf', impersonate='chrome', timeout=20)
                response.raise_for_status()
                if not 8 <= len(response.content) <= 8_000_000 or response.content[:3] not in (b'FWS', b'CWS', b'ZWS'):
                    raise ValueError('Aset skill tidak dapat diverifikasi')
                self._skill_sizes[key] = len(response.content)
            loaded.append({'_': identifier, '__': self._skill_sizes[key]})
        return loaded

    def _metadata(self):
        """Battle metadata blob the client attaches to finish requests."""
        profile, info = self.client.character, self.client.client_info
        gear, points = profile['character_sets'], profile['character_points']
        metadata = {'status': {name: points['atrrib_' + name] for name in ('wind', 'fire', 'lightning', 'water', 'earth')},
                    'items': {'weapon': gear['weapon'], 'set': gear['clothing'], 'back_item': gear['back_item'], 'accessory': gear['accessory']},
                    '____': self._loaded_skills(),
                    'bytes': {'_': info['size'], '__': info['size'], '___': info['proof'], '____': info['seed'], '_____': info['size'], '______': info['size']}}
        return base64.b64encode(json.dumps(metadata, separators=(',', ':'), ensure_ascii=False).encode()).decode()

    def clear(self, mission):
        reason = self.reason(mission)
        if reason:
            raise ValueError(reason)
        started = time.monotonic()
        before = dict(self.character)
        profile = self.client.character
        plan = plan_battle(profile, mission, self.assets)
        battle = simulate(plan)
        identifiers = ','.join(mission['enemies'])
        enemy_stats = '#'.join(f"id:{enemy['id']}|hp:{enemy['hp']}|agility:{enemy['agility']}" for enemy in plan['enemies'])
        agility = plan['player']['agility']
        signature = hashlib.sha256((identifiers + enemy_stats + str(agility)).encode()).hexdigest()
        identifier = before['character_id']
        encoded = self._metadata()
        # From this point, uncertain start/finish results invalidate the runner.
        self.usable = False
        try:
            code = call(START_METHOD, [identifier, mission['id'], identifiers, enemy_stats, agility, signature, self.client._session])
        except (RateLimited, RequestTimeout):
            self.usable = True
            raise MissionUnavailable('Server membatasi permintaan Start (429)', rate_limited=True) from None
        except RequestTimeout:
            # Battle may already exist server-side; a fresh session decides, no blind retry.
            raise ValueError('Koneksi timeout saat Start; sesi perlu login ulang, battle mungkin sudah dimulai') from None
        if not isinstance(code, str) or len(code) != 10:
            # No battle started. A 429 also throttles profile reads, so do not chain another request.
            self.usable = True
            detail = code if isinstance(code, (str, int, float)) or code is None else json.dumps(code, ensure_ascii=False)[:160]
            rate_limited = _is_rate_limited(code)
            if not rate_limited:
                try:
                    now = self.client.load_character(identifier)['character_data']
                except RateLimited:
                    # Throttled profile read says nothing about the session; wait instead of re-login.
                    self.usable = True
                    raise MissionUnavailable('Server membatasi verifikasi profil (429)', rate_limited=True) from None
                except ValueError as error:
                    if is_rate_limited(error):
                        self.usable = True
                        raise MissionUnavailable(f'Server membatasi verifikasi profil ({error})', rate_limited=True) from None
                    self.usable = False
                    raise ValueError('Sesi tidak dapat diverifikasi setelah Start ditolak; login ulang') from None
                if any(now.get(key) != before[key] for key in ('character_xp', 'character_gold', 'character_level')):
                    self.usable = False
                    raise ValueError('Profil berubah setelah Start ditolak; periksa klien resmi')
            raise MissionUnavailable(f"Server menolak masuk {mission['id']} (respons: {detail!r})",
                                     rate_limited=rate_limited)
        damage = battle['damage']
        signature = hashlib.sha256((mission['id'] + str(identifier) + code + str(damage)).encode()).hexdigest()
        try:
            result = call(FINISH_METHOD, [identifier, mission['id'], code, signature, damage, self.client._session, encoded, 0])
        except RateLimited:
            raise ValueError('Server membatasi finish (429); hasil belum pasti, cek klien resmi') from None
        except RequestTimeout:
            raise ValueError('Koneksi timeout saat Finish; hasil belum pasti, cek klien resmi') from None
        if not isinstance(result, dict) or result.get('status') != 1:
            raise ValueError('Hasil misi belum terkonfirmasi; clear tidak dihitung')
        rewards = result.get('result')
        if not isinstance(rewards, list) or len(rewards) < 2:
            raise ValueError('Respons akhir diterima, tetapi reward belum terverifikasi; clear tidak dihitung')
        after = self.client.load_character(identifier)['character_data']
        if (after['character_xp'] != result.get('xp') or after['character_level'] != result.get('level')
                or after['character_gold'] != before['character_gold'] + int(rewards[1])):
            raise ValueError('Profil akhir tidak cocok dengan reward; clear tidak dihitung')
        clear = {'finishedAt': datetime.now().astimezone().isoformat(timespec='seconds'),
                 'mission': mission['id'], 'name': mission['name'], 'clearSeconds': round(time.monotonic() - started, 3),
                 'xpGained': int(rewards[0]), 'goldGained': int(rewards[1]), 'level': after['character_level'],
                 'xp': after['character_xp'], 'gold': after['character_gold']}
        self.mark_daily(mission)
        self.usable = True
        return clear

    def verify(self):
        expected = dict(self.character)
        self.usable = False
        try:
            after = self.client.load_character(expected['character_id'])['character_data']
        except (RateLimited, RequestTimeout):
            self.usable = True
            raise
        if any(after[key] != expected[key] for key in ('character_xp', 'character_gold', 'character_level')):
            raise ValueError('Profil akhir loop belum terverifikasi')
        self.usable = True

    def _read_hunt(self, method):
        """Read-only hunt status; the inspected clients disagree on argument order, so try both."""
        identifier = self.character['character_id']
        session = self.client._session
        detail = None
        for arguments in ([session, identifier], [identifier, session]):
            try:
                result = call(method, arguments)
            except RateLimited:
                raise MissionUnavailable('Server membatasi permintaan hunting (429)', rate_limited=True) from None
            except RequestTimeout:
                raise ValueError('Koneksi timeout saat membaca status hunting; coba lagi setelah login') from None
            if isinstance(result, dict) and result.get('status') == 1:
                return result
            if _is_rate_limited(result):
                raise MissionUnavailable('Server membatasi permintaan hunting (429)', rate_limited=True)
            detail = result.get('result') or result.get('error') or result.get('status') if isinstance(result, dict) else result
        raise ValueError(f'Status hunting ditolak server: {detail!r}')

    def hunting_targets(self):
        result = self._read_hunt(HUNTING_GET)
        zones = result.get('zones')
        if not isinstance(zones, list) or not zones:
            raise ValueError('Format Hunting House dari server tidak dikenali')
        bosses = result.get('bosses') or {}
        targets = []
        material = result.get('material')
        for index, zone in enumerate(zones):
            for difficulty, key in (('easy', 'easyBoss'), ('hard', 'hardBoss')):
                enemies = (zone or {}).get(key)
                if not isinstance(enemies, list) or not enemies:
                    continue
                names = [str((bosses.get(e) or {}).get('name', e)) for e in enemies]
                targets.append({'kind': 'hunting', 'value': index + 1, 'enemies': enemies, 'material': material,
                                'cost': 10 if difficulty == 'hard' else 5,
                                'name': f"Zone {index + 1} {difficulty.title()} · {' & '.join(names)}"})
        return targets

    def eudemon_targets(self):
        result = self._read_hunt(EUDEMON_GET)
        tries = _text(result.get('data')).split(',')
        targets = []
        for index, boss in enumerate(load_eudemon_bosses()):
            left = int(tries[index]) if index < len(tries) and tries[index].strip().isdigit() else 0
            targets.append({'kind': 'eudemon', 'value': boss.get('num', index), 'enemies': boss['id'], 'tries': left,
                            'level': int(boss.get('lvl', 0)), 'name': f"{boss.get('name')} · Lv {boss.get('lvl')}"})
        return targets

    def _hunt_signature(self, target, code):
        """Start-hash convention; the two inspected clients disagree, so try each plausible order."""
        identifier, value = self.character['character_id'], target['value']
        for key, parts in (('value-id-code', (value, identifier, code)),
                           ('id-code-value', (identifier, code, value)),
                           ('id-value-code', (identifier, value, code))):
            yield key, hashlib.sha256(''.join(str(part) for part in parts).encode()).hexdigest()

    def hunt(self, target, emit=None):
        identifier = self.character['character_id']
        session = self.client._session
        before = dict(self.character)
        value = target['value']
        hunting = target['kind'] == 'hunting'
        start = HUNTING_START if hunting else EUDEMON_START
        finish = HUNTING_FINISH if hunting else EUDEMON_FINISH
        try:
            started = call(start, [identifier, value, session])
        except RateLimited:
            raise MissionUnavailable('Server membatasi permintaan hunting (429)', rate_limited=True) from None
        except RequestTimeout:
            raise ValueError('Koneksi timeout saat Start hunting; sesi perlu login ulang') from None
        if not (isinstance(started, dict) and started.get('status') == 1):
            detail = started.get('result') or started.get('error') or started.get('status') if isinstance(started, dict) else started
            raise MissionUnavailable(f"Server menolak {target['name']} (respons: {detail!r})",
                                     rate_limited=_is_rate_limited(started))
        code = _text(started.get('code'))
        if not code:
            raise ValueError('Kode battle hunting tidak valid; tidak dicoba ulang')
        received = _text(started.get('hash')).lower()
        matched = next((key for key, expected in self._hunt_signature(target, code) if received == expected), None)
        if matched is None and emit:
            candidates = ', '.join(f'{key}={expected[:8]}' for key, expected in self._hunt_signature(target, code))
            emit('status', f"Peringatan: hash start {target['name']} tidak cocok (server {received[:8]!r}; kandidat {candidates}). Finish tetap dikirim; cek reward di klien resmi.")
        # Uncertain finish results lock the runner, same as missions.
        self.usable = False
        # Both hunt finishes sign value + char_id + battle code (Battle.as).
        signature = hashlib.sha256((f"{value}{identifier}{code}").encode()).hexdigest()
        try:
            result = call(finish, [identifier, value, code, signature, session, self._metadata()])
        except RateLimited:
            raise ValueError(f"Server membatasi finish {target['name']} (429); hasil belum pasti, cek klien resmi") from None
        except RequestTimeout:
            raise ValueError(f"Koneksi timeout saat finish {target['name']}; hasil belum pasti, cek klien resmi") from None
        if not (isinstance(result, dict) and result.get('status') == 1):
            detail = result.get('result') or result.get('error') or result.get('status') if isinstance(result, dict) else result
            if _is_rate_limited(result):
                raise ValueError(f"Server membatasi finish {target['name']} (429); hasil belum pasti, cek klien resmi")
            raise ValueError(f"Hasil {target['name']} belum terkonfirmasi ({detail!r}); cek klien resmi")
        after = self.client.load_character(identifier)['character_data']
        self.usable = True
        rewards = result.get('result')
        return {'name': target['name'], 'kind': target['kind'], 'value': value, 'level': after['character_level'],
                'xp': after['character_xp'], 'gold': after['character_gold'], 'reward': rewards,
                'xpGained': int(after['character_xp']) - int(before['character_xp']),
                'goldGained': int(after['character_gold']) - int(before['character_gold'])}


def eudemon_auto(game, stop_event, emit, poll_seconds=300, max_level=None, wait_reset=True):
    """Farm Eudemon bosses from the lowest level until tries run out or a level gate is hit.

    max_level caps the bosses to fight (pipeline uses 80); wait_reset=False returns once
    everything reachable is exhausted instead of waiting for the next reset.
    """
    completed, xp, gold = 0, 0, 0
    delay = RATE_LIMIT_DELAY
    while not stop_event.is_set():
        try:
            targets = sorted(game.eudemon_targets(), key=lambda target: target.get('level', 0))
        except MissionUnavailable as throttled:
            if not throttled.rate_limited:
                raise
            emit('status', f'{throttled}; menunggu {delay} detik lalu membaca status lagi...')
            if stop_event.wait(delay):
                break
            delay = min(delay * 2, RATE_LIMIT_MAX)
            continue
        delay = RATE_LIMIT_DELAY
        emit('auto_targets', targets)
        level = int(game.character['character_level'])
        for target in targets:
            if stop_event.is_set():
                break
            if max_level is not None and target.get('level', 0) > max_level:
                continue
            if target.get('level', 0) > level:
                if target.get('tries', 0) > 0:
                    reason = f"Level belum cukup: {target['name']} butuh Lv {target['level']}, karakter Lv {level}. Bot berhenti."
                    emit('status', reason)
                    return {'completed': completed, 'xpGained': xp, 'goldGained': gold, 'stopped': False, 'reason': reason}
                continue
            if target.get('tries', 0) <= 0:
                emit('status', f"{target['name']}: sisa 0x, lanjut boss berikutnya.")
                continue
            while target['tries'] > 0 and not stop_event.is_set():
                emit('status', f"Berburu {target['name']} (sisa {target['tries']}x)...")
                try:
                    result = game.hunt(target, emit)
                except MissionUnavailable as refusal:
                    if refusal.rate_limited:
                        emit('status', f"{refusal}; menunggu {delay} detik lalu coba lagi...")
                        if stop_event.wait(delay):
                            break
                        delay = min(delay * 2, RATE_LIMIT_MAX)
                        continue
                    emit('status', f"{target['name']}: {refusal}. Lanjut boss berikutnya.")
                    target['tries'] = 0
                    break
                except ValueError as failure:
                    reason = f"Berhenti: {failure}"
                    emit('status', reason)
                    return {'completed': completed, 'xpGained': xp, 'goldGained': gold, 'stopped': False, 'reason': reason}
                delay = RATE_LIMIT_DELAY
                completed += 1
                xp += result.get('xpGained', 0)
                gold += result.get('goldGained', 0)
                target['tries'] = max(0, int(target['tries']) - 1)
                result.update(hunt=completed, remaining=target['tries'])
                emit('hunt', result)
            if not stop_event.is_set() and target.get('tries', 0) <= 0:
                emit('status', f"{target['name']}: jatah habis (0x). Lanjut boss level berikutnya.")
        if stop_event.is_set():
            break
        if not wait_reset:
            emit('status', f"Semua boss Eudemon sampai Lv {max_level if max_level is not None else level} sudah selesai.")
            break
        emit('status', f"Semua boss Eudemon yang bisa dilawan sudah 0x; menunggu reset (cek tiap {poll_seconds} detik).")
        while not stop_event.is_set():
            if stop_event.wait(poll_seconds):
                break
            try:
                fresh = game.eudemon_targets()
            except MissionUnavailable as throttled:
                if not throttled.rate_limited:
                    raise
                continue
            if any(target.get('tries', 0) > 0 and target.get('level', 0) <= level for target in fresh):
                emit('status', 'Jatah Eudemon tersedia lagi; lanjut dari boss level terendah.')
                break
    return {'completed': completed, 'xpGained': xp, 'goldGained': gold, 'stopped': stop_event.is_set(), 'reason': ''}


def run_loop(game, mission, count, stop_event, emit, missions=None):
    """Same control semantics as ninja/desktop_runner: finish active work before Stop."""
    if count not in (1, 3, 10, None):
        raise ValueError('Pilih 1x, Loop 3x, Loop 10x, atau Until Stop')
    queue = [mission] + [m for m in (missions or []) if m['id'] != mission['id']]
    exhausted, attempts = set(), {}
    completed, rate_delay = 0, RATE_LIMIT_DELAY
    gap = MISSION_GAP
    while not stop_event.is_set() and (count is None or completed < count):
        current = next((m for m in queue if id(m) not in exhausted), None)
        if current is None:
            emit('status', 'Server terus menolak masuk semua misi yang didukung. Cek akun/sesi di klien resmi; runner berhenti tanpa mengulang terus-menerus.')
            break
        emit('status', f"Mission aktif ({current.get('name', current.get('id', ''))}) — menunggu hasil dan verifikasi server...")
        try:
            result = game.clear(current)
        except RateLimited as error:
            emit('status', f"{error}; menunggu {rate_delay} detik lalu coba lagi...")
            if stop_event.wait(rate_delay):
                break
            rate_delay = min(rate_delay * 2, RATE_LIMIT_MAX)
            gap = min(gap + 2, 15) if gap else 0
            continue
        except MissionUnavailable as error:
            if error.rate_limited:
                emit('status', f"{error}. Server membatasi permintaan (429); menunggu {rate_delay} detik lalu coba lagi...")
                if stop_event.wait(rate_delay):
                    break
                rate_delay = min(rate_delay * 2, RATE_LIMIT_MAX)
                gap = min(gap + 2, 15) if gap else 0
                continue
            if str(current.get('grade', '')).lower() in DAILY_GRADES:
                emit('status', f"{error}. Misi TP tidak diulang; runner berhenti.")
                break
            key = id(current)
            attempts[key] = attempts.get(key, 0) + 1
            if attempts[key] < MAX_ATTEMPTS:
                emit('status', f"{error}. Mencoba lagi ({attempts[key]}/{MAX_ATTEMPTS - 1}) dalam {RETRY_DELAY} detik...")
                if stop_event.wait(RETRY_DELAY):
                    break
            else:
                exhausted.add(key)
                emit('status', f"{error}. Pindah ke misi lain...")
            continue
        rate_delay = RATE_LIMIT_DELAY
        completed += 1
        result['clear'] = completed
        emit('clear', result)
        # Pace requests so a long Until Stop run does not trip the server rate limit.
        if gap and stop_event.wait(gap):
            break
        gap = max(MISSION_GAP, gap - 1)
    if completed:
        emit('status', 'Memverifikasi profil akhir loop...')
        try:
            game.verify()
        except (RateLimited, RequestTimeout):
            emit('status', 'Verifikasi profil ditunda: server/koneksi bermasalah.')
    return {'completed': completed, 'stopped': stop_event.is_set(), 'exhausted': bool(exhausted)}


def hunt_loop(game, target, stop_event, emit):
    """Repeat one Hunting House / Eudemon boss until tries or material run out."""
    completed, xp, gold, error = 0, 0, 0, ''
    if 'tries' in target:
        limit = int(target['tries'])
    elif target.get('kind') == 'hunting' and isinstance(target.get('material'), int):
        limit = int(target['material']) // max(1, int(target.get('cost', 5)))
    else:
        limit = HUNT_MAX
    limit = max(0, min(limit, HUNT_MAX))
    delay = RATE_LIMIT_DELAY
    while not stop_event.is_set() and completed < limit:
        emit('status', f"Berburu {target['name']} ({completed + 1}/{limit})...")
        try:
            result = game.hunt(target, emit)
        except MissionUnavailable as refusal:
            if refusal.rate_limited:
                emit('status', f"{refusal}; menunggu {delay} detik lalu coba lagi...")
                if stop_event.wait(delay):
                    break
                delay = min(delay * 2, RATE_LIMIT_MAX)
                continue
            error = str(refusal)
            emit('status', f"{error}. Berhenti; jatah/material habis atau sesi ditolak.")
            break
        except ValueError as failure:
            error = str(failure)
            emit('status', f"Berhenti: {error}")
            break
        delay = RATE_LIMIT_DELAY
        completed += 1
        xp += result.get('xpGained', 0)
        gold += result.get('goldGained', 0)
        if 'tries' in target:
            target['tries'] = max(0, int(target['tries']) - 1)
        result['remaining'] = target.get('tries')
        result['hunt'] = completed
        emit('hunt', result)
    if not completed and not error:
        error = 'jatah/material habis (0 percobaan tersedia)'
        emit('status', f"Tidak ada berburu: {error}.")
    return {'completed': completed, 'stopped': stop_event.is_set(), 'xpGained': xp, 'goldGained': gold, 'error': error}
