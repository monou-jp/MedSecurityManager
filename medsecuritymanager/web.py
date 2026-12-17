# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""Webアプリ本体（Bottle）。認証・権限・CSRF・テンプレート描画・共通処理。"""
import datetime as dt
import functools
import hashlib
import json
import logging
import mimetypes
import os
import secrets

import bottle
from bottle import HTTPError, HTTPResponse, abort, request, response
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from . import config, util
from .db import db
from .hooks import hooks
from .models import ROLES, Attachment, User

log = logging.getLogger(__name__)
app = bottle.Bottle()
bottle.BaseRequest.MEMFILE_MAX = 1024 * 1024 * 2

SESSION_COOKIE = "msm_session"
CSRF_COOKIE = "msm_csrf"
FLASH_COOKIE = "msm_flash"

# ---------------------------------------------------------------- 権限
# ロールごとの権限。custom/permissions.json で上書き可能。
DEFAULT_PERMS = {
    "admin": ["*"],
    "manager": ["dashboard", "checklist.view", "checklist.edit", "vendor_checklist.edit",
                "tasks.view", "tasks.edit", "assets.view", "assets.edit", "accounts.view", "accounts.edit",
                "backups.view", "backups.edit", "vendors.view", "vendors.edit", "worklog.view", "worklog.edit",
                "bcp.view", "bcp.edit", "docs.view", "docs.edit", "vulns.view", "vulns.edit",
                "training.view", "training.edit", "masters.edit", "staff.view", "staff.edit",
                "audit.view", "summary.view"],
    "executive": ["dashboard", "checklist.view", "tasks.view", "assets.view", "backups.view",
                  "vendors.view", "worklog.view", "bcp.view", "docs.view", "vulns.view", "training.view",
                  "audit.view", "summary.view"],
    "staff": ["dashboard", "checklist.view", "tasks.view", "bcp.view", "docs.view", "training.view"],
    # 保守ベンダー: 自社に紐づく資産・接続・作業記録・事業者確認用チェックリストのみ
    "vendor": ["vendor.portal", "assets.view", "vendors.view", "worklog.view", "worklog.edit",
               "vendor_checklist.edit", "checklist.view"],
}
_perms_cache = None


def role_perms():
    global _perms_cache
    if _perms_cache is None:
        perms = {k: set(v) for k, v in DEFAULT_PERMS.items()}
        path = os.path.join(config.settings.custom_dir, "permissions.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for role, lst in json.load(f).items():
                    perms[role] = set(lst)
        _perms_cache = perms
    return _perms_cache


def has_perm(perm, user=None):
    user = user if user is not None else current_user()
    if not user:
        return False
    p = role_perms().get(user.role, set())
    return "*" in p or perm in p


def is_vendor_user(user=None):
    user = user if user is not None else current_user()
    return bool(user and user.role == "vendor")


# ---------------------------------------------------------------- URL
def url(path="/", **query):
    if config.settings.base_path_set:
        base = config.settings.base_path
    else:
        base = request.script_name.rstrip("/") if request.environ else ""
    u = base + (path if path.startswith("/") else "/" + path)
    if query:
        from urllib.parse import urlencode
        u += "?" + urlencode({k: v for k, v in query.items() if v not in (None, "")})
    return u


def safe_path(p, default="/"):
    """リダイレクト先として安全なアプリ内パスだけを返す（オープンリダイレクト対策）。

    "/" で始まり、"//"・"/\\"（プロトコル相対URL）や制御文字を含まないものだけを許可する。
    """
    if not p or not isinstance(p, str) or not p.startswith("/"):
        return default
    if p.startswith("//") or p.startswith("/\\") or "\\" in p or any(ord(c) < 32 for c in p):
        return default
    return p


def redirect_to(path, **query):
    # 現在の response を複製して投げる（設定済みの Cookie を失わないため）
    res = response.copy(cls=HTTPResponse)
    res.status = 303
    res.body = ""
    res.set_header("Location", url(path, **query))
    raise res


def client_ip():
    """操作ログに記録する接続元IP。X-Forwarded-For は trust_proxy=true のときだけ信頼する（偽装対策）。"""
    if config.settings.trust_proxy:
        xff = request.environ.get("HTTP_X_FORWARDED_FOR", "")
        if xff:
            return xff.split(",")[-1].strip()[:64]
    return (request.environ.get("REMOTE_ADDR") or "")[:64]


# ---------------------------------------------------------------- セッション
def _set_cookie(name, value, max_age=None, httponly=True):
    kw = dict(path=url("/").rstrip("/") or "/", httponly=httponly, secure=config.settings.cookie_secure,
              samesite="Lax")
    if max_age is not None:
        kw["max_age"] = max_age
    response.set_cookie(name, value, **kw)


def session():
    if "msm.session" not in request.environ:
        from .security import unsign
        data = unsign(request.get_cookie(SESSION_COOKIE) or "") or {}
        if data.get("exp", 0) < dt.datetime.now().timestamp():
            data = {}
        request.environ["msm.session"] = data
    return request.environ["msm.session"]


def save_session(data):
    from .security import sign
    data = dict(data)
    data["exp"] = (dt.datetime.now() + dt.timedelta(minutes=config.settings.session_minutes)).timestamp()
    request.environ["msm.session"] = data
    _set_cookie(SESSION_COOKIE, sign(data))


def clear_session():
    request.environ["msm.session"] = {}
    response.delete_cookie(SESSION_COOKIE, path=url("/").rstrip("/") or "/")


def login_user(user, mfa_done=True):
    from .security import pw_fingerprint
    save_session({"uid": user.id, "fp": pw_fingerprint(user.password_hash), "sn": user.session_nonce or "",
                  "mfa": mfa_done})
    request.environ.pop("msm.user", None)


def revoke_sessions(user):
    """このユーザーの発行済みセッションをすべて無効化する（ログアウト・権限変更・無効化時）。"""
    user.session_nonce = secrets.token_hex(8)
    user.save()


def current_user():
    """2段階認証まで完了したログインユーザー（未ログインなら None）。"""
    if "msm.user" in request.environ:
        return request.environ["msm.user"]
    from .security import pw_fingerprint
    s = session()
    user = None
    if s.get("uid") and s.get("mfa"):
        u = User.get_or_none(User.id == s["uid"])
        if (u and u.is_active and s.get("fp") == pw_fingerprint(u.password_hash)
                and s.get("sn", "") == (u.session_nonce or "")):
            user = u
            # 無操作タイムアウト: 操作があれば有効期限を延長（有効期間の半分を過ぎたら再発行）
            left = s.get("exp", 0) - dt.datetime.now().timestamp()
            if left < config.settings.session_minutes * 30:
                save_session(s)
    request.environ["msm.user"] = user
    return user


def csrf_token():
    tok = request.environ.get("msm.csrf") or request.get_cookie(CSRF_COOKIE)
    if not tok:
        tok = secrets.token_urlsafe(24)
        _set_cookie(CSRF_COOKIE, tok)
    request.environ["msm.csrf"] = tok
    return tok


def check_csrf():
    sent = request.forms.get("csrf_token") or request.headers.get("X-CSRF-Token")
    cookie = request.get_cookie(CSRF_COOKIE)
    if not cookie or not sent or not secrets.compare_digest(sent, cookie):
        abort(403, "CSRFトークンが一致しません。画面を再読み込みしてやり直してください。")


# ---------------------------------------------------------------- フラッシュ
def flash(message, level="success"):
    msgs = request.environ.setdefault("msm.flash_out", [])
    msgs.append([level, message])
    from .security import sign
    _set_cookie(FLASH_COOKIE, sign({"m": msgs}))


def pop_flash():
    from .security import unsign
    data = unsign(request.get_cookie(FLASH_COOKIE) or "")
    if data:
        response.delete_cookie(FLASH_COOKIE, path=url("/").rstrip("/") or "/")
        return data.get("m", [])
    return []


# ---------------------------------------------------------------- デコレータ
def require(perm=None):
    """ログイン必須＋権限チェック。perm=None はログインのみ。"""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            user = current_user()
            if not user:
                redirect_to("/login", next=request.path + ("?" + request.query_string if request.query_string else ""))
            if user.must_change_password and request.path not in ("/account/password", "/logout"):
                redirect_to("/account/password")
            if (config.settings.require_2fa_for_admin and user.role == "admin"
                    and not user.totp_enabled and not request.path.startswith("/account")
                    and request.path != "/logout"):
                flash("管理者は二要素認証の設定が必須です。", "warning")
                redirect_to("/account/2fa")
            if perm and not has_perm(perm, user):
                abort(403, "この操作を行う権限がありません。")
            return fn(*a, **kw)
        return wrapper
    return deco


# ---------------------------------------------------------------- テンプレート
def _template_dirs():
    return [os.path.join(config.settings.custom_dir, "templates"),
            os.path.join(config.PKG_DIR, "templates")]


jinja = Environment(loader=ChoiceLoader([FileSystemLoader(d) for d in _template_dirs()]),
                    autoescape=select_autoescape(["html", "xml"]), trim_blocks=True, lstrip_blocks=True)


def nl2br(s):
    return Markup("<br>".join(escape(s or "").split("\n")))


jinja.filters.update({
    "d": util.fmt_date, "wareki": util.wareki, "nl2br": nl2br,
    "dt": lambda v: v.strftime("%Y/%m/%d %H:%M") if v else "",
    "yen": lambda v: f"{v:,}" if v is not None else "",
    "days": util.days_until,
})


def nav_items():
    """ナビゲーション定義（権限で絞り込み）。プラグインからも追加可能。"""
    items = [
        ("ダッシュボード", "/", "speedometer2", "dashboard"),
        ("ベンダーポータル", "/vendor-portal", "briefcase", "vendor.portal"),
        ("チェックリスト", "/checklist", "ui-checks", "checklist.view"),
        ("改善タスク", "/tasks", "list-check", "tasks.view"),
        ("IT資産台帳", "/r/assets", "pc-display", "assets.view"),
        ("アカウント棚卸し", "/accounts", "people", "accounts.view"),
        ("バックアップ", "/backups", "hdd-stack", "backups.view"),
        ("ベンダー・外部接続", "/vendors", "plug", "vendors.view"),
        ("インシデント・BCP", "/bcp", "life-preserver", "bcp.view"),
        ("規程・文書", "/r/documents", "folder2-open", "docs.view"),
        ("脆弱性情報", "/vulns", "shield-exclamation", "vulns.view"),
        ("研修記録", "/r/trainings", "mortarboard", "training.view"),
    ]
    user = current_user()
    if user.role == "vendor":
        # 保守ベンダーは自社分に絞り込まれる画面だけを表示
        items = [("ベンダーポータル", "/vendor-portal", "briefcase", "vendor.portal"),
                 ("保守対象の資産", "/r/assets", "pc-display", "assets.view"),
                 ("接続点", "/r/connections", "plug", "vendors.view"),
                 ("リモート作業記録", "/r/worklogs", "journal-text", "worklog.view")]
    out = [dict(label=l, url=u, icon=i) for l, u, i, p in items
           if has_perm(p) and (p != "vendor.portal" or user.role == "vendor")]
    for m in hooks.menu:
        if not m.get("perm") or has_perm(m["perm"]):
            out.append(m)
    return out


def render(_template_name, **ctx):
    from . import demo
    from .models import get_setting
    user = current_user()
    base = dict(
        user=user, url=url, csrf_token=csrf_token, has_perm=has_perm, settings=config.settings,
        app_name=config.APP_NAME, app_version=config.APP_VERSION, app_subtitle=config.APP_SUBTITLE,
        facility_name=get_setting("facility_name", ""), nav=nav_items() if user else [],
        flashes=pop_flash(), request=request, today=util.today(), ROLES=ROLES,
        vendor_url=config.VENDOR_URL, source_url=config.settings.source_url, fy=util.fiscal_year(), wareki_fy=util.wareki_fy,
        demo_accounts=demo.DEMO_ACCOUNTS if config.settings.demo_mode else [],
    )
    base.update(ctx)
    return jinja.get_template(_template_name).render(**base)


# ---------------------------------------------------------------- 添付ファイル
def save_upload(upload, owner_type, owner_id, note=None):
    if upload is None or not getattr(upload, "raw_filename", None):
        return None
    name = upload.raw_filename
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in config.settings.allowed_ext:
        raise ValueError(f"添付できない拡張子です: .{ext}")
    data = upload.file.read(config.settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > config.settings.max_upload_mb * 1024 * 1024:
        raise ValueError(f"ファイルサイズは {config.settings.max_upload_mb}MB までです")
    os.makedirs(config.settings.upload_dir, exist_ok=True)
    stored = f"{dt.date.today():%Y%m}/{secrets.token_hex(16)}.{ext}"
    path = os.path.join(config.settings.upload_dir, stored)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    user = current_user()
    att = Attachment.create(owner_type=owner_type, owner_id=owner_id, original_name=name,
                            stored_name=stored, content_type=mimetypes.guess_type(name)[0],
                            size=len(data), sha256=hashlib.sha256(data).hexdigest(), note=note,
                            uploaded_by=user.display_name if user else None)
    from . import audit
    audit.log("upload", owner_type, owner_id, f"添付: {name}", {"attachment_id": att.id, "sha256": att.sha256})
    return att


def attachments_for(owner_type, owner_id):
    return list(Attachment.select().where((Attachment.owner_type == owner_type) &
                                          (Attachment.owner_id == owner_id)).order_by(Attachment.id))


# ---------------------------------------------------------------- リクエスト前後
@app.hook("before_request")
def _before():
    request.environ.pop("msm.user", None)
    db.connect(reuse_if_open=True)
    path = request.path
    if path.startswith("/static/"):
        return
    if config.settings.demo_mode:
        from . import demo
        demo.maybe_auto_reset()
    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        check_csrf()
    if path not in ("/setup", "/setup/") and not path.startswith("/static"):
        from .models import User as U
        if not U.select().exists():
            redirect_to("/setup")


@app.hook("after_request")
def _after():
    response.set_header("X-Frame-Options", "SAMEORIGIN")
    response.set_header("X-Content-Type-Options", "nosniff")
    response.set_header("Referrer-Policy", "same-origin")
    response.set_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    # 外部通信しない前提のため、読み込み元を自サイトに限定（Alpine.js が eval を使うため unsafe-eval が必要）
    response.set_header("Content-Security-Policy",
                        "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
                        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
                        "connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
                        "frame-ancestors 'self'")
    if config.settings.cookie_secure:
        response.set_header("Strict-Transport-Security", "max-age=31536000")
    if not request.path.startswith("/static/"):
        response.set_header("Cache-Control", "no-store")
    if not db.is_closed():
        db.close()


@app.route("/static/<path:path>")
def static(path):
    return bottle.static_file(path, root=os.path.join(config.PKG_DIR, "static"))


def _error_page(err):
    try:
        return render("error.html", error=err)
    except Exception:
        return f"<h1>{err.status}</h1><p>{escape(err.body)}</p>"


for code in (400, 403, 404, 405, 500):
    app.error(code)(_error_page)


def create_app():
    """アプリ生成（WSGI/CGI/開発サーバ共通の入口）。"""
    from .db import init_db
    from .models import create_tables
    init_db()
    db.connect(reuse_if_open=True)
    create_tables()
    from . import checklist
    checklist.ensure_templates()
    db.close()
    hooks.load_plugins(os.path.join(config.settings.custom_dir, "plugins"))
    from . import routes  # noqa: F401  ルート登録
    for setup in hooks.route_setups:
        setup(app)
    return app


__all__ = ["app", "create_app", "render", "require", "url", "redirect_to", "safe_path", "flash", "current_user",
           "has_perm", "HTTPError", "abort", "request", "response"]


@app.route("/favicon.ico")
def favicon():
    return bottle.static_file("favicon.svg", root=os.path.join(config.PKG_DIR, "static"), mimetype="image/svg+xml")
