# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""スモークテスト: デモデータで全画面を各ロールで表示し、主要な操作を一通り実行する。

  pip install webtest pytest
  python -m pytest tests -q
"""
import os
import re
import sys
import tempfile

import pytest

TMP = tempfile.mkdtemp(prefix="msm-test-")
os.environ["MSM_CONFIG"] = os.path.join(TMP, "none.ini")
os.environ["MSM_PATHS_DATA_DIR"] = TMP
os.environ["MSM_PATHS_CUSTOM_DIR"] = os.path.join(TMP, "custom")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(TMP, "test.db")
os.environ["MSM_DEMO_RESET_HOURS"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from webtest import TestApp  # noqa: E402

from medsecuritymanager import demo  # noqa: E402
from medsecuritymanager.db import db  # noqa: E402
from medsecuritymanager.web import create_app  # noqa: E402

APP = create_app()
APP.catchall = False
db.connect(reuse_if_open=True)
demo.seed()
db.close()

PASSWORDS = {u: p for u, _, _, p in demo.DEMO_USERS}


def login(username):
    app = TestApp(APP)
    r = app.get("/login")
    form = r.forms[0]
    form["username"] = username
    form["password"] = PASSWORDS[username]
    r = form.submit()
    assert r.status_int == 303, r.text[:500]
    return app


def csrf(app):
    return app.cookies.get("msm_csrf")


def crawl(app, start="/", limit=400):
    """画面内のリンクを辿って 500 エラーが無いことを確認。"""
    seen, queue, errors = set(), [start], []
    while queue and len(seen) < limit:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        r = app.get(path, expect_errors=True)
        if r.status_int >= 500:
            errors.append((path, r.status_int, r.text[:2000]))
            continue
        if r.status_int in (301, 302, 303):
            loc = r.headers["Location"].replace("http://localhost:80", "").replace("http://localhost", "")
            queue.append(loc)
            continue
        if "text/html" not in r.content_type:
            continue
        for href in re.findall(r'href="(/[^"#]*)"', r.text):
            href = href.replace("&amp;", "&")
            if href.startswith("/static") or "/files/" in href or href.startswith("/logout"):
                continue
            if href not in seen:
                queue.append(href)
    return seen, errors


@pytest.mark.parametrize("username", ["admin", "joho", "incho", "shokuin", "vendor"])
def test_crawl_all_roles(username):
    app = login(username)
    seen, errors = crawl(app)
    assert not errors, errors[0]
    assert len(seen) > 5


def test_vendor_cannot_see_accounts():
    app = login("vendor")
    assert app.get("/accounts", expect_errors=True).status_int == 403
    assert app.get("/r/staff", expect_errors=True).status_int == 403


def test_checklist_answer_and_tasks():
    app = login("joho")
    r = app.get("/checklist")
    rid = re.search(r'/checklist/rounds/(\d+)"', r.text).group(1)
    r = app.get(f"/checklist/rounds/{rid}")
    aid = re.search(r'/checklist/answers/(\d+)"', r.text).group(1)
    r = app.post(f"/checklist/answers/{aid}", {"answer": "no", "target_on": "2027-03-31", "note": "テスト",
                                               "csrf_token": csrf(app)}, headers={"HX-Request": "true"})
    assert "保存しました" in r.text and "round-stats" in r.text
    r = app.post(f"/checklist/rounds/{rid}/tasks", {"csrf_token": csrf(app)})
    assert r.status_int == 303
    assert app.get(f"/checklist/rounds/{rid}/print").status_int == 200
    assert app.get(f"/checklist/rounds/{rid}/export.csv").content_type == "text/csv"


def test_csrf_required():
    app = login("joho")
    r = app.post("/r/tasks/new", {"title": "x"}, expect_errors=True)
    assert r.status_int == 403


def test_crud_and_csv_roundtrip():
    app = login("joho")
    r = app.post("/r/assets/new", {"mgmt_no": "T-999", "asset_type": "terminal", "name": "テスト端末",
                                   "status": "active", "eos_date": "2026-01-01", "csrf_token": csrf(app)})
    assert r.status_int == 303
    body = app.get("/r/assets/export.csv").body.decode("utf-8-sig")
    assert "テスト端末" in body
    up = ("file", "assets.csv", "管理番号,種別,名称・コンピュータ名,サポート終了日,医療機器\nT-999,端末（PC）,名称変更,R9.3.31,0\nX-1,サーバ,新サーバ,2030/1/1,はい\n".encode("cp932"))
    r = app.post("/r/assets/import", {"csrf_token": csrf(app)}, upload_files=[up])
    assert "新規 1件、更新 1件" in r.text


def test_account_reconcile():
    app = login("joho")
    r = app.get("/accounts")
    rid = re.search(r'/accounts/reviews/(\d+)"', r.text).group(1)
    r = app.get(f"/accounts/reviews/{rid}")
    assert "退職者のアカウント残存" in r.text
    assert "共有ID" in r.text
    assert "長期未使用" in r.text


def test_audit_chain_and_backup():
    from medsecuritymanager import audit, backup
    db.connect(reuse_if_open=True)
    ok, n, bad = audit.verify_chain()
    assert ok and n > 0
    path = backup.create_backup(os.path.join(TMP, "bk"))
    assert os.path.getsize(path) > 0
    db.close()
    manifest, saved = backup.restore_backup(path)
    assert manifest["app"] == "MedSecurityManager"


def test_tamper_detected():
    from medsecuritymanager import audit
    from medsecuritymanager.models import AuditLog
    db.connect(reuse_if_open=True)
    rec = AuditLog.select().order_by(AuditLog.id).first()
    original = rec.summary
    AuditLog.update(summary="改ざん").where(AuditLog.id == rec.id).execute()
    ok, _, bad = audit.verify_chain()
    AuditLog.update(summary=original).where(AuditLog.id == rec.id).execute()
    db.close()
    assert not ok and bad == rec.id


def test_totp():
    from medsecuritymanager import security
    s = security.new_totp_secret()
    assert security.verify_totp(s, security.totp_code(s))
    assert not security.verify_totp(s, "000000") or security.totp_code(s) == "000000"


# 一時ディレクトリの削除は conftest.py の pytest_sessionfinish で行う（他のテストモジュールと共有するため）


def test_more_operations():
    """ベンダーの作業記録・2FA・各種取込。"""
    app = login("vendor")
    r = app.post("/r/worklogs/new", {"started_at": "2026-10-01T10:00", "worker": "保守太郎", "purpose": "パッチ適用",
                                     "csrf_token": csrf(app)})
    assert r.status_int == 303
    app = login("joho")
    up = ("file", "vulns.csv", "ID,タイトル,製品,ベンダ,CVSS,公開日\nJVNDB-T-1,テスト脆弱性,CS-48,架空ネットワークス,8.1,2026/9/1\n".encode("utf-8"))
    r = app.post("/vulns/import", {"csrf_token": csrf(app)}, upload_files=[up]).follow()
    assert "JVNDB-T-1" in r.text
    xml = """<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
      xmlns:sec="http://jvn.jp/rss/mod_sec/3.0/" xmlns:dcterms="http://purl.org/dc/terms/">
      <item rdf:about="x"><title>UT-60 の脆弱性</title><link>https://jvndb.jvn.jp/x</link><sec:identifier>JVNDB-T-2</sec:identifier>
      <sec:cpe vendor="架空ネットワークス" product="UT-60" version="2.2">cpe:/h:x:ut-60</sec:cpe><sec:cvss score="7.5" severity="High" version="3.0"/>
      <dcterms:issued>2026-09-20T10:00+09:00</dcterms:issued></item></rdf:RDF>"""
    r = app.post("/vulns/import", {"csrf_token": csrf(app)}, upload_files=[("file", "jvn.xml", xml.encode())]).follow()
    assert "JVNDB-T-2" in r.text
    sysid = re.search(r'<option value="(\d+)">レセコン', app.get("/accounts").text).group(1)
    acc = "ユーザーID,氏名,最終ログイン,状態\nrece01,佐藤 花子,2026-01-01,有効\nguest,ゲスト,2026-10-01,有効\n"
    r = app.post("/accounts/import", {"csrf_token": csrf(app), "system": sysid, "profile": "auto",
                                      "inactive_days": "90", "transfer_days": "90"},
                 upload_files=[("file", "a.csv", acc.encode("cp932"))]).follow()
    assert "共有ID" in r.text and "長期未使用" in r.text
    # 2FA
    from medsecuritymanager import security
    r = app.get("/account/2fa")
    secret = re.search(r'name="secret" value="([A-Z2-7]+)"', r.text).group(1)
    setup_code = security.totp_code(secret)
    r = app.post("/account/2fa", {"csrf_token": csrf(app), "secret": secret, "code": setup_code})
    assert r.status_int == 303
    app2 = TestApp(APP)
    f = app2.get("/login").forms[0]
    f["username"], f["password"] = "joho", PASSWORDS["joho"]
    r = f.submit()
    assert r.headers["Location"].endswith("/login/2fa")
    # 設定時に使ったコードは再利用できない（リプレイ防止）
    r = app2.post("/login/2fa", {"csrf_token": app2.cookies["msm_csrf"], "code": setup_code})
    assert r.status_int == 200 and "正しくありません" in r.text
    import time
    r = app2.post("/login/2fa", {"csrf_token": app2.cookies["msm_csrf"],
                                 "code": security.totp_code(secret, time.time() + 30)})
    assert r.status_int == 303 and app2.get("/").status_int == 200


def test_setup_wizard_fresh_db():
    from medsecuritymanager.db import init_db
    from medsecuritymanager.models import create_tables
    from medsecuritymanager import checklist
    init_db("sqlite:///" + os.path.join(TMP, "fresh.db"))
    db.connect(reuse_if_open=True)
    create_tables()
    checklist.ensure_templates()
    db.close()
    app = TestApp(APP)
    r = app.get("/").follow()
    assert "初期設定" in r.text
    f = r.forms[0]
    f["facility_name"] = "テスト診療所"
    f["username"] = "kanri"
    f["password"] = f["password2"] = "Abcdefgh12345x"
    r = f.submit().follow()
    assert "部署" in r.text
    pick = lambda r, field: next(f for f in r.forms.values() if field in f.fields)  # noqa: E731
    r = pick(r, "departments").submit().follow()
    f = pick(r, "staff_lines")
    f["staff_lines"] = "1001,山田 太郎,診療部,医師\n1002,佐藤 花子,看護部,看護師"
    r = f.submit("next").follow()
    f = pick(r, "systems")
    f["systems"] = "電子カルテ,電子カルテ"
    r = f.submit().follow()
    assert "ダッシュボード" in r.text
    assert "テスト診療所" in r.text


def test_demo_click_login():
    """デモアカウントをクリック（フォーム送信）してログインできることを確認。"""
    from medsecuritymanager import config
    from medsecuritymanager.db import init_db
    init_db("sqlite:///" + os.path.join(TMP, "test.db"))
    config.settings.demo_mode = True
    try:
        app = TestApp(APP)
        app.reset()
        r = app.get("/login")
        assert "デモアカウント(クリックでログイン)" in r.text
        assert "佐藤 美咲" in r.text
        assert "木下 健" in r.text
        # 佐藤 美咲（一般職員）のデモログインフォームを送信
        demo_form = next(f for f in r.forms.values() if f.fields.get("username")
                         and f["username"].value == "shokuin")
        res = demo_form.submit()
        assert res.status_int == 303
        followed = res.follow()
        assert "佐藤 美咲" in followed.text
    finally:
        config.settings.demo_mode = False


def test_static_vendor_fonts():
    app = TestApp(APP)
    r = app.get("/static/vendor/bootstrap-icons/fonts/bootstrap-icons.woff2?e34853135f9e39acf64315236852cd5a")
    assert r.status_int == 200
    assert "font" in r.content_type or "octet-stream" in r.content_type
    r = app.get("/static/vendor/bootstrap-icons/fonts/bootstrap-icons.woff?e34853135f9e39acf64315236852cd5a")
    assert r.status_int == 200
    assert "font" in r.content_type or "octet-stream" in r.content_type
