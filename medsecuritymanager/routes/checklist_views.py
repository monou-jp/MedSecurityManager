# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""チェックリスト: 回答・根拠資料・改善タスク化・印刷・年度比較・項目マスタ管理。"""
import json

from bottle import HTTPResponse, abort, request

from .. import audit, checklist, util
from ..hooks import hooks
from ..models import (ANSWERS, ChecklistAnswer, ChecklistItem, ChecklistRound, ChecklistTemplate, Vendor,
                      get_setting, now)
from ..web import (app, attachments_for, current_user, flash, has_perm, is_vendor_user, redirect_to, render,
                   require, save_upload)


def get_round(rid):
    rnd = ChecklistRound.get_or_none(ChecklistRound.id == rid)
    if not rnd:
        abort(404)
    if is_vendor_user():
        if rnd.vendor_id != current_user().vendor_id:
            abort(403)
    elif not has_perm("checklist.view"):
        abort(403)
    return rnd


def can_edit(rnd):
    if rnd.status == "done":
        return False
    if rnd.vendor_id:
        if not has_perm("vendor_checklist.edit"):
            return False
        return not is_vendor_user() or rnd.vendor_id == current_user().vendor_id
    return has_perm("checklist.edit")


@app.route("/checklist")
@require("checklist.view")
def index():
    if is_vendor_user():
        redirect_to("/vendor-portal")
    rounds = list(ChecklistRound.select().join(ChecklistTemplate)
                  .order_by(ChecklistRound.fiscal_year.desc(), ChecklistRound.round_no.desc()))
    fac = [r for r in rounds if not r.vendor_id]
    ven = [r for r in rounds if r.vendor_id]
    stats = {r.id: checklist.stats(r) for r in rounds}
    return render("checklist/index.html", fac=fac, ven=ven, stats=stats,
                  tpl=checklist.active_template("facility"), vtpl=checklist.active_template("vendor"),
                  vendors=list(Vendor.select().order_by(Vendor.name)), fy_choices=range(util.fiscal_year() + 1,
                                                                                         util.fiscal_year() - 4, -1))


@app.post("/checklist/rounds/new")
@require()
def new_round():
    kind = request.forms.get("kind", "facility")
    vendor = None
    if kind == "vendor":
        if not has_perm("vendor_checklist.edit"):
            abort(403)
        vid = current_user().vendor_id if is_vendor_user() else util.parse_int(request.forms.get("vendor"))
        vendor = Vendor.get_or_none(Vendor.id == vid)
        if not vendor:
            flash("ベンダーを選択してください", "danger")
            redirect_to("/checklist")
    elif not has_perm("checklist.edit"):
        abort(403)
    tpl = ChecklistTemplate.get_or_none(ChecklistTemplate.id == util.parse_int(request.forms.get("template"))) \
        or checklist.active_template(kind)
    if tpl and tpl.kind != kind:
        tpl = checklist.active_template(kind)
    if kind not in ("facility", "vendor"):
        abort(400)
    if not tpl:
        flash("チェックリストの項目マスタがありません", "danger")
        redirect_to("/checklist")
    fy = util.parse_int(request.forms.get("fiscal_year"), util.fiscal_year())
    q = ChecklistRound.select().where((ChecklistRound.fiscal_year == fy) & (ChecklistRound.template == tpl))
    q = q.where(ChecklistRound.vendor == vendor) if vendor else q.where(ChecklistRound.vendor.is_null())
    round_no = q.count() + 1
    rnd = checklist.create_round(tpl, fy, round_no, vendor=vendor, checker=current_user().display_name)
    audit.log("create", "checklist_round", rnd.id,
              f"チェックリスト開始: {util.wareki_fy(fy)} {round_no}回目 {tpl.edition}" + (f" {vendor.name}" if vendor else ""))
    redirect_to(f"/checklist/rounds/{rnd.id}")


@app.route("/checklist/rounds/<rid:int>")
@require()
def round_view(rid):
    rnd = get_round(rid)
    answers = checklist.answers_of(rnd)
    atts = {a.id: attachments_for("checklist_answer", a.id) for a in answers}
    prev = checklist.previous_round(rnd)
    prev_ans = {a.item.code: a for a in checklist.answers_of(prev)} if prev else {}
    return render("checklist/round.html", rnd=rnd, answers=answers, atts=atts, stats=checklist.stats(rnd),
                  editable=can_edit(rnd), prev=prev, prev_ans=prev_ans, ANSWERS=ANSWERS)


@app.post("/checklist/answers/<aid:int>")
@require()
def save_answer(aid):
    a = ChecklistAnswer.get_or_none(ChecklistAnswer.id == aid) or abort(404)
    rnd = get_round(a.round_id)
    if not can_edit(rnd):
        abort(403, "このチェックリストは編集できません（完了済みまたは権限なし）")
    before = audit.snapshot(a)
    ans = request.forms.get("answer", "")
    if ans not in ANSWERS or (ans == "na" and not a.item.allow_na):
        ans = a.answer
    a.answer = ans
    a.checked_on = util.parse_date(request.forms.get("checked_on")) or (util.today() if ans and not a.checked_on else a.checked_on)
    a.target_on = util.parse_date(request.forms.get("target_on")) if ans == "no" else None
    a.note = request.forms.getunicode("note") or None
    a.updated_by = current_user().display_name
    a.updated_at = now()
    a.save()
    changes = audit.diff(before, audit.snapshot(a))
    changes.pop("updated_by", None)
    if changes:
        audit.log("update", "checklist_answer", a.id, f"[{a.item.code}] 回答 {ANSWERS[a.answer]}", changes)
    hooks.emit("checklist.answered", answer=a)
    if request.headers.get("HX-Request"):
        return render("checklist/_item.html", a=a, rnd=rnd, atts=attachments_for("checklist_answer", a.id),
                      editable=True, ANSWERS=ANSWERS, saved=True, prev_ans={}, stats=checklist.stats(rnd))
    redirect_to(f"/checklist/rounds/{rnd.id}#item-{a.id}")


@app.post("/checklist/answers/<aid:int>/attach")
@require()
def attach_evidence(aid):
    a = ChecklistAnswer.get_or_none(ChecklistAnswer.id == aid) or abort(404)
    rnd = get_round(a.round_id)
    if not can_edit(rnd):
        abort(403)
    n = 0
    for up in request.files.getall("files"):
        try:
            if save_upload(up, "checklist_answer", a.id, request.forms.getunicode("note")):
                n += 1
        except ValueError as e:
            flash(str(e), "danger")
    if n:
        flash(f"[{a.item.code}] 根拠資料を{n}件添付しました")
    redirect_to(f"/checklist/rounds/{rnd.id}#item-{a.id}")


@app.post("/checklist/rounds/<rid:int>/bulkdate")
@require()
def bulk_date(rid):
    rnd = get_round(rid)
    if not can_edit(rnd):
        abort(403)
    d = util.parse_date(request.forms.get("date")) or util.today()
    n = (ChecklistAnswer.update(checked_on=d)
         .where((ChecklistAnswer.round == rnd) & (ChecklistAnswer.answer != "")).execute())
    audit.log("update", "checklist_round", rnd.id, f"回答済み{n}項目の確認日を {util.fmt_date(d)} に一括設定")
    flash(f"{n}項目の確認日を設定しました")
    redirect_to(f"/checklist/rounds/{rid}")


@app.post("/checklist/rounds/<rid:int>/tasks")
@require("tasks.edit")
def make_tasks(rid):
    rnd = get_round(rid)
    n = checklist.make_tasks_for_round(rnd, created_by=current_user().display_name)
    audit.log("create", "task", None, f"チェックリスト「いいえ」から改善タスクを{n}件作成")
    flash(f"改善タスクを{n}件作成しました（既存の未完了タスクがある項目は除外）")
    redirect_to("/r/tasks", source_type="checklist")


@app.post("/checklist/rounds/<rid:int>/status")
@require()
def set_status(rid):
    rnd = get_round(rid)
    action = request.forms.get("action")
    if action == "complete":
        if not can_edit(rnd):
            abort(403)
        st = checklist.stats(rnd)
        if st["blank"] or st["missing_target"]:
            flash("未回答、または「いいえ」で目標日が未記入の項目があります。", "danger")
            redirect_to(f"/checklist/rounds/{rid}")
        rnd.status, rnd.completed_on = "done", util.today()
        rnd.checker = request.forms.getunicode("checker") or rnd.checker
    elif action == "reopen":
        if not (has_perm("checklist.edit") if not rnd.vendor_id else has_perm("vendor_checklist.edit")) \
                or is_vendor_user():
            abort(403)
        rnd.status, rnd.completed_on = "draft", None
    rnd.save()
    if rnd.vendor_id and action == "complete":
        v = rnd.vendor
        v.checklist_collected_on = util.today()
        v.save()
    audit.log("update", "checklist_round", rnd.id, "チェックリストを完了" if action == "complete" else "チェックリストを再開")
    flash("完了にしました" if action == "complete" else "編集できる状態に戻しました")
    redirect_to(f"/checklist/rounds/{rid}")


@app.post("/checklist/rounds/<rid:int>/delete")
@require("admin")
def delete_round(rid):
    rnd = get_round(rid)
    label = f"{util.wareki_fy(rnd.fiscal_year)} {rnd.round_no}回目"
    rnd.delete_instance(recursive=True)
    audit.log("delete", "checklist_round", rid, f"チェックリスト削除: {label}")
    flash(f"{label} を削除しました", "warning")
    redirect_to("/checklist")


@app.route("/checklist/rounds/<rid:int>/print")
@require()
def print_round(rid):
    rnd = get_round(rid)
    answers = checklist.answers_of(rnd)
    atts = {a.id: attachments_for("checklist_answer", a.id) for a in answers}
    audit.log("print", "checklist_round", rnd.id, "チェックリストを印刷表示")
    return render("checklist/print.html", rnd=rnd, answers=answers, atts=atts, stats=checklist.stats(rnd),
                  ANSWERS=ANSWERS, with_notes=request.query.get("notes", "1") == "1",
                  manager=get_setting("security_manager", ""))


@app.route("/checklist/rounds/<rid:int>/export.csv")
@require()
def export_round(rid):
    rnd = get_round(rid)
    rows = [[a.item.code, a.item.section, a.item.scope or "", a.item.text, ANSWERS.get(a.answer, ""),
             util.fmt_date(a.checked_on, "%Y-%m-%d"), util.fmt_date(a.target_on, "%Y-%m-%d"), a.note or "",
             len(attachments_for("checklist_answer", a.id))] for a in checklist.answers_of(rnd)]
    body = util.write_csv(["番号", "区分", "対象", "チェック項目", "回答", "確認日", "目標日", "備考", "根拠資料数"], rows)
    audit.log("export", "checklist_round", rnd.id, "チェックリストCSV出力")
    return HTTPResponse(body, headers={"Content-Type": "text/csv; charset=utf-8",
                                       "Content-Disposition": f'attachment; filename="checklist_{rnd.fiscal_year}_{rnd.round_no}.csv"'})


@app.route("/checklist/compare")
@require("checklist.view")
def compare():
    if is_vendor_user():  # 院内・他社の回答を含むため不可
        redirect_to("/vendor-portal")
    kind = request.query.get("kind", "facility")
    vendor = Vendor.get_or_none(Vendor.id == util.parse_int(request.query.get("vendor"))) if kind == "vendor" else None
    data = checklist.comparison(kind, vendor)
    return render("checklist/compare.html", data=data, kind=kind, vendor=vendor, ANSWERS=ANSWERS,
                  vendors=list(Vendor.select()))


@app.route("/checklist/guideline")
@require("checklist.view")
def guideline_map():
    if is_vendor_user():
        redirect_to("/vendor-portal")
    tpl = checklist.active_template("facility")
    return render("checklist/guideline.html", tpl=tpl, items=checklist.items_of(tpl) if tpl else [])


@app.route("/checklist/templates")
@require("checklist.view")
def templates():
    if is_vendor_user():
        redirect_to("/vendor-portal")
    tpls = list(ChecklistTemplate.select().order_by(ChecklistTemplate.kind, ChecklistTemplate.id.desc()))
    sel = ChecklistTemplate.get_or_none(ChecklistTemplate.id == util.parse_int(request.query.get("id"))) \
        or (tpls[0] if tpls else None)
    return render("checklist/templates.html", tpls=tpls, sel=sel, items=checklist.items_of(sel) if sel else [])


@app.route("/checklist/templates/<tid:int>/export.json")
@require("checklist.view")
def export_template(tid):
    tpl = ChecklistTemplate.get_or_none(ChecklistTemplate.id == tid) or abort(404)
    body = json.dumps(checklist.export_template(tpl), ensure_ascii=False, indent=1)
    return HTTPResponse(body, headers={"Content-Type": "application/json; charset=utf-8",
                                       "Content-Disposition": f'attachment; filename="{tpl.code}.json"'})


@app.post("/checklist/templates/import")
@require("admin")
def import_template():
    up = request.files.get("file")
    if not up:
        redirect_to("/checklist/templates")
    try:
        data = json.loads(util.decode_bytes(up.file.read()))
        tpl, changed = checklist.import_template(data, replace=bool(request.forms.get("replace")))
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        flash(f"取り込めませんでした: {e}", "danger")
        redirect_to("/checklist/templates")
    audit.log("import", "checklist_template", tpl.id, f"項目マスタ取込: {tpl.code} {tpl.edition}")
    flash(f"{tpl.edition} {tpl.title} を取り込みました" if changed else "同じコードの版が既にあります（上書きする場合はチェックを入れてください）",
          "success" if changed else "warning")
    redirect_to("/checklist/templates", id=tpl.id)


@app.post("/checklist/templates/<tid:int>/activate")
@require("admin")
def activate_template(tid):
    tpl = ChecklistTemplate.get_or_none(ChecklistTemplate.id == tid) or abort(404)
    ChecklistTemplate.update(is_active=False).where(ChecklistTemplate.kind == tpl.kind).execute()
    tpl.is_active = True
    tpl.save()
    audit.log("update", "checklist_template", tpl.id, f"使用する版を {tpl.edition} に変更")
    flash(f"新しく開始するチェックリストは {tpl.edition} を使います")
    redirect_to("/checklist/templates", id=tid)


@app.post("/checklist/items/<iid:int>")
@require("admin")
def edit_item(iid):
    it = ChecklistItem.get_or_none(ChecklistItem.id == iid) or abort(404)
    before = audit.snapshot(it)
    it.help = request.forms.getunicode("help") or None
    it.guideline_refs = request.forms.getunicode("guideline_refs") or None
    it.save()
    audit.log("update", "checklist_item", it.id, f"項目解説を編集: {it.code}", audit.diff(before, audit.snapshot(it)))
    flash(f"{it.code} を更新しました")
    redirect_to("/checklist/templates", id=it.template_id)
