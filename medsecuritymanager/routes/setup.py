# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""初期設定ウィザード（施設情報 → 管理者 → 部署 → 職員 → 標準マスタ）。"""
import hmac

from bottle import request

from .. import audit, config, seeds, util
from ..db import db
from ..models import Department, Staff, System, User, get_setting, now, set_setting
from ..security import hash_password, password_problems
from ..web import app, current_user, flash, login_user, redirect_to, render

STEPS = ["施設と管理者", "部署", "職員", "システム・標準データ", "完了"]


def _step():
    return util.parse_int(get_setting("setup_step", "1"), 1)


@app.route("/setup", method=["GET", "POST"])
def setup():
    no_user = not User.select().exists()
    if not no_user:
        u = current_user()
        if get_setting("setup_done") == "1":
            redirect_to("/")
        if not u or u.role != "admin":
            redirect_to("/login", next="/setup")
    step = 1 if no_user else max(2, _step())
    handler = {1: _step1, 2: _step2, 3: _step3, 4: _step4}.get(step)
    if not handler:
        redirect_to("/")
    return handler()


def _render(step, **kw):
    return render("setup.html", step=step, steps=STEPS, **kw)


def _step1():
    form = {k: request.forms.getunicode(k, "") for k in
            ("facility_name", "facility_type", "beds", "username", "display_name", "password", "password2")}
    if request.method == "GET":
        form.setdefault("facility_type", "hospital")
        return _render(1, form=form, errors=[])
    errors = []
    token = config.settings.setup_token
    if token and not hmac.compare_digest((request.forms.getunicode("setup_token") or "").encode(), token.encode()):
        audit.log("setup_denied", "settings", None, "初期設定: セットアップトークン不一致", user=None)
        errors.append("セットアップトークンが正しくありません")
    if not form["facility_name"].strip():
        errors.append("施設名を入力してください")
    if not form["username"].strip():
        errors.append("管理者のユーザー名を入力してください")
    if User.select().exists():  # 同時送信で管理者が2人作られないように
        redirect_to("/login")
    if form["password"] != form["password2"]:
        errors.append("パスワードが一致しません")
    errors += password_problems(form["password"], form["username"])
    if errors:
        return _render(1, form=form, errors=errors)
    with db.atomic():
        set_setting("facility_name", form["facility_name"].strip())
        set_setting("facility_type", form["facility_type"])
        set_setting("beds", form["beds"])
        user = User.create(username=form["username"].strip(), display_name=form["display_name"].strip() or "管理者",
                           password_hash=hash_password(form["password"]), role="admin", password_changed_at=now())
        set_setting("setup_step", "2")
    login_user(user)
    request.environ["msm.user"] = user
    audit.log("setup", "settings", None, f"初期設定: 施設 {form['facility_name']} / 管理者 {user.username}", user=user)
    redirect_to("/setup")


def _step2():
    if request.method == "GET":
        current = [d.name for d in Department.select()] or seeds.DEFAULT_DEPARTMENTS
        return _render(2, departments="\n".join(current))
    if request.forms.get("back"):
        redirect_to("/setup")
    names = [n.strip() for n in (request.forms.getunicode("departments") or "").splitlines() if n.strip()]
    seeds.seed_departments(names)
    set_setting("setup_step", "3")
    audit.log("setup", "departments", None, f"部署を{len(names)}件登録")
    redirect_to("/setup")


def _step3():
    if request.method == "GET":
        return _render(3, departments=list(Department.select()), staff_count=Staff.select().count())
    if request.forms.get("skip"):
        set_setting("setup_step", "4")
        redirect_to("/setup")
    text = request.forms.getunicode("staff_lines") or ""
    up = request.files.get("file")
    if up and up.raw_filename:
        text = util.decode_bytes(up.file.read())
    n = 0
    depts = {d.name: d for d in Department.select()}
    with db.atomic():
        first = text.strip().splitlines()[0] if text.strip() else ""
        rows = util.read_csv(text if "氏名" in first else "職員番号,氏名,部署,職種\n" + text.strip())
        for r in rows:
            name = r.get("氏名") or r.get("name")
            if not name:
                continue
            dname = r.get("部署") or ""
            dept = depts.get(dname)
            if dname and not dept:
                dept = Department.create(name=dname, sort=900)
                depts[dname] = dept
            code = r.get("職員番号") or None
            st = Staff.get_or_none(Staff.code == code) if code else None
            if st:
                st.name, st.department, st.job_title = name, dept, r.get("職種") or st.job_title
                st.save()
            else:
                Staff.create(code=code, name=name, department=dept, job_title=r.get("職種"))
            n += 1
    audit.log("setup", "staff", None, f"職員を{n}件登録")
    flash(f"職員を{n}名登録しました。続けて登録するか「次へ」を押してください。")
    if request.forms.get("next"):
        set_setting("setup_step", "4")
    redirect_to("/setup")


def _step4():
    if request.method == "GET":
        return _render(4, manager=get_setting("security_manager", ""))
    set_setting("security_manager", request.forms.getunicode("security_manager") or "")
    for line in (request.forms.getunicode("systems") or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if parts and parts[0]:
            System.get_or_create(name=parts[0], defaults={"category": parts[1] if len(parts) > 1 else None})
    if request.forms.get("zones"):
        seeds.seed_zones()
    if request.forms.get("bcp"):
        seeds.seed_bcp()
    set_setting("setup_step", "5")
    set_setting("setup_done", "1")
    audit.log("setup", "settings", None, "初期設定完了")
    flash("初期設定が完了しました。まずはチェックリストの回答とIT資産台帳の登録から始めましょう。")
    redirect_to("/")
