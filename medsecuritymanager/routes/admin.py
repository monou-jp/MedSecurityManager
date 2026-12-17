# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""管理: ユーザー・設定・操作ログ・システムバックアップ・マスタ。"""
import os
import secrets

from bottle import HTTPResponse, abort, request

from .. import alerts, audit, backup, config, util
from ..hooks import hooks
from ..models import ROLES, AuditLog, Staff, User, Vendor, get_setting, now, set_setting
from ..resources import REGISTRY
from ..security import hash_password
from ..web import app, current_user, flash, redirect_to, render, require


@app.route("/admin")
@require("masters.edit")
def admin_index():
    return render("admin/index.html", registry=REGISTRY, plugins=hooks.loaded,
                  user_count=User.select().count(), log_count=AuditLog.select().count())


# ---------------------------------------------------------------- ユーザー
@app.route("/admin/users")
@require("admin")
def users():
    return render("admin/users.html", users=list(User.select().order_by(User.role, User.username)), now=now())


def _temp_password():
    return "Tmp-" + secrets.token_urlsafe(12) + "9a"


def _demo_guard(uid):
    """公開デモでは既存ユーザー（デモアカウント）の変更を止める。"""
    if config.settings.demo_mode and uid:
        flash("公開デモでは既存ユーザーの変更・パスワード初期化はできません。", "warning")
        redirect_to("/admin/users")


@app.route("/admin/users/new", method=["GET", "POST"])
@app.route("/admin/users/<uid:int>", method=["GET", "POST"])
@require("admin")
def user_edit(uid=None):
    u = User.get_or_none(User.id == uid) if uid else User(role="staff", is_active=True)
    if uid and not u:
        abort(404)
    ctx = dict(u=u, vendors=list(Vendor.select()), staff=list(Staff.select().order_by(Staff.code)), temp=None,
               errors=[])
    if request.method == "GET":
        return render("admin/user_form.html", **ctx)
    _demo_guard(uid)
    before = audit.snapshot(u) if uid else {}
    u.username = (request.forms.getunicode("username") or "").strip()
    u.display_name = (request.forms.getunicode("display_name") or "").strip() or u.username
    role = request.forms.get("role")
    u.role = role if role in ROLES else "staff"
    vid = util.parse_int(request.forms.get("vendor")) if u.role == "vendor" else None
    u.vendor = vid if vid and Vendor.get_or_none(Vendor.id == vid) else None
    sid = util.parse_int(request.forms.get("staff"))
    u.staff = sid if sid and Staff.get_or_none(Staff.id == sid) else None
    me = current_user()
    u.is_active = bool(request.forms.get("is_active")) or (uid == me.id)
    errors = []
    if not u.username:
        errors.append("ユーザー名は必須です")
    dup = User.get_or_none((User.username == u.username) & (User.id != (uid or 0)))
    if dup:
        errors.append("同じユーザー名が既にあります")
    if u.role == "vendor" and not u.vendor:
        errors.append("保守ベンダーのユーザーは所属ベンダーを選択してください")
    if uid == me.id and u.role != "admin":
        errors.append("自分自身の管理者権限は外せません")
    if errors:
        ctx["errors"] = errors
        return render("admin/user_form.html", **ctx)
    temp = None
    if not uid:
        temp = _temp_password()
        u.password_hash = hash_password(temp)
        u.must_change_password = True
    u.save()
    if uid:
        audit.log("update", "user", u.id, f"ユーザー更新: {u.username}", audit.diff(before, audit.snapshot(u)))
        flash("保存しました")
        redirect_to("/admin/users")
    audit.log("create", "user", u.id, f"ユーザー作成: {u.username}（{u.role_label}）")
    ctx.update(u=u, temp=temp)
    return render("admin/user_form.html", **ctx)


@app.post("/admin/users/<uid:int>/action")
@require("admin")
def user_action(uid):
    u = User.get_or_none(User.id == uid) or abort(404)
    _demo_guard(uid)
    action = request.forms.get("action")
    temp = None
    if action == "reset_password":
        temp = _temp_password()
        u.password_hash = hash_password(temp)
        u.must_change_password = True
        msg = "パスワードを初期化"
    elif action == "unlock":
        u.locked_until, u.failed_count = None, 0
        msg = "ロック解除"
    elif action == "reset_2fa":
        u.totp_enabled, u.totp_secret = False, None
        msg = "二要素認証をリセット"
    elif action == "revoke_sessions":
        msg = "全セッションを強制ログアウト"
    else:
        abort(400)
    if action in ("reset_password", "revoke_sessions"):
        u.session_nonce = secrets.token_hex(8)
    u.save()
    audit.log("update", "user", u.id, f"{msg}: {u.username}")
    if temp:
        return render("admin/user_form.html", u=u, vendors=list(Vendor.select()), staff=list(Staff.select()),
                      temp=temp, errors=[])
    flash(f"{u.username}: {msg}しました")
    redirect_to(f"/admin/users/{uid}")


# ---------------------------------------------------------------- 設定
SETTING_FIELDS = [
    ("facility_name", "施設名", "text"),
    ("facility_type", "施設種別", "text"),
    ("security_manager", "医療情報システム安全管理責任者（氏名・役職）", "text"),
    ("eos_warn_days", "サポート終了の警告開始（日前）", "int"),
    ("doc_warn_days", "規程見直し期限の警告開始（日前）", "int"),
    ("drill_interval_days", "BCP訓練の実施間隔（日）", "int"),
    ("training_interval_days", "セキュリティ研修の実施間隔（日）", "int"),
    ("remote_review_days", "外部接続点の確認間隔（日）", "int"),
    ("inactive_days", "アカウント長期未使用の判定（日）", "int"),
    ("transfer_days", "異動者として検出する期間（日）", "int"),
    ("shared_id_patterns", "共有IDとみなすパターン（正規表現）", "text"),
]


@app.route("/admin/settings", method=["GET", "POST"])
@require("admin")
def settings_view():
    from ..accounts import DEFAULT_SHARED_PATTERNS
    defaults = dict(alerts.DEFAULTS, inactive_days=90, transfer_days=90, shared_id_patterns=DEFAULT_SHARED_PATTERNS)
    if request.method == "POST":
        changes = {}
        for key, _, typ in SETTING_FIELDS:
            v = (request.forms.getunicode(key) or "").strip()
            if typ == "int" and v and not v.isdigit():
                flash(f"{key} は数値で入力してください", "danger")
                continue
            if key == "shared_id_patterns" and v:
                import re
                try:
                    re.compile(v)
                except re.error:
                    flash("共有IDパターンの正規表現が正しくありません", "danger")
                    continue
            old = get_setting(key, "")
            if old != v:
                set_setting(key, v)
                changes[key] = [old, v]
        if changes:
            audit.log("update", "settings", None, "設定変更", changes)
        flash("保存しました")
        redirect_to("/admin/settings")
    values = {k: get_setting(k, "") for k, _, _ in SETTING_FIELDS}
    return render("admin/settings.html", fields=SETTING_FIELDS, values=values, defaults=defaults)


# ---------------------------------------------------------------- 操作ログ
def _log_query():
    q = AuditLog.select()
    kw = request.query.get("q", "").strip()
    if kw:
        q = q.where(AuditLog.summary.contains(kw) | AuditLog.username.contains(kw) | AuditLog.target_type.contains(kw))
    act = request.query.get("action")
    if act:
        q = q.where(AuditLog.action == act)
    d1, d2 = util.parse_date(request.query.get("from")), util.parse_date(request.query.get("to"))
    if d1:
        q = q.where(AuditLog.at >= d1)
    if d2:
        import datetime as dt
        q = q.where(AuditLog.at < d2 + dt.timedelta(days=1))
    return q.order_by(AuditLog.id.desc())


@app.route("/admin/audit")
@require("audit.view")
def audit_view():
    q = _log_query()
    page = max(1, util.parse_int(request.query.get("page"), 1))
    total = q.count()
    actions = [r.action for r in AuditLog.select(AuditLog.action).distinct()]
    return render("admin/audit.html", logs=list(q.paginate(page, 100)), total=total, page=page,
                  pages=(total + 99) // 100, actions=sorted(actions), verify=None)


@app.post("/admin/audit/verify")
@require("audit.view")
def audit_verify():
    ok, n, bad = audit.verify_chain()
    audit.log("verify", "audit", None, f"操作ログ改ざん検査: {'正常' if ok else '不整合 ID=' + str(bad)}（{n}件）")
    flash(f"操作ログ {n}件を検査しました: " + ("改ざんは検出されませんでした" if ok else f"ID {bad} で不整合を検出しました"),
          "success" if ok else "danger")
    redirect_to("/admin/audit")


@app.route("/admin/audit/export.csv")
@require("audit.view")
def audit_export():
    rows = [[l.id, l.at.strftime("%Y-%m-%d %H:%M:%S"), l.username, l.action, l.target_type, l.target_id, l.summary,
             l.ip, l.hash] for l in _log_query()]
    audit.log("export", "audit", None, f"操作ログCSV出力 {len(rows)}件")
    body = util.write_csv(["ID", "日時", "ユーザー", "操作", "対象", "対象ID", "内容", "IP", "ハッシュ"], rows)
    return HTTPResponse(body, headers={"Content-Type": "text/csv; charset=utf-8",
                                       "Content-Disposition": f'attachment; filename="audit_{util.today():%Y%m%d}.csv"'})


# ---------------------------------------------------------------- バックアップ
@app.route("/admin/backup", method=["GET", "POST"])
@require("admin")
def system_backup():
    if request.method == "POST":
        path = backup.create_backup(keep=util.parse_int(get_setting("backup_keep", "14"), 14))
        audit.log("backup", "system", None, f"システムバックアップ作成: {os.path.basename(path)}")
        flash(f"バックアップを作成しました: {os.path.basename(path)}")
        redirect_to("/admin/backup")
    files = []
    if os.path.isdir(config.settings.backup_dir):
        for f in sorted(os.listdir(config.settings.backup_dir), reverse=True):
            if f.endswith(".zip"):
                p = os.path.join(config.settings.backup_dir, f)
                files.append(dict(name=f, size=os.path.getsize(p)))
    return render("admin/backup.html", files=files, backup_dir=config.settings.backup_dir)


@app.route("/admin/backup/<name>")
@require("admin")
def download_backup(name):
    if "/" in name or "\\" in name or name.startswith(".") or not name.endswith(".zip"):
        abort(400)
    p = os.path.join(config.settings.backup_dir, name)
    if not os.path.exists(p):
        abort(404)
    audit.log("export", "system", None, f"システムバックアップをダウンロード: {name}")
    with open(p, "rb") as f:
        body = f.read()
    return HTTPResponse(body, headers={"Content-Type": "application/zip",
                                       "Content-Disposition": f'attachment; filename="{name}"'})
