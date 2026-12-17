# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""プラグインの例（ファイル名の先頭が _ のため読み込まれません。使う場合は先頭の _ を外す）。

- nmap の XML 出力（nmap -O -oX scan.xml 10.10.0.0/16）を資産台帳の取込候補に変換するパーサ
- ダッシュボードに独自の警告を追加
- 独自画面（/plugin/hello）を追加
"""
import xml.etree.ElementTree as ET


def parse_nmap(text):
    rows = []
    for host in ET.fromstring(text).iter("host"):
        addr = next((a.get("addr") for a in host.iter("address") if a.get("addrtype") == "ipv4"), None)
        mac = next((a.get("addr") for a in host.iter("address") if a.get("addrtype") == "mac"), None)
        name = next((h.get("name") for h in host.iter("hostname")), None)
        osm = next((o.get("name") for o in host.iter("osmatch")), None)
        rows.append({"名称・コンピュータ名": name or addr, "IPアドレス": addr, "MACアドレス": mac, "OS": osm})
    return rows


def my_alerts():
    # 例: 独自の点検項目を警告として出す
    return []  # [{"level": "warning", "category": "独自", "title": "...", "detail": "", "url": "/", "due": None}]


def setup(hooks):
    hooks.asset_importers["nmap"] = {"label": "nmap XML", "parse": parse_nmap}
    hooks.alerts.append(my_alerts)
    hooks.menu.append({"label": "プラグイン画面", "url": "/plugin/hello", "icon": "plug", "perm": "admin"})

    def routes(app):
        from medsecuritymanager.web import render, require

        @app.route("/plugin/hello")
        @require("admin")
        def hello():
            return "プラグインから追加した画面です"
    hooks.route_setups.append(routes)
