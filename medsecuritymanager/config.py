# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""設定の読み込み。

優先順位: 環境変数 > config.ini > 既定値
config.ini はプロジェクト直下に置く（config.sample.ini をコピーして作成）。
"""
import configparser
import os
import secrets

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG_DIR = os.path.dirname(os.path.abspath(__file__))

APP_NAME = "MedSecurityManager"
APP_VERSION = "1.0.0"
APP_SUBTITLE = "医療機関サイバーセキュリティ対策管理"
VENDOR_URL = "https://monou.jp/contact"
# AGPL-3.0 第13条: ネットワーク越しに利用させる場合は利用者にソースコードを提供する必要がある。
# 改変版を運用する場合は config.ini の [web] source_url を改変版のソースの場所に変更すること。
SOURCE_URL = "https://github.com/monou-jp/MedSecurityManager"


class Settings:
    def __init__(self):
        self._cp = configparser.ConfigParser()
        ini = os.environ.get("MSM_CONFIG", os.path.join(BASE_DIR, "config.ini"))
        self.config_path = ini
        if os.path.exists(ini):
            self._cp.read(ini, encoding="utf-8")

        self.data_dir = self._abs(self.get("paths", "data_dir", "data"))
        self.upload_dir = self._abs(self.get("paths", "upload_dir", os.path.join(self.data_dir, "uploads")))
        self.backup_dir = self._abs(self.get("paths", "backup_dir", os.path.join(self.data_dir, "backups")))
        self.custom_dir = self._abs(self.get("paths", "custom_dir", "custom"))
        # DATABASE_URL 例: sqlite:///data/medsecuritymanager.db / postgresql://user:pass@host/db
        self.database_url = self.get("database", "url", "sqlite:///" + os.path.join(self.data_dir, "medsecuritymanager.db"))

        self.secret_key = self.get("security", "secret_key", "") or self._load_or_create_secret()
        self.session_minutes = int(self.get("security", "session_minutes", "60"))
        self.max_login_failures = int(self.get("security", "max_login_failures", "5"))
        self.lockout_minutes = int(self.get("security", "lockout_minutes", "15"))
        self.password_min_length = int(self.get("security", "password_min_length", "13"))
        self.require_2fa_for_admin = self.getbool("security", "require_2fa_for_admin", False)
        self.cookie_secure = self.getbool("security", "cookie_secure", False)
        # リバースプロキシ配下で X-Forwarded-For / X-Forwarded-Proto を信頼するか（直接公開時は false のまま）
        self.trust_proxy = self.getbool("security", "trust_proxy", False)
        # 設定すると、初期設定ウィザード（最初の管理者作成）でこの値の入力を求める
        self.setup_token = (self.get("security", "setup_token", "") or "").strip()
        self.max_upload_mb = int(self.get("upload", "max_mb", "20"))
        self.allowed_ext = [e.strip().lower() for e in self.get(
            "upload", "allowed_ext",
            "pdf,png,jpg,jpeg,gif,webp,xlsx,xls,docx,doc,pptx,csv,txt,zip,vsdx,drawio").split(",") if e.strip()]

        self.demo_mode = self.getbool("demo", "enabled", False)
        self.demo_reset_hours = int(self.get("demo", "reset_hours", "24"))
        self.demo_banner = self.get("demo", "banner",
                                    "これは公開デモです。データは定期的にリセットされます。実データを入力しないでください。")

        # URL の先頭パス。空なら SCRIPT_NAME から自動判定。CGI で index.cgi を隠す場合は "/" や "/medsecuritymanager" を指定
        bp = (self.get("web", "base_path", "") or "").strip()
        self.base_path_set = bool(bp)
        self.base_path = bp.rstrip("/")
        self.debug = self.getbool("web", "debug", False)
        self.source_url = (self.get("web", "source_url", "") or "").strip() or SOURCE_URL

    # -- helpers ---------------------------------------------------------
    def get(self, section, key, default=None):
        env = os.environ.get(f"MSM_{section}_{key}".upper())
        if env is not None:
            return env
        if section == "database" and key == "url" and os.environ.get("DATABASE_URL"):
            return os.environ["DATABASE_URL"]
        if self._cp.has_option(section, key):
            return self._cp.get(section, key)
        return default

    def getbool(self, section, key, default=False):
        v = self.get(section, key, None)
        if v is None:
            return default
        return str(v).strip().lower() in ("1", "true", "yes", "on")

    def _abs(self, p):
        return p if os.path.isabs(p) else os.path.join(BASE_DIR, p)

    def _load_or_create_secret(self):
        os.makedirs(self.data_dir, exist_ok=True)
        path = os.path.join(self.data_dir, ".secret_key")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return f.read().strip()
        key = secrets.token_hex(32)
        # 作成時点で所有者のみ読み書き可能にする（chmod までの隙間で他ユーザーに読まれないように）
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key)
        return key


settings = Settings()


def reload():
    global settings
    settings = Settings()
    return settings
