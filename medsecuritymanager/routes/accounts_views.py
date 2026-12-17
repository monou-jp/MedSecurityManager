# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""アカウント棚卸し画面。"""
import datetime as dt
from bottle import HTTPResponse, abort, request

from .. import accounts, audit, util
from ..db import db
from ..models import (FINDING_KINDS, Account, AccountFinding, AccountImport, AccountReview, Staff, System, Task,
                      get_setting, set_setting)
from ..web import app, attachments_for, current_user, flash, has_perm, redirect_to, render, require, save_upload

RESOLUTIONS = {"": "未対応", "fixed": "是正済（削除・無効化・権限変更）", "accepted": "確認済・継続利用（理由を記載）"}


@app.route("/accounts")
@require("accounts.view")
def accounts_index():
    systems = list(System.select().order_by(System.name))
    rows = []
    for s in systems:
        last_imp = AccountImport.select().where(AccountImport.system == s).order_by(AccountImport.id.desc()).first()
        last_rev = AccountReview.select().where(AccountReview.system == s).order_by(AccountReview.id.desc()).first()
        rows.append(dict(system=s, imp=last_imp, rev=last_rev,
                         summary=accounts.summarize(last_rev) if last_rev else None,
                         due=(last_rev.reviewed_on + dt.timedelta(days=s.review_interval_days))
                         if last_rev and s.review_interval_days else None))
    reviews = list(AccountReview.select().order_by(AccountReview.id.desc()).limit(30))
    return render("accounts/index.html", rows=rows, systems=systems, reviews=reviews,
                  profiles=accounts.profiles(), staff_count=Staff.select().count(),
                  retired_count=Staff.select().where(Staff.status == "retired").count(),
                  inactive_days=util.parse_int(get_setting("inactive_days", "90"), 90),
                  transfer_days=util.parse_int(get_setting("transfer_days", "90"), 90),
                  summaries={r.id: accounts.summarize(r) for r in reviews})


@app.post("/accounts/import")
@require("accounts.edit")
def accounts_import():
    system = System.get_or_none(System.id == util.parse_int(request.forms.get("system")))
    up = request.files.get("file")
    if not system or not up or not up.raw_filename:
        flash("システムとCSVファイルを指定してください", "danger")
        redirect_to("/accounts")
    text = util.decode_bytes(up.file.read())
    inactive_days = util.parse_int(request.forms.get("inactive_days"), 90)
    transfer_days = util.parse_int(request.forms.get("transfer_days"), 90)
    set_setting("inactive_days", inactive_days)
    set_setting("transfer_days", transfer_days)
    batch = accounts.import_accounts(system, text, up.raw_filename, request.forms.get("profile", "auto"),
                                     current_user())
    if not batch.row_count:
        flash("アカウントを読み取れませんでした。列名（ユーザーID・氏名など）を確認してください。", "danger")
        audit.log("import", "accounts", batch.id, f"{system.name} アカウントCSV取込失敗（0件）", {"file": up.raw_filename})
        redirect_to("/accounts")
    review = accounts.reconcile(batch, current_user().display_name, inactive_days, transfer_days)
    s = accounts.summarize(review)
    audit.log("import", "accounts", batch.id, f"{system.name} アカウント{batch.row_count}件を取込・突合（指摘{s['total']}件）",
              {"file": up.raw_filename, "review_id": review.id})
    flash(f"{batch.row_count}件を取り込み、突合しました。指摘 {s['total']}件。")
    redirect_to(f"/accounts/reviews/{review.id}")


def _review(rid):
    r = AccountReview.get_or_none(AccountReview.id == rid)
    if not r:
        abort(404)
    return r


@app.route("/accounts/reviews/<rid:int>")
@require("accounts.view")
def review_view(rid):
    r = _review(rid)
    findings = list(r.findings.order_by(AccountFinding.kind, AccountFinding.id))
    grouped = {}
    for f in findings:
        grouped.setdefault(f.kind, []).append(f)
    accs = list(Account.select().where(Account.batch == r.batch_id).order_by(Account.account_id)) if r.batch_id else []
    return render("accounts/review.html", r=r, grouped=[(k, FINDING_KINDS.get(k, k), grouped[k])
                                                        for k in FINDING_KINDS if k in grouped],
                  accounts=accs, summary=accounts.summarize(r), RESOLUTIONS=RESOLUTIONS,
                  attachments=attachments_for("account_review", r.id),
                  editable=has_perm("accounts.edit") and r.status == "open")


@app.post("/accounts/reviews/<rid:int>")
@require("accounts.edit")
def review_save(rid):
    r = _review(rid)
    if r.status != "open" and request.forms.get("action") != "reopen":
        abort(403)
    action = request.forms.get("action")
    with db.atomic():
        if action == "reopen":
            r.status = "open"
        else:
            changed = 0
            for f in r.findings:
                res = request.forms.get(f"res_{f.id}")
                note = request.forms.getunicode(f"note_{f.id}") or None
                if res is None or res not in RESOLUTIONS:
                    continue
                if res != f.resolution or note != f.resolution_note:
                    f.resolution, f.resolution_note = res, note
                    f.resolved_on = util.today() if res else None
                    f.save()
                    changed += 1
            r.summary = request.forms.getunicode("summary") or None
            r.corrective_action = request.forms.getunicode("corrective_action") or None
            r.reviewer = request.forms.getunicode("reviewer") or r.reviewer
            r.reviewed_on = util.parse_date(request.forms.get("reviewed_on")) or r.reviewed_on
            if action == "close":
                s = accounts.summarize(r)
                if s["open"]:
                    flash(f"未対応の指摘が {s['open']}件 あります。対応結果を選択してから完了してください。", "danger")
                    r.save()
                    redirect_to(f"/accounts/reviews/{rid}")
                r.status = "closed"
        r.save()
    audit.log("update", "account_review", r.id,
              {"close": "アカウント棚卸しを完了", "reopen": "アカウント棚卸しを再開"}.get(action, "棚卸しの是正状況を更新"))
    flash("保存しました")
    redirect_to(f"/accounts/reviews/{rid}")


@app.post("/accounts/reviews/<rid:int>/attach")
@require("accounts.edit")
def review_attach(rid):
    r = _review(rid)
    for up in request.files.getall("files"):
        try:
            save_upload(up, "account_review", r.id)
        except ValueError as e:
            flash(str(e), "danger")
    redirect_to(f"/accounts/reviews/{rid}")


@app.post("/accounts/reviews/<rid:int>/tasks")
@require("tasks.edit")
def review_tasks(rid):
    r = _review(rid)
    n = 0
    for f in r.findings:
        if f.resolution or f.kind in ("admin", "disabled_ok"):
            continue
        Task.create(title=f"[{r.system.name}] {FINDING_KINDS.get(f.kind)}: {f.account_label}",
                    description=f.detail, source_type="account", source_id=f.id, checklist_code="2-⑤",
                    priority="high" if f.kind == "retired" else "mid", created_by=current_user().display_name,
                    due_on=util.today() + dt.timedelta(days=14))
        n += 1
    audit.log("create", "task", None, f"棚卸し指摘から改善タスクを{n}件作成")
    flash(f"改善タスクを{n}件作成しました")
    redirect_to("/r/tasks", source_type="account")


@app.route("/accounts/reviews/<rid:int>/print")
@require("accounts.view")
def review_print(rid):
    r = _review(rid)
    audit.log("print", "account_review", r.id, "アカウント棚卸し記録を印刷表示")
    findings = list(r.findings.order_by(AccountFinding.kind, AccountFinding.id))
    return render("accounts/print.html", r=r, findings=findings, summary=accounts.summarize(r),
                  FINDING_KINDS=FINDING_KINDS, RESOLUTIONS=RESOLUTIONS,
                  admins=[a for a in Account.select().where((Account.batch == r.batch_id) & Account.is_admin
                                                            & Account.is_enabled)] if r.batch_id else [])


@app.post("/accounts/reviews/<rid:int>/delete")
@require("admin")
def review_delete(rid):
    r = _review(rid)
    r.delete_instance(recursive=True)
    audit.log("delete", "account_review", rid, "アカウント棚卸し記録を削除")
    flash("削除しました", "warning")
    redirect_to("/accounts")


@app.route("/accounts/sample.csv")
@require("accounts.view")
def sample_csv():
    body = util.write_csv(["ユーザーID", "氏名", "職員番号", "部署", "権限", "状態", "最終ログイン"],
                          [["dr.yamada", "山田 太郎", "1001", "診療部", "一般", "有効", "2026-09-30"],
                           ["admin01", "情報システム担当", "", "情報システム室", "管理者", "有効", "2026-10-01"],
                           ["nurse01", "病棟共用", "", "看護部", "一般", "有効", "2026-10-02"]])
    return HTTPResponse(body, headers={"Content-Type": "text/csv; charset=utf-8",
                                       "Content-Disposition": 'attachment; filename="accounts_sample.csv"'})
