# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""操作ログ（監査証跡）。

各レコードは「直前レコードのハッシュ＋自身の内容」から SHA-256 を計算して保持する
ハッシュチェーン構造。途中のレコードを書き換え・削除すると verify_chain() で検出できる。
"""
import datetime as dt
import hashlib
import json

from .db import db
from .models import AuditLog

SKIP_FIELDS = {"password_hash", "totp_secret", "updated_at"}


def _calc_hash(prev, at, username, action, target_type, target_id, summary, detail):
    raw = json.dumps([prev or "", str(at), username or "", action, target_type or "",
                      str(target_id or ""), summary or "", detail or {}],
                     ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def log(action, target_type=None, target_id=None, summary=None, detail=None, user=None, ip=None):
    """操作ログを1件書き込む。user 省略時はリクエスト中のログインユーザー。"""
    if user is None:
        try:
            from .web import current_user, client_ip
            user = current_user()
            ip = ip or client_ip()
        except Exception:  # CLI など
            user = None
    username = getattr(user, "username", None) or ("cli" if user is None else None)
    from .db import is_sqlite
    # 同時書き込みでチェーンが分岐しないよう、SQLite では書き込みロックを先に取る
    with (db.atomic("IMMEDIATE") if is_sqlite() and not db.in_transaction() else db.atomic()):
        last = AuditLog.select(AuditLog.hash).order_by(AuditLog.id.desc()).first()
        prev = last.hash if last else ""
        at = dt.datetime.now().replace(microsecond=0)
        detail = detail or {}
        h = _calc_hash(prev, at, username, action, target_type, target_id, summary, detail)
        return AuditLog.create(at=at, user_id=getattr(user, "id", None), username=username,
                               action=action, target_type=target_type,
                               target_id=str(target_id) if target_id is not None else None,
                               summary=summary, detail=detail, ip=ip, prev_hash=prev, hash=h)


def snapshot(obj):
    """モデルの内容を dict 化（差分記録用）。"""
    data = {}
    for name, field in obj._meta.fields.items():
        if name in SKIP_FIELDS:
            continue
        v = obj.__data__.get(name) if hasattr(field, "rel_model") else getattr(obj, name, None)
        if isinstance(v, (dt.date, dt.datetime)):
            v = v.isoformat()
        data[name] = v
    return data


def diff(before: dict, after: dict) -> dict:
    out = {}
    for k in set(before) | set(after):
        if str(before.get(k)) != str(after.get(k)):
            out[k] = [before.get(k), after.get(k)]
    return out


def verify_chain():
    """(ok: bool, 検査件数, 最初に不整合が見つかったID)"""
    prev = ""
    n = 0
    for rec in AuditLog.select().order_by(AuditLog.id):
        n += 1
        expect = _calc_hash(prev, rec.at, rec.username, rec.action, rec.target_type, rec.target_id,
                            rec.summary, rec.detail)
        if rec.prev_hash != prev or rec.hash != expect:
            return False, n, rec.id
        prev = rec.hash
    return True, n, None
