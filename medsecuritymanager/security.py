# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""パスワード・セッション・CSRF・TOTP（二要素認証）。

外部ライブラリに頼らず標準ライブラリのみで実装（閉域網・レンタルサーバ両対応のため）。
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import struct
import time
import urllib.parse

from . import config

PBKDF2_ITER = 310_000


# ---------------------------------------------------------------- パスワード
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITER)
    return f"pbkdf2_sha256${PBKDF2_ITER}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, digest = stored.split("$")
    except (ValueError, AttributeError):
        return False
    if algo != "pbkdf2_sha256":
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iters))
    return hmac.compare_digest(dk.hex(), digest)


_DUMMY_HASH = None


def dummy_verify(password: str):
    """存在しないユーザーでも同程度の計算時間をかけ、応答時間からユーザー名を推測されにくくする。"""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY_HASH)


def password_problems(password: str, username: str = "") -> list:
    """チェックリスト2-⑦（英数字混在8文字以上、二要素認証採用までは13桁以上）に沿った検査。"""
    probs = []
    min_len = config.settings.password_min_length
    if len(password) < min_len:
        probs.append(f"{min_len}文字以上にしてください")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        probs.append("英字と数字を混在させてください")
    if username and username.lower() in password.lower():
        probs.append("ユーザー名を含めないでください")
    if len(password) > 256:
        probs.append("256文字以内にしてください")
    if password.lower() in ("password1234567", "medsecuritymanager123", "medsecboard123"):
        probs.append("推測されやすいパスワードです")
    return probs


# ---------------------------------------------------------------- 署名付きトークン
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(data: dict) -> str:
    payload = _b64(json.dumps(data, separators=(",", ":")).encode())
    mac = hmac.new(config.settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest()
    return payload + "." + _b64(mac)


def unsign(token: str):
    if not token or "." not in token:
        return None
    payload, mac = token.rsplit(".", 1)
    expect = hmac.new(config.settings.secret_key.encode(), payload.encode(), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(_b64(expect), mac):
            return None
        return json.loads(_unb64(payload))
    except (ValueError, TypeError):
        return None


def new_csrf() -> str:
    return secrets.token_urlsafe(24)


def pw_fingerprint(password_hash: str) -> str:
    """パスワード変更で既存セッションを無効化するための指紋。"""
    return hashlib.sha256((password_hash or "").encode()).hexdigest()[:12]


# ---------------------------------------------------------------- TOTP (RFC 6238)
def new_totp_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def totp_code(secret: str, at: float = None, step: int = 30, digits: int = 6) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    counter = int((at or time.time()) // step)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    return totp_match(secret, code, window) is not None


def totp_match(secret: str, code: str, window: int = 1, last_counter=None):
    """一致した時刻カウンタを返す（不一致・使用済みなら None）。last_counter 以下は再利用として拒否。"""
    code = (code or "").strip().replace(" ", "")
    if not secret or not code.isdigit() or len(code) != 6:
        return None
    try:
        t = time.time()
        for i in range(-window, window + 1):
            counter = int((t + i * 30) // 30)
            if last_counter is not None and counter <= last_counter:
                continue
            if hmac.compare_digest(totp_code(secret, counter * 30), code):
                return counter
    except (ValueError, TypeError):  # 不正な secret（base32 でない）
        return None
    return None


def totp_uri(secret: str, username: str, issuer: str) -> str:
    label = urllib.parse.quote(f"{issuer}:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={urllib.parse.quote(issuer)}&digits=6&period=30"


def qr_svg(text: str):
    """qrcode パッケージがあれば SVG を返す（無ければ None。手入力用キーを表示する）。"""
    try:
        import io

        import qrcode
        import qrcode.image.svg
    except ImportError:
        return None
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()
