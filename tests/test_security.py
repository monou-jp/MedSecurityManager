# SPDX-License-Identifier: AGPL-3.0-or-later
"""セキュリティ上の修正の回帰テスト（権限分離・リダイレクト・CSV・セッション）。"""
import re

from webtest import TestApp

from test_app import APP, csrf, db, login  # noqa: F401  （テスト用DB・デモデータの準備を共有）
import os

import pytest

from test_app import TMP


@pytest.fixture(autouse=True)
def _use_demo_db():
    from medsecuritymanager.db import init_db
    init_db("sqlite:///" + os.path.join(TMP, "test.db"))


def _facility_round_id(app):
    r = app.get("/checklist")
    return re.search(r'/checklist/rounds/(\d+)"', r.text).group(1)


# ---------------------------------------------------------------- 保守ベンダーの分離
def test_vendor_cannot_open_global_pages():
    app = login("vendor")
    for path in ("/vendors", "/checklist/compare", "/checklist/compare?kind=facility",
                 "/checklist/guideline", "/checklist/templates", "/vendors/connections/print"):
        r = app.get(path, expect_errors=True)
        assert r.status_int in (303, 403), path
        if r.status_int == 303:
            assert "/vendor-portal" in r.headers["Location"] or "/r/connections" in r.headers["Location"]


def test_vendor_cannot_open_facility_checklist_or_evidence():
    staff = login("hasegawa")
    rid = _facility_round_id(staff)
    r = staff.get(f"/checklist/rounds/{rid}")
    aid = re.search(r'/checklist/answers/(\d+)"', r.text).group(1)
    staff.post(f"/checklist/answers/{aid}/attach", {"csrf_token": csrf(staff)},
               upload_files=[("files", "evidence.pdf", b"%PDF-1.4 test")])
    from medsecuritymanager.models import Attachment
    db.connect(reuse_if_open=True)
    att = Attachment.select().where(Attachment.owner_type == "checklist_answer").order_by(Attachment.id.desc()).first()
    assert att is not None
    assert staff.get(f"/files/{att.id}").status_int == 200

    vendor = login("vendor")
    assert vendor.get(f"/checklist/rounds/{rid}", expect_errors=True).status_int == 403
    assert vendor.get(f"/files/{att.id}", expect_errors=True).status_int == 404


def test_vendor_fk_choices_are_scoped():
    from medsecuritymanager.models import RemoteConnection, User
    db.connect(reuse_if_open=True)
    vuser = User.get(User.username == "vendor")
    others = [c for c in RemoteConnection.select() if c.vendor_id != vuser.vendor_id]
    app = login("vendor")
    r = app.get("/r/worklogs/new")
    for c in others:
        assert f'<option value="{c.id}"' not in r.text
    if others:
        # 他社の接続を指定して登録しようとしてもエラーになる
        r = app.post("/r/worklogs/new", {"csrf_token": csrf(app), "connection": str(others[0].id),
                                         "started_at": "2026-10-01 10:00", "worker": "x", "purpose": "y"})
        assert r.status_int == 200 and "選択が正しくありません" in r.text


# ---------------------------------------------------------------- リダイレクト・入力
def test_safe_path():
    from medsecuritymanager.web import safe_path
    assert safe_path("/r/assets") == "/r/assets"
    for bad in ("//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", "", None,
                "/a\r\nSet-Cookie: x"):
        assert safe_path(bad) == "/"


def test_open_redirect_blocked_on_save():
    app = login("hasegawa")
    r = app.post("/r/tasks/new", {"csrf_token": csrf(app), "title": "redirect test", "status": "todo",
                                  "priority": "mid", "back": "//evil.example/"})
    assert r.status_int == 303
    assert "evil.example" not in r.headers["Location"]
    r = app.get("/login?next=//evil.example/")
    assert r.status_int in (200, 303)
    assert "evil.example" not in r.headers.get("Location", "")


def test_bad_sort_and_filter_do_not_crash():
    app = login("hasegawa")
    assert app.get("/r/assets?sort=save").status_int == 200
    assert app.get("/r/assets?sort=-__class__").status_int == 200
    assert app.get("/r/assets?department=abc").status_int == 200


def test_csv_formula_injection_escaped():
    from medsecuritymanager import util
    body = util.write_csv(["a", "b"], [["=HYPERLINK(\"http://x\")", "-12"], ["@SUM(1)", "+1"]]).decode("utf-8-sig")
    assert "'=HYPERLINK" in body and "'@SUM" in body and "'+1" in body and ",-12" in body
    assert util.read_csv(body)[0]["a"].startswith("=HYPERLINK")  # 再取込では元の値に戻る


def test_xml_with_dtd_rejected():
    from medsecuritymanager import vulns
    with pytest.raises(ValueError):
        vulns.parse('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rdf><item><title>&a;</title></item></rdf>')


# ---------------------------------------------------------------- セッション・ログ
def test_logout_revokes_stolen_cookie():
    app = login("incho")
    stolen = app.cookies["msm_session"]
    assert app.get("/").status_int == 200
    app.post("/logout", {"csrf_token": csrf(app)})
    thief = TestApp(APP)
    thief.set_cookie("msm_session", stolen)
    r = thief.get("/", expect_errors=True)
    assert r.status_int == 303 and "/login" in r.headers["Location"]


def test_forwarded_for_not_trusted_by_default():
    from medsecuritymanager.models import AuditLog
    app = TestApp(APP)
    f = app.get("/login").forms[0]
    f["username"], f["password"] = "nobody", "wrong-password-123"
    f.submit(headers={"X-Forwarded-For": "203.0.113.99"})
    db.connect(reuse_if_open=True)
    last = AuditLog.select().order_by(AuditLog.id.desc()).first()
    assert last.action == "login_failed" and last.ip != "203.0.113.99"


def test_security_headers():
    app = login("hasegawa")
    r = app.get("/")
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"


def test_setup_token_required_when_configured():
    from medsecuritymanager import checklist, config
    from medsecuritymanager.db import init_db
    from medsecuritymanager.models import User, create_tables
    init_db("sqlite:///" + os.path.join(TMP, "fresh_token.db"))
    db.connect(reuse_if_open=True)
    create_tables()
    checklist.ensure_templates()
    db.close()
    config.settings.setup_token = "s3cret-token"
    try:
        app = TestApp(APP)
        r = app.get("/setup")
        f = r.forms[0]
        f["facility_name"], f["username"] = "トークン病院", "admin1"
        f["password"] = f["password2"] = "abcdefgh12345"
        f["setup_token"] = "wrong"
        r = f.submit()
        assert r.status_int == 200 and "セットアップトークンが正しくありません" in r.text
        db.connect(reuse_if_open=True)
        assert not User.select().exists()
        f = r.forms[0]
        f["password"] = f["password2"] = "abcdefgh12345"
        f["setup_token"] = "s3cret-token"
        assert f.submit().status_int == 303
        db.connect(reuse_if_open=True)
        assert User.select().count() == 1
    finally:
        config.settings.setup_token = ""
