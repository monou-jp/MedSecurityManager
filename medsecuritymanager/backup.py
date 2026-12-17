# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""本システム自身のバックアップ・リストア（DB＋添付ファイル＋custom設定を1つのzipに）。

SQLite は稼働中でも整合性の取れたコピーを作れる backup API を使う。
PostgreSQL の場合は pg_dump を併用すること（docs/OPERATION.md 参照）。
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile

from . import config


def _sqlite_path():
    url = config.settings.database_url
    if url.startswith("sqlite:///"):
        return url[len("sqlite:///"):]
    return None


def create_backup(dest_dir=None, keep=None):
    dest_dir = dest_dir or config.settings.backup_dir
    os.makedirs(dest_dir, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(dest_dir, f"medsecuritymanager-backup-{stamp}.zip")
    db_path = _sqlite_path()
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        manifest = {"app": config.APP_NAME, "version": config.APP_VERSION, "created_at": stamp, "files": {}}
        if db_path and os.path.exists(db_path):
            snap = os.path.join(tmp, "medsecuritymanager.db")
            src = sqlite3.connect(db_path)
            dst = sqlite3.connect(snap)
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
            zf.write(snap, "db/medsecuritymanager.db")
            manifest["files"]["db/medsecuritymanager.db"] = _sha(snap)
        for base, arc in ((config.settings.upload_dir, "uploads"), (config.settings.custom_dir, "custom")):
            if not os.path.isdir(base):
                continue
            for root, _, files in os.walk(base):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, base)
                    zf.write(full, f"{arc}/{rel}")
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    if keep:
        olds = sorted(f for f in os.listdir(dest_dir) if f.startswith("medsecuritymanager-backup-"))
        for f in olds[:-keep]:
            os.remove(os.path.join(dest_dir, f))
    return path


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def restore_backup(zip_path):
    """zip から DB・添付・custom を復元。復元前の状態は data/before-restore-*/ に退避する。"""
    db_path = _sqlite_path()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    save_dir = os.path.join(config.settings.data_dir, f"before-restore-{stamp}")
    os.makedirs(save_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise ValueError("MedSecurityManager のバックアップファイルではありません")
        manifest = json.loads(zf.read("manifest.json"))
        for n in names:
            parts = n.replace("\\", "/").split("/")
            if n.startswith(("/", "\\")) or ".." in parts or ":" in n:
                raise ValueError(f"不正なパスを含みます: {n}")
        # 旧名称（MedSecBoard）時代のバックアップも復元できるようにする
        db_member = next((n for n in ("db/medsecuritymanager.db", "db/medsecboard.db") if n in names), None)
        if db_member:
            if not db_path:
                raise ValueError("SQLite 以外のDBにはこのコマンドで復元できません（pg_restore を使用）")
            if os.path.exists(db_path):
                shutil.copy2(db_path, os.path.join(save_dir, "medsecuritymanager.db"))
            with zf.open(db_member) as src, open(db_path + ".restoring", "wb") as dst:
                shutil.copyfileobj(src, dst)
            expect = manifest.get("files", {}).get(db_member)
            if expect and _sha(db_path + ".restoring") != expect:
                os.remove(db_path + ".restoring")
                raise ValueError("DBファイルのハッシュが一致しません（破損の可能性）")
            os.replace(db_path + ".restoring", db_path)
            for ext in ("-wal", "-shm"):
                if os.path.exists(db_path + ext):
                    os.remove(db_path + ext)
        for arc, base in (("uploads/", config.settings.upload_dir), ("custom/", config.settings.custom_dir)):
            members = [n for n in names if n.startswith(arc) and not n.endswith("/")]
            if not members:
                continue
            if os.path.isdir(base):
                shutil.move(base, os.path.join(save_dir, arc.rstrip("/")))
            for n in members:
                target = os.path.join(base, n[len(arc):])
                if not os.path.realpath(target).startswith(os.path.realpath(base) + os.sep):
                    raise ValueError(f"不正なパスを含みます: {n}")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(n) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    return manifest, save_dir
