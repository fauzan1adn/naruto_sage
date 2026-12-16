"""Login parameters from the inspected public Ninja Sage client."""

import hashlib
import math
from pathlib import Path

from curl_cffi import requests

from sage_api import CLIENT_VERSION, RateLimited, call, encrypt_password, is_rate_limited, load_library

LOGIN_METHOD = "8zLnZM6RWY6oyPtW.OEHngO93Iyg6"
CHARACTERS_METHOD = "8zLnZM6RWY6oyPtW.gxhgIpd77uOV"
VERSION_METHOD = "8zLnZM6RWY6oyPtW.8s2Ta7Ceejaj"
CLIENT_HASH = "b93529e58e4118ee13a67809f776390c18d8eac5cd8d67822ddf72cf403c4d5d"
CLIENT_URL = "https://ns-assets.ninjasage.id/static/releases/cdn/assets/NinjaSage.swf"


def int32(value):
    value = 0 if not math.isfinite(value) else int(value) & 0xffffffff
    return value if value < 0x80000000 else value - 0x100000000


def remainder(a, b):
    return math.fmod(a, b) if b else math.nan


def login_arguments(username, password, challenge, size, levels):
    seed = challenge.get('_')
    key = challenge.get('__')
    if isinstance(seed, bool) or not isinstance(seed, (int, float)) or not math.isfinite(seed) or seed != int(seed) or not 0 < seed < 2**53:
        raise ValueError('Seed login server tidak valid')
    if not isinstance(key, str) or len(key.encode('utf-8')) != 16:
        raise ValueError('Kunci login server tidak valid')
    seed_text = str(int(seed))
    h1, h0, accessory = levels
    # Library.getItemInfo('duar'): bitwise operators use signed AS3 int32.
    value = (1337 ^ int32(seed) ^ 2674 ^ int32(seed) ^ 2674
             ^ (1337 & int32(remainder(remainder(size, h1), size)) & int32(size))
             ^ int32(remainder(remainder(h0, seed), 1333777) + accessory))
    proof = seed_text + hashlib.sha256(str(int32(value)).encode()).hexdigest() + seed_text * 4
    state = int(seed % size) & 0xffffffff
    numbers = []
    for _ in range(4):
        state = state * 16807 % 2147483647
        numbers.append(str(state))
    return [username, encrypt_password(password, key, seed_text), seed,
            size, size, key, proof, ''.join(numbers), len(password.encode('utf-16-le')) // 2]


def client_size():
    """Verifikasi berkas klien; unduh sekali bila belum ada (file ini tidak ikut repo)."""
    path = Path(__file__).parent / '.investigasi' / 'NinjaSage.swf'
    data = path.read_bytes() if path.is_file() else b''
    if hashlib.sha256(data).hexdigest() != CLIENT_HASH:
        try:
            response = requests.get(CLIENT_URL, impersonate='chrome', timeout=120)
            response.raise_for_status()
            fresh = response.content
        except Exception as error:
            raise ValueError(f'Berkas klien .investigasi/NinjaSage.swf tidak ada dan gagal diunduh ({type(error).__name__}); login dibatalkan') from None
        if hashlib.sha256(fresh).hexdigest() != CLIENT_HASH:
            raise ValueError('Berkas klien di server tidak cocok dengan hash yang diharapkan; login dibatalkan')
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(fresh)
        except OSError:
            pass
        data = fresh
    return len(data)


class SageClient:
    def __init__(self):
        self._uid = None
        self._session = None
        self.character = None
        self._characters = []
        self.client_info = None

    def login(self, username, password):
        self._uid = self._session = None
        self.character = self.client_info = None
        self._characters = []
        if not username.strip() or not password:
            raise ValueError('Username dan password harus diisi')
        size = client_size()
        library = load_library()
        levels = tuple(next((m.get('level', 0) for m in library if m.get('id') == name), 0)
                       for name in ('hair_10000_1', 'hair_10000_0', 'accessory_2003'))
        if not all(isinstance(n, (int, float)) and math.isfinite(n) and n >= 0 for n in levels):
            raise ValueError('Data library login tidak valid')
        challenge = call(VERSION_METHOD, [CLIENT_VERSION])
        if not isinstance(challenge, dict) or challenge.get('status') != 1:
            raise ValueError('Versi klien ditolak server; login dibatalkan')
        args = login_arguments(username.strip(), password, challenge, size, levels)
        client_info = {'size': size, 'proof': args[6], 'seed': challenge['_'], 'cdn': challenge.get('cdn')}
        try:
            result = call(LOGIN_METHOD, args)
        finally:
            args.clear()
        if not isinstance(result, dict):
            raise ValueError('Respons login tidak valid; tidak dicoba ulang')
        code = result.get('status')
        if code != 1:
            message = {2: 'Username atau password ditolak server', -1: 'Integritas klien ditolak server; hentikan login',
                       0: 'Akun dibatasi server', 505: 'Server sedang maintenance', 429: 'Login dibatasi server; tunggu sebelum mencoba lagi'}
            raise ValueError(message.get(code, 'Login ditolak server; tidak dicoba ulang'))
        if result.get('__') != challenge.get('__') or not result.get('sessionkey') or result.get('uid') is None:
            raise ValueError('Konfirmasi sesi login tidak valid; tidak dicoba ulang')
        self._uid = result['uid']
        self._session = result['sessionkey']
        self.client_info = client_info

    def characters(self):
        if self._session is None:
            raise ValueError('Belum login')
        result = call(CHARACTERS_METHOD, [self._uid, self._session])
        if not isinstance(result, dict) or result.get('status') != 1 or not isinstance(result.get('account_data'), list):
            raise ValueError('Login diterima, tetapi daftar karakter belum dapat dibaca; tidak login ulang')
        self._characters = [{'id': row.get('char_id'), 'name': row.get('character_name'), 'level': row.get('character_level')}
                            for row in result['account_data'] if isinstance(row, dict)]
        return self._characters

    def load_character(self, identifier):
        self.character = None
        if not any(str(row['id']) == str(identifier) for row in self._characters):
            raise ValueError('Karakter tidak ditemukan pada akun')
        result = call('8zLnZM6RWY6oyPtW.8NdS4K5frDXk', [identifier, self._session])
        if not isinstance(result, dict) or result.get('status') != 1:
            if is_rate_limited(result):
                raise RateLimited('Server membatasi pembacaan profil (429)')
            detail = result.get('result') or result.get('error') or result.get('status') if isinstance(result, dict) else result
            raise ValueError(f'Profil karakter ditolak server ({str(detail)[:120]!r})')
        data = result.get('character_data')
        if not isinstance(data, dict) or str(data.get('character_id')) != str(identifier):
            raise ValueError('Identitas profil karakter tidak sesuai')
        for field in ('character_level', 'character_xp', 'character_gold'):
            if not isinstance(data.get(field), (int, float)) or not math.isfinite(data[field]) or data[field] < 0:
                raise ValueError('Stat profil karakter tidak valid')
        self.character = result
        return result
