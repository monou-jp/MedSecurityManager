# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""フック／プラグイン機構。

custom/plugins/*.py を起動時に読み込み、各ファイルの setup(hooks) を呼ぶ。
プラグインは以下のような拡張ができる（詳細は docs/CUSTOMIZE.md）。

- asset_importers      : 資産CSV/スキャン結果の取込パーサを追加（AD・端末管理ツール・nmap 等）
- account_importers    : システム別アカウントCSVのパーサを追加
- alerts               : ダッシュボードの警告を追加
- menu                 : ナビゲーションにメニューを追加
- routes               : 独自画面（Bottle ルート）を追加
- events               : "record.saved" / "record.deleted" / "checklist.answered" 等のイベント購読
- reports              : 印刷帳票を追加
"""
import importlib.util
import logging
import os

log = logging.getLogger(__name__)


class Hooks:
    def __init__(self):
        self.asset_importers = {}     # key -> {"label":..., "parse": fn(text)->list[dict]}
        self.account_importers = {}   # key -> {"label":..., "parse": fn(text)->list[dict]}
        self.alerts = []              # fn() -> list[dict(level,title,count,url)]
        self.menu = []                # dict(label,url,icon,roles)
        self.route_setups = []        # fn(app)
        self.reports = []             # dict(label,url,roles)
        self._events = {}
        self.loaded = []

    def on(self, event, fn):
        self._events.setdefault(event, []).append(fn)

    def emit(self, event, **kw):
        for fn in self._events.get(event, []):
            try:
                fn(**kw)
            except Exception:  # プラグインの例外で本体を止めない
                log.exception("hook %s failed", event)

    def load_plugins(self, plugin_dir):
        if not os.path.isdir(plugin_dir):
            return
        for fn in sorted(os.listdir(plugin_dir)):
            if not fn.endswith(".py") or fn.startswith("_"):
                continue
            path = os.path.join(plugin_dir, fn)
            spec = importlib.util.spec_from_file_location(f"msm_plugin_{fn[:-3]}", path)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
                if hasattr(mod, "setup"):
                    mod.setup(self)
                self.loaded.append(fn)
            except Exception:
                log.exception("plugin load failed: %s", fn)


hooks = Hooks()
