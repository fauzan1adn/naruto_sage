"""Ninja Sage AMF transport and public asset loading; requests are never retried."""

import base64
import json
import zlib

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
import pyamf
from pyamf import remoting
from curl_cffi import requests

class RateLimited(ValueError):
    """Server throttling (HTTP 429); the same request may be retried after a pause."""


class RequestTimeout(ValueError):
    """Transport timed out (curl 28); the session may be gone and needs a fresh login."""


def is_rate_limited(value):
    """429/limit words can arrive as HTTP status or inside an AMF body."""
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(value)
    lowered = text.lower()
    return "429" in text or "rate limit" in lowered or "too many" in lowered or "throttl" in lowered


GATEWAY = "https://play.ninjasage.id/arnf"
VERSION_METHOD = "8zLnZM6RWY6oyPtW.8s2Ta7Ceejaj"
CLIENT_VERSION = "Public 0.64.6"
MISSIONS_URL = "https://ns-assets.ninjasage.id/static/lib/mission.bin"


def encrypt_password(password, session_key, seed_text):
    """Match Crypt.encrypt in the inspected client; do not log its arguments."""
    key = session_key.encode("utf-8")
    if len(key) != 16:
        raise ValueError("Kunci login tidak valid")
    iv = pad(seed_text.encode("utf-8"), AES.block_size)[:AES.block_size]
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return base64.b64encode(cipher.encrypt(pad(password.encode("utf-8"), AES.block_size))).decode("ascii")


def load_asset(url):
    response = requests.get(url, impersonate="chrome", timeout=20)
    if getattr(response, 'status_code', None) == 429:
        raise RateLimited("Server membatasi permintaan (429)")
    response.raise_for_status()
    if len(response.content) > 1_000_000:
        raise ValueError("Katalog mission terlalu besar")
    decoder = zlib.decompressobj()
    data = decoder.decompress(response.content, 4_000_001)
    if len(data) > 4_000_000 or not decoder.eof:
        raise ValueError("Katalog mission tidak valid")
    items = json.loads(data)
    if not isinstance(items, (list, dict)):
        raise ValueError("Format aset tidak valid")
    return items


def load_missions():
    return [m for m in load_asset(MISSIONS_URL) if isinstance(m, dict) and m.get("visible")
            and isinstance(m.get("name"), str) and isinstance(m.get("id"), str)]


def load_library():
    return [m for m in load_asset("https://ns-assets.ninjasage.id/static/lib/library.bin")
            if isinstance(m, dict)]


RESPONSE_KEY = b"jGgkblI4cPe@w*M5"


def _decrypt_value(value):
    """AES-ECB response field. The server now pads with PKCS#7; older replies used NUL."""
    plain = AES.new(RESPONSE_KEY, AES.MODE_ECB).decrypt(bytes.fromhex(value.replace("nsge:", "")))
    pad = plain[-1] if plain else 0
    if 1 <= pad <= 16 and plain.endswith(bytes([pad]) * pad):
        plain = plain[:-pad]
    else:
        plain = plain.rstrip(b"\x00")
    text = plain.decode("utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def decode_response(value):
    if isinstance(value, str) and "nsge:" in value:
        return _decrypt_value(value)
    if isinstance(value, list):
        return [decode_response(item) for item in value]
    if isinstance(value, dict):
        return {decode_response(key): decode_response(item) for key, item in value.items()}
    return value


def call(method, arguments):
    envelope = remoting.Envelope(amfVersion=pyamf.AMF3)
    envelope["/1"] = remoting.Request(method, body=[arguments])
    try:
        response = requests.post(
            GATEWAY,
            data=remoting.encode(envelope).getvalue(),
            headers={"Content-Type": "application/x-amf"},
            impersonate="chrome",
            timeout=20,
        )
    except Exception as error:
        text = str(error)
        if "timed out" in text.lower() or "timeout" in text.lower() or "(28)" in text:
            raise RequestTimeout("Koneksi timeout; sesi perlu login ulang") from None
        raise
    if getattr(response, 'status_code', None) == 429:
        raise RateLimited("Server membatasi permintaan (429)")
    response.raise_for_status()
    if len(response.content) > 1_000_000:
        raise ValueError("Respons server terlalu besar")
    try:
        result = remoting.decode(response.content)["/1"]
        if result.status != remoting.STATUS_OK:
            raise ValueError("AMF fault")
        return decode_response(result.body)
    except Exception:
        raise ValueError("Respons AMF tidak dapat diverifikasi; tidak dicoba ulang") from None


def check_version():
    result = call(VERSION_METHOD, [CLIENT_VERSION])
    if not isinstance(result, dict):
        raise ValueError("Respons versi tidak valid")
    return result.get("status")
