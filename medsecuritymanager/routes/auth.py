# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""ログイン・二要素認証・パスワード変更。"""
import datetime as dt

from bottle import request

from .. import audit, config
from ..models import User, now
from ..security import (dummy_verify, hash_password, new_totp_secret, password_problems, pw_fingerprint, qr_svg,
                        totp_match, totp_uri, verify_password)
from ..web import (app, clear_session, current_user, flash, login_user, redirect_to, render, require,
                   revoke_sessions, safe_path, save_session, session)


def _safe_next(n):
    n = safe_path(n)
    # ログイン・ログアウト画面自体には戻さない
    return "/" if n.startswith(("/login", "/logout")) else n


def _demo_guard(back="/account"):
    """公開デモでは、他の閲覧者が使えなくなる操作（パスワード・二要素認証の変更）を止める。"""
    if config.settings.demo_mode:
        flash("公開デモではパスワード・二要素認証は変更できません。", "warning")
        redirect_to(back)


@app.route("/login", method=["GET", "POST"])
def login():
    nxt = _safe_next(request.params.getunicode("next") or "/")
    if request.method == "GET":
        if current_user():
            redirect_to(nxt)
        return render("login.html", next=nxt, error=None)
    username = (request.forms.getunicode("username") or "").strip()
    password = request.forms.getunicode("password") or ""
    user = User.get_or_none(User.username == username) if username else None
    error = "ユーザー名またはパスワードが正しくありません。"
    if not user:
        dummy_verify(password)
    if user and user.locked_until and user.locked_until > now():
        audit.log("login_locked", "user", user.id, f"ロック中のログイン試行: {username}", user=user)
        return render("login.html", next=nxt,
                      error=f"一定回数失敗したためロックされています（{user.locked_until:%H:%M} まで）。")
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        if user:
            user.failed_count += 1
            if user.failed_count >= config.settings.max_login_failures:
                user.locked_until = now() + dt.timedelta(minutes=config.settings.lockout_minutes)
                user.failed_count = 0
            user.save()
        audit.log("login_failed", "user", user.id if user else None, f"ログイン失敗: {username}", user=user)
        return render("login.html", next=nxt, error=error)
    user.failed_count = 0
    user.locked_until = None
    user.save()
    if user.totp_enabled:
        login_user(user, mfa_done=False)
        s = dict(session())
        s["next"] = nxt
        save_session(s)
        redirect_to("/login/2fa")
    user.last_login_at = now()
    user.save()
    login_user(user)
    audit.log("login", "user", user.id, f"ログイン: {username}", user=user)
    redirect_to(nxt)


@app.route("/login/2fa", method=["GET", "POST"])
def login_2fa():
    s = session()
    user = User.get_or_none(User.id == s.get("uid")) if s.get("uid") else None
    # パスワード確認済みのセッションであること・無効化/パスワード変更/ロックされていないことを毎回確認
    if (not user or not user.totp_enabled or not user.is_active
            or s.get("fp") != pw_fingerprint(user.password_hash)
            or s.get("sn", "") != (user.session_nonce or "")):
        clear_session()
        redirect_to("/login")
    if user.locked_until and user.locked_until > now():
        clear_session()
        audit.log("login_locked", "user", user.id, "ロック中の二要素認証試行", user=user)
        redirect_to("/login")
    if request.method == "GET":
        return render("login_2fa.html", error=None)
    counter = totp_match(user.totp_secret, request.forms.get("code"), last_counter=user.totp_last_counter)
    if counter is not None:
        user.totp_last_counter = counter
        user.last_login_at = now()
        user.failed_count = 0
        user.save()
        nxt = _safe_next(s.get("next"))
        login_user(user)
        audit.log("login", "user", user.id, f"ログイン（二要素）: {user.username}", user=user)
        redirect_to(nxt)
    user.failed_count += 1
    if user.failed_count >= config.settings.max_login_failures:
        user.locked_until = now() + dt.timedelta(minutes=config.settings.lockout_minutes)
        user.failed_count = 0
        user.save()
        revoke_sessions(user)  # 他に保持されている二要素認証待ちのセッションも無効化
        clear_session()
        audit.log("login_locked", "user", user.id, "二要素認証の失敗でロック", user=user)
        redirect_to("/login")
    user.save()
    audit.log("login_failed", "user", user.id, "二要素認証コード誤り", user=user)
    return render("login_2fa.html", error="確認コードが正しくありません。")


@app.route("/logout", method=["GET", "POST"])
def logout():
    u = current_user()
    if u:
        audit.log("logout", "user", u.id, f"ログアウト: {u.username}")
        if request.method == "POST" and not config.settings.demo_mode:
            revoke_sessions(u)  # 盗まれたセッションCookieも使えなくする（他の端末もログアウトされる）
    clear_session()
    redirect_to("/login")


@app.route("/account")
@require()
def account():
    return render("account.html")


@app.route("/account/password", method=["GET", "POST"])
@require()
def change_password():
    user = current_user()
    if request.method == "GET":
        return render("password.html", errors=[])
    _demo_guard()
    cur = request.forms.getunicode("current") or ""
    new = request.forms.getunicode("new") or ""
    new2 = request.forms.getunicode("new2") or ""
    errors = []
    if not verify_password(cur, user.password_hash):
        errors.append("現在のパスワードが正しくありません")
    if new != new2:
        errors.append("新しいパスワードが一致しません")
    if verify_password(new, user.password_hash):
        errors.append("現在と同じパスワードは使えません")
    errors += password_problems(new, user.username)
    if errors:
        return render("password.html", errors=errors)
    user.password_hash = hash_password(new)
    user.password_changed_at = now()
    user.must_change_password = False
    user.save()
    login_user(user)
    audit.log("password_change", "user", user.id, "パスワード変更")
    flash("パスワードを変更しました")
    redirect_to("/account")


@app.route("/account/2fa", method=["GET", "POST"])
@require()
def setup_2fa():
    user = current_user()
    if request.method == "POST":
        _demo_guard()
        action = request.forms.get("action")
        if action == "disable":
            if not verify_password(request.forms.getunicode("password") or "", user.password_hash):
                flash("パスワードが正しくありません", "danger")
                redirect_to("/account/2fa")
            user.totp_enabled = False
            user.totp_secret = None
            user.save()
            audit.log("2fa_disable", "user", user.id, "二要素認証を無効化")
            flash("二要素認証を無効にしました", "warning")
            redirect_to("/account")
        secret = (request.forms.get("secret") or "").strip().upper()
        counter = totp_match(secret, request.forms.get("code"))
        if len(secret) >= 16 and counter is not None:
            user.totp_secret = secret
            user.totp_enabled = True
            user.totp_last_counter = counter
            user.save()
            audit.log("2fa_enable", "user", user.id, "二要素認証を有効化")
            flash("二要素認証を有効にしました")
            redirect_to("/account")
        flash("確認コードが正しくありません。端末の時刻がずれていないか確認してください。", "danger")
    secret = request.forms.get("secret") or new_totp_secret()
    uri = totp_uri(secret, user.username, config.APP_NAME)
    return render("twofa.html", secret=secret, uri=uri, qr=qr_svg(uri))
