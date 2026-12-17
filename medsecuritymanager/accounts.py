# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""アカウント棚卸し: システム別アカウントCSVの取込と職員名簿との突合。"""
import glob
import json
import os
import re

from . import config, util
from .db import db
from .hooks import hooks
from .models import (Account, AccountFinding, AccountImport, AccountReview, Staff, get_setting)

# 標準の列名ゆらぎ（Excel・各システムのCSV出力でよく見る列名）
ALIASES = {
    "account_id": ["ユーザーID", "ユーザID", "利用者ID", "ログインID", "アカウント", "アカウントID", "ID",
                   "account_id", "user_id", "userid", "username", "login", "samaccountname"],
    "display_name": ["氏名", "名前", "表示名", "利用者名", "ユーザー名", "name", "display_name", "displayname", "cn"],
    "staff_code": ["職員番号", "職員コード", "社員番号", "職員ID", "staff_code", "employee_id", "employeeid"],
    "department": ["部署", "所属", "所属部署", "診療科", "department"],
    "is_admin": ["管理者", "管理者権限", "権限", "ロール", "役割", "admin", "is_admin", "role"],
    "is_enabled": ["有効", "状態", "ステータス", "利用状態", "enabled", "is_enabled", "status", "useraccountcontrol"],
    "last_login": ["最終ログイン", "最終ログイン日", "最終ログイン日時", "最終利用日", "last_login",
                   "lastlogon", "lastlogontimestamp", "last_logon"],
    "is_shared": ["共有", "共用", "共有ID", "shared", "is_shared"],
}
ADMIN_WORDS = ("admin", "管理", "administrator", "root", "super", "システム管理")
DISABLED_WORDS = ("無効", "停止", "disabled", "false", "0", "ロック", "locked", "削除", "inactive", "×", "x", "no",
                  "いいえ", "n", "514", "66050")
DEFAULT_SHARED_PATTERNS = r"共用|共有|shared|guest|test|temp|dummy|demo|common|^user\d*$|^ward|^nurse\d*$|^ope\d*$|^administrator$|^admin$"


def profiles():
    """custom/import_profiles/accounts_*.json に列対応を定義すると選択肢に出る。"""
    out = {"auto": {"label": "自動判定（標準の列名）"}}
    for f in sorted(glob.glob(os.path.join(config.settings.custom_dir, "import_profiles", "accounts_*.json"))):
        with open(f, encoding="utf-8") as fh:
            p = json.load(fh)
        out[os.path.basename(f)[9:-5]] = p
    for key, imp in hooks.account_importers.items():
        out[key] = {"label": imp["label"], "parser": imp["parse"]}
    return out


def _pick(row, field, mapping):
    if mapping and mapping.get(field):
        return row.get(mapping[field], "")
    lower = {k.lower(): v for k, v in row.items()}
    for a in ALIASES[field]:
        if a.lower() in lower:
            return lower[a.lower()]
    return ""


def parse_rows(text, profile_key="auto"):
    prof = profiles().get(profile_key) or {}
    if "parser" in prof:
        return prof["parser"](text)
    rows = util.read_csv(text)
    mapping = prof.get("columns") or {}
    admin_words = tuple(prof.get("admin_values", ADMIN_WORDS))
    disabled_words = tuple(prof.get("disabled_values", DISABLED_WORDS))
    out = []
    for r in rows:
        aid = _pick(r, "account_id", mapping).strip()
        if not aid:
            continue
        admin_raw = str(_pick(r, "is_admin", mapping)).lower()
        enabled_raw = str(_pick(r, "is_enabled", mapping)).strip().lower()
        out.append(dict(
            account_id=aid,
            display_name=_pick(r, "display_name", mapping),
            staff_code=_pick(r, "staff_code", mapping),
            department=_pick(r, "department", mapping),
            is_admin=util.parse_bool(admin_raw) or any(w in admin_raw for w in admin_words),
            is_enabled=not (enabled_raw and any(enabled_raw == w or ((not w.isascii() or len(w) >= 6) and w in enabled_raw)
                                                for w in disabled_words)),
            last_login=util.parse_date(_pick(r, "last_login", mapping)),
            is_shared=util.parse_bool(_pick(r, "is_shared", mapping)),
        ))
    return out


def import_accounts(system, text, filename=None, profile_key="auto", user=None):
    rows = parse_rows(text, profile_key)
    staff = list(Staff.select())
    by_code = {util.norm_name(s.code): s for s in staff if s.code}
    by_name = {}
    for s in staff:
        by_name.setdefault(util.norm_name(s.name), []).append(s)
    pat = re.compile(get_setting("shared_id_patterns", DEFAULT_SHARED_PATTERNS) or DEFAULT_SHARED_PATTERNS, re.I)
    with db.atomic():
        batch = AccountImport.create(system=system, filename=filename, row_count=len(rows),
                                     imported_by=getattr(user, "display_name", None), profile=profile_key)
        for r in rows:
            st, how = None, None
            if r["staff_code"] and util.norm_name(r["staff_code"]) in by_code:
                st, how = by_code[util.norm_name(r["staff_code"])], "職員番号"
            elif r["display_name"]:
                cands = by_name.get(util.norm_name(r["display_name"]), [])
                if len(cands) == 1:
                    st, how = cands[0], "氏名"
                elif len(cands) > 1:
                    how = "同姓同名あり"
            shared = r["is_shared"] or bool(pat.search(r["account_id"])) or bool(
                r["display_name"] and pat.search(r["display_name"]))
            Account.create(system=system, batch=batch, account_id=r["account_id"],
                           display_name=r["display_name"], staff_code=r["staff_code"],
                           department_text=r["department"], is_admin=r["is_admin"],
                           is_enabled=r["is_enabled"], is_shared=shared, last_login_on=r["last_login"],
                           staff=st, match_method=how)
    return batch


def reconcile(batch, reviewer, inactive_days=90, transfer_days=90):
    """取込データを突合し、棚卸し記録（AccountReview）と指摘（AccountFinding）を作る。"""
    today = util.today()
    with db.atomic():
        review = AccountReview.create(system=batch.system, batch=batch, reviewed_on=today, reviewer=reviewer,
                                      inactive_days=inactive_days)
        for acc in batch.accounts:
            label = f"{acc.account_id}（{acc.display_name or '氏名なし'}）"

            def add(kind, detail=""):
                AccountFinding.create(review=review, account=acc, account_label=label, kind=kind, detail=detail)

            if not acc.is_enabled:
                continue
            st = acc.staff
            if st:
                if st.status == "retired":
                    add("retired", f"退職日: {util.fmt_date(st.retired_on) or '不明'}")
                elif st.status == "leave":
                    add("leave", "休職中の職員のアカウントが有効です")
                if st.transferred_on and (today - st.transferred_on).days <= transfer_days:
                    dept = st.department.name if st.department else "-"
                    add("transferred", f"異動日 {util.fmt_date(st.transferred_on)}／現所属 {dept}"
                                       f"／アカウント上の所属 {acc.department_text or '-'}")
            if acc.last_login_on and (today - acc.last_login_on).days > inactive_days:
                add("inactive", f"最終ログイン {util.fmt_date(acc.last_login_on)}"
                                f"（{(today - acc.last_login_on).days}日前）")
            if acc.is_shared:
                add("shared", "個人に紐づかないID。利用者・用途・パスワード管理を確認")
            elif not st:
                add("unmatched", "職員名簿に該当なし" + (f"（{acc.match_method}）" if acc.match_method else ""))
            if acc.is_admin:
                add("admin", "管理者権限の付与が必要最小限か確認")
    return review


def summarize(review):
    from .models import FINDING_KINDS
    counts = {k: 0 for k in FINDING_KINDS}
    open_n = 0
    for f in review.findings:
        counts[f.kind] = counts.get(f.kind, 0) + 1
        if not f.resolution and f.kind != "admin":
            open_n += 1
    return dict(counts=counts, open=open_n, total=sum(counts.values()))
