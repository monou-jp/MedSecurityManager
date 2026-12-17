# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""警告（期限切れ・期限間近）の計算。ダッシュボードと経営層サマリーで使う。

しきい値は「設定」画面で変更可能（Setting テーブル）。プラグインから hooks.alerts で追加可能。
"""
import datetime as dt

from . import checklist, util
from .hooks import hooks
from .models import (AccountReview, Asset, BackupTarget, Drill, RegDocument, RemoteConnection, System,
                     Task, Training, Vendor, VulnMatch, get_setting)

DEFAULTS = {
    "eos_warn_days": 180,          # サポート終了の何日前から警告
    "doc_warn_days": 30,           # 規程の見直し期限
    "drill_interval_days": 365,    # BCP訓練の実施間隔
    "training_interval_days": 365,  # セキュリティ研修の実施間隔
    "remote_review_days": 365,     # リモート接続の棚卸し間隔
}


def threshold(key):
    return util.parse_int(get_setting(key, ""), DEFAULTS[key])


def _a(level, category, title, detail="", url="", due=None):
    return dict(level=level, category=category, title=title, detail=detail, url=url, due=due)


def compute():
    today = util.today()
    out = []
    eos_days = threshold("eos_warn_days")

    # IT資産のサポート終了
    for a in Asset.select().where((Asset.status != "disposed") & Asset.eos_date.is_null(False)):
        left = (a.eos_date - today).days
        if left < 0:
            out.append(_a("danger", "IT資産", f"サポート終了済: {a.name}",
                          f"{a.os or a.model or ''} 終了日 {util.fmt_date(a.eos_date)}", f"/r/assets/{a.id}", a.eos_date))
        elif left <= eos_days:
            out.append(_a("warning", "IT資産", f"サポート終了まで{left}日: {a.name}",
                          f"{a.os or a.model or ''} 終了日 {util.fmt_date(a.eos_date)}", f"/r/assets/{a.id}", a.eos_date))

    # バックアップ確認・復元テスト
    for t in BackupTarget.select():
        checks = list(t.checks)
        last = max((c.checked_on for c in checks), default=None)
        last_restore = max((c.checked_on for c in checks if c.is_restore_test), default=None)
        last_ng = sorted(checks, key=lambda c: (c.checked_on, c.id))[-1] if checks else None
        if not last or (today - last).days > t.check_interval_days:
            out.append(_a("danger", "バックアップ", f"確認期限超過: {t.name}",
                          f"最終確認 {util.fmt_date(last) or 'なし'}（周期 {t.check_interval_days}日）",
                          f"/r/backup_targets/{t.id}", (last + dt.timedelta(days=t.check_interval_days)) if last else None))
        elif (today - last).days > t.check_interval_days - 7:
            out.append(_a("warning", "バックアップ", f"確認期限が近い: {t.name}",
                          f"最終確認 {util.fmt_date(last)}", f"/r/backup_targets/{t.id}",
                          last + dt.timedelta(days=t.check_interval_days)))
        if not last_restore or (today - last_restore).days > t.restore_test_interval_days:
            out.append(_a("warning", "バックアップ", f"復元テスト未実施/期限超過: {t.name}",
                          f"最終復元テスト {util.fmt_date(last_restore) or 'なし'}", f"/r/backup_targets/{t.id}"))
        if last_ng and last_ng.result == "ng":
            out.append(_a("danger", "バックアップ", f"直近の確認で異常: {t.name}", last_ng.note or "", f"/r/backup_targets/{t.id}"))
        if t.generations < 3 or not t.offline:
            out.append(_a("info", "バックアップ", f"構成の見直し推奨: {t.name}",
                          ("世代数が3未満 " if t.generations < 3 else "") + ("" if t.offline else "オフライン保管なし"),
                          f"/r/backup_targets/{t.id}"))

    # 改善タスク
    for tk in Task.select().where((Task.status != "done") & Task.due_on.is_null(False) & (Task.due_on < today)):
        out.append(_a("danger", "改善タスク", f"期限超過: {tk.title}", f"担当 {tk.assignee or '未定'}",
                      f"/r/tasks/{tk.id}", tk.due_on))

    # アカウント棚卸し
    for s in System.select():
        last = AccountReview.select().where(AccountReview.system == s).order_by(AccountReview.reviewed_on.desc()).first()
        if not last:
            out.append(_a("warning", "アカウント", f"棚卸し未実施: {s.name}", "", "/accounts"))
        elif (today - last.reviewed_on).days > (s.review_interval_days or 180):
            out.append(_a("warning", "アカウント", f"棚卸し周期超過: {s.name}",
                          f"前回 {util.fmt_date(last.reviewed_on)}", f"/accounts/reviews/{last.id}"))
        if last and last.status == "open":
            n = sum(1 for f in last.findings if not f.resolution and f.kind != "admin")
            if n:
                out.append(_a("warning", "アカウント", f"未是正の指摘 {n}件: {s.name}", "",
                              f"/accounts/reviews/{last.id}"))

    # MDS/SDS
    for v in Vendor.select():
        docs = list(v.mds_sds)
        if v.systems.count() and not docs:
            out.append(_a("info", "ベンダー", f"MDS/SDS未回収: {v.name}", "", f"/r/vendors/{v.id}"))
        for d in docs:
            if d.review_due and d.review_due < today:
                out.append(_a("warning", "ベンダー", f"MDS/SDS見直し期限超過: {v.name}",
                              d.product or "", f"/r/vendors/{v.id}", d.review_due))
        if v.contract_until and 0 <= (v.contract_until - today).days <= 60:
            out.append(_a("info", "ベンダー", f"保守契約の更新が近い: {v.name}",
                          f"契約期限 {util.fmt_date(v.contract_until)}", f"/r/vendors/{v.id}", v.contract_until))

    # リモート接続
    rr = threshold("remote_review_days")
    for c in RemoteConnection.select():
        if not c.source_restricted:
            out.append(_a("danger", "外部接続", f"接続元制限なし: {c.vendor.name} {c.device_name or c.method}",
                          "VPN装置等の接続元制限を確認", f"/r/vendors/{c.vendor_id}"))
        if not c.last_reviewed_on or (today - c.last_reviewed_on).days > rr:
            out.append(_a("warning", "外部接続", f"接続点の確認期限超過: {c.vendor.name} {c.device_name or c.method}",
                          f"最終確認 {util.fmt_date(c.last_reviewed_on) or 'なし'}", f"/r/vendors/{c.vendor_id}"))

    # 規程・文書
    dw = threshold("doc_warn_days")
    for d in RegDocument.select().where(RegDocument.review_due.is_null(False)):
        left = (d.review_due - today).days
        if left < 0:
            out.append(_a("warning", "規程・文書", f"見直し期限超過: {d.title}", "", f"/r/documents/{d.id}", d.review_due))
        elif left <= dw:
            out.append(_a("info", "規程・文書", f"見直し期限まで{left}日: {d.title}", "", f"/r/documents/{d.id}", d.review_due))

    # 訓練・研修
    last_drill = Drill.select().order_by(Drill.held_on.desc()).first()
    if not last_drill or (today - last_drill.held_on).days > threshold("drill_interval_days"):
        out.append(_a("warning", "BCP", "BCP訓練が1年以上未実施",
                      f"前回 {util.fmt_date(last_drill.held_on) if last_drill else 'なし'}", "/bcp"))
    last_tr = Training.select().order_by(Training.held_on.desc()).first()
    if not last_tr or (today - last_tr.held_on).days > threshold("training_interval_days"):
        out.append(_a("info", "研修", "セキュリティ研修が1年以上未実施", "", "/r/trainings"))

    # 脆弱性
    n = VulnMatch.select().where(VulnMatch.status.in_(["new", "doing"])).count()
    if n:
        out.append(_a("warning", "脆弱性", f"未対応の脆弱性照合結果 {n}件", "", "/vulns"))

    # チェックリスト
    fy = util.fiscal_year()
    r = checklist.latest_facility_round(fy)
    if not r:
        out.append(_a("warning", "チェックリスト", f"{util.wareki_fy(fy)}のチェックリスト未着手", "", "/checklist"))
    else:
        st = checklist.stats(r)
        if st["blank"]:
            out.append(_a("warning", "チェックリスト", f"未回答の項目 {st['blank']}件", "", f"/checklist/rounds/{r.id}"))
        if st["missing_target"]:
            out.append(_a("warning", "チェックリスト", f"「いいえ」で目標日未記入 {st['missing_target']}件", "",
                          f"/checklist/rounds/{r.id}"))
        if st["missing_date"]:
            out.append(_a("info", "チェックリスト", f"確認日未記入 {st['missing_date']}件", "", f"/checklist/rounds/{r.id}"))

    for fn in hooks.alerts:
        try:
            out.extend(fn() or [])
        except Exception:
            pass
    order = {"danger": 0, "warning": 1, "info": 2}
    out.sort(key=lambda a: (order.get(a["level"], 3), a["due"] or dt.date.max))
    return out


def counts(alerts):
    c = {"danger": 0, "warning": 0, "info": 0}
    for a in alerts:
        c[a["level"]] = c.get(a["level"], 0) + 1
    return c
