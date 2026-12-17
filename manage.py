#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""MedSecurityManager 管理コマンド。

  python manage.py runserver [--host 0.0.0.0] [--port 8080]   開発・小規模運用向けサーバ起動
  python manage.py initdb                                     テーブル作成・項目マスタ登録
  python manage.py create-admin <ユーザー名>                  管理者ユーザー作成（パスワードは対話入力）
  python manage.py seed-demo                                  デモデータ投入（空のDBに対して）
  python manage.py reset-demo                                 全データ削除してデモデータを再投入（cron用）
  python manage.py backup [--dir DIR] [--keep N]              DB・添付・custom を zip でバックアップ
  python manage.py restore <zipファイル>                      バックアップから復元
  python manage.py import-checklist <json> [--replace]        チェックリスト項目マスタの取込（改訂版）
  python manage.py export-checklist <コード> <出力json>       項目マスタの書き出し
  python manage.py verify-audit                               操作ログの改ざん検査
  python manage.py alerts                                     警告一覧を表示（cron でメール送信等に利用）
"""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _boot():
    from medsecuritymanager.db import init_db, db
    from medsecuritymanager.models import create_tables
    from medsecuritymanager import checklist
    init_db()
    db.connect(reuse_if_open=True)
    create_tables()
    checklist.ensure_templates()
    return db


def main():
    p = argparse.ArgumentParser(description="MedSecurityManager 管理コマンド")
    sub = p.add_subparsers(dest="cmd")
    rs = sub.add_parser("runserver")
    rs.add_argument("--host", default="127.0.0.1")
    rs.add_argument("--port", type=int, default=8080)
    sub.add_parser("initdb")
    ca = sub.add_parser("create-admin")
    ca.add_argument("username")
    sub.add_parser("seed-demo")
    sub.add_parser("reset-demo")
    bk = sub.add_parser("backup")
    bk.add_argument("--dir")
    bk.add_argument("--keep", type=int, default=14)
    rt = sub.add_parser("restore")
    rt.add_argument("zipfile")
    rt.add_argument("--yes", action="store_true")
    ic = sub.add_parser("import-checklist")
    ic.add_argument("json")
    ic.add_argument("--replace", action="store_true")
    ec = sub.add_parser("export-checklist")
    ec.add_argument("code")
    ec.add_argument("out")
    sub.add_parser("verify-audit")
    sub.add_parser("alerts")
    a = p.parse_args()

    if a.cmd == "runserver":
        from medsecuritymanager.web import create_app
        app = create_app()
        try:
            import waitress  # あれば本番向けの waitress を使う
            print(f"waitress で起動: http://{a.host}:{a.port}/")
            waitress.serve(app, host=a.host, port=a.port, threads=8)
        except ImportError:
            import bottle
            print(f"開発用サーバで起動: http://{a.host}:{a.port}/  （本番は waitress / Apache 等を推奨）")
            bottle.run(app, host=a.host, port=a.port, quiet=False)
        return

    if a.cmd == "restore":
        if not a.yes and input("現在のデータを置き換えます。よろしいですか？ [yes/no] ").strip() != "yes":
            print("中止しました")
            return
        from medsecuritymanager import backup
        manifest, saved = backup.restore_backup(a.zipfile)
        print(f"復元しました（{manifest.get('created_at')} 作成）。復元前のデータは {saved} に退避しました。")
        _boot()
        from medsecuritymanager import audit
        audit.log("restore", "system", None, f"バックアップから復元: {os.path.basename(a.zipfile)}")
        return

    db = _boot()
    from medsecuritymanager import audit, checklist, config

    if a.cmd in (None, "initdb"):
        print(f"DB を初期化しました: {config.settings.database_url}")
        if a.cmd is None:
            p.print_help()
    elif a.cmd == "create-admin":
        from medsecuritymanager.models import User
        from medsecuritymanager.security import hash_password, password_problems
        if User.get_or_none(User.username == a.username):
            sys.exit("同じユーザー名が既にあります")
        pw = getpass.getpass("パスワード: ")
        probs = password_problems(pw, a.username)
        if probs:
            sys.exit("パスワードが要件を満たしません: " + " / ".join(probs))
        if pw != getpass.getpass("パスワード（確認）: "):
            sys.exit("パスワードが一致しません")
        u = User.create(username=a.username, display_name=a.username, password_hash=hash_password(pw), role="admin")
        audit.log("create", "user", u.id, f"CLIで管理者作成: {a.username}")
        print("作成しました")
    elif a.cmd == "seed-demo":
        from medsecuritymanager import demo
        from medsecuritymanager.models import User
        if User.select().exists():
            sys.exit("既にデータがあります。初期化して投入する場合は reset-demo を使ってください。")
        with db.atomic():
            demo.seed()
        print("デモデータを投入しました。ログイン: admin / demo-admin-2026 ほか（README参照）")
    elif a.cmd == "reset-demo":
        from medsecuritymanager import demo
        demo.reset()
        print("デモデータを再投入しました")
    elif a.cmd == "backup":
        from medsecuritymanager import backup
        path = backup.create_backup(a.dir, keep=a.keep)
        audit.log("backup", "system", None, f"CLIでバックアップ作成: {os.path.basename(path)}")
        print(path)
    elif a.cmd == "import-checklist":
        tpl, changed = checklist.import_template(a.json, replace=a.replace)
        audit.log("import", "checklist_template", tpl.id, f"CLIで項目マスタ取込: {tpl.code}")
        print(f"{tpl.code} {tpl.edition}: " + ("取り込みました" if changed else "既に存在します（--replace で更新）"))
    elif a.cmd == "export-checklist":
        import json
        from medsecuritymanager.models import ChecklistTemplate
        tpl = ChecklistTemplate.get_or_none(ChecklistTemplate.code == a.code) or sys.exit("見つかりません")
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(checklist.export_template(tpl), f, ensure_ascii=False, indent=1)
        print(a.out)
    elif a.cmd == "verify-audit":
        ok, n, bad = audit.verify_chain()
        print(f"{n}件検査: " + ("正常" if ok else f"ID {bad} で不整合"))
        sys.exit(0 if ok else 1)
    elif a.cmd == "alerts":
        from medsecuritymanager import alerts
        for x in alerts.compute():
            print(f"[{x['level']}] {x['category']}: {x['title']} {x['detail']}")
    db.close()


if __name__ == "__main__":
    main()
