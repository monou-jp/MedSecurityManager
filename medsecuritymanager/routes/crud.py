# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""汎用台帳の画面（一覧・詳細・登録・編集・削除・CSV・印刷・添付）。"""
import os

from bottle import HTTPResponse, abort, request

from .. import audit, config, util
from ..hooks import hooks
from ..models import Attachment, AuditLog, ChecklistAnswer, ChecklistRound
from ..resources import REGISTRY, export_rows, fk_choices, import_csv
from ..web import (app, attachments_for, current_user, flash, has_perm, is_vendor_user, redirect_to,
                   render, require, safe_path, save_upload)

PAGE = 50


def get_res(name):
    res = REGISTRY.get(name)
    if not res:
        abort(404, "台帳が見つかりません")
    return res


def check(res, edit=False):
    perm = res.perm_edit if edit else res.perm_view
    if not has_perm(perm):
        abort(403, "この台帳を操作する権限がありません。")


def scoped(res, query=None):
    """保守ベンダーのユーザーは自社に紐づく記録だけ見える。"""
    q = query if query is not None else res.model.select()
    user = current_user()
    if is_vendor_user(user):
        if not res.vendor_field:
            abort(403)
        q = q.where(getattr(res.model, res.vendor_field) == user.vendor_id)
    return q


def get_obj(res, oid):
    obj = scoped(res).where(res.model.id == oid).first()
    if not obj:
        abort(404, "記録が見つかりません")
    return obj


def build_query(res):
    q = scoped(res)
    kw = request.query.get("q", "").strip()
    if kw and res.search:
        cond = None
        for name in res.search:
            c = getattr(res.model, name).contains(kw)
            cond = c if cond is None else (cond | c)
        q = q.where(cond)
    active = {}
    for name in res.filters:
        v = request.query.get(name, "")
        if v == "":
            continue
        f = res.field(name)
        active[name] = v
        if f.type == "bool":
            q = q.where(getattr(res.model, name) == util.parse_bool(v))
        elif f.type == "fk":
            if v == "none":
                q = q.where(getattr(res.model, name).is_null())
            elif v.isdigit():
                q = q.where(getattr(res.model, name) == int(v))
            else:
                continue
        else:
            q = q.where(getattr(res.model, name) == v)
    # 親記録からの絞り込み（関連一覧の「すべて見る」用）
    for f in res.fields:
        if f.type == "fk" and f.name not in res.filters and request.query.get(f.name, "").isdigit():
            q = q.where(getattr(res.model, f.name) == int(request.query.get(f.name)))
            active[f.name] = request.query.get(f.name)
    sort = request.query.get("sort") or res.order or "id"
    desc = sort.startswith("-")
    # 並び替えは台帳の項目（DB列）に限定する
    col = res.model._meta.fields.get(sort.lstrip("-"))
    if col is None:
        sort = res.order or "id"
        desc = sort.startswith("-")
        col = res.model._meta.fields.get(sort.lstrip("-"))
    if col is not None:
        q = q.order_by(col.desc() if desc else col, res.model.id)
    return q, kw, active, sort


@app.route("/r/<name>")
@require()
def list_view(name):
    res = get_res(name)
    check(res)
    q, kw, active, sort = build_query(res)
    total = q.count()
    page = max(1, util.parse_int(request.query.get("page"), 1))
    rows = list(q.paginate(page, PAGE))
    cols = [res.field(c) for c in res.list_cols if res.field(c)]
    return render("crud/list.html", res=res, rows=rows, cols=cols, kw=kw, active=active, sort=sort,
                  total=total, page=page, pages=(total + PAGE - 1) // PAGE,
                  can_edit=has_perm(res.perm_edit) and (not is_vendor_user() or res.allow_vendor_create))


@app.route("/r/<name>/print")
@require()
def print_view(name):
    res = get_res(name)
    check(res)
    q, kw, active, sort = build_query(res)
    cols = [res.field(c) for c in res.list_cols if res.field(c)]
    if request.query.get("full"):
        cols = [f for f in res.fields if f.type != "textarea" or f.name in ("software", "note")]
    audit.log("print", res.name, None, f"{res.title} を印刷表示")
    return render("crud/print.html", res=res, rows=list(q), cols=cols, kw=kw)


@app.route("/r/<name>/<oid:int>")
@require()
def detail(name, oid):
    res = get_res(name)
    check(res)
    obj = get_obj(res, oid)
    related = []
    for title, rname, fk in res.related:
        rres = REGISTRY.get(rname)
        if not rres or not has_perm(rres.perm_view):
            continue
        rq = scoped(rres).where(getattr(rres.model, fk) == obj.id)
        rcols = [rres.field(c) for c in rres.list_cols if rres.field(c) and c != fk]
        related.append(dict(title=title, res=rres, rows=list(rq.limit(20)), count=rq.count(), cols=rcols, fk=fk,
                            can_add=has_perm(rres.perm_edit) and (not is_vendor_user() or rres.allow_vendor_create)))
    history = []
    if has_perm("audit.view"):
        history = list(AuditLog.select().where((AuditLog.target_type == res.name) & (AuditLog.target_id == str(oid)))
                       .order_by(AuditLog.id.desc()).limit(30))
    can_edit = has_perm(res.perm_edit) and (not is_vendor_user() or res.allow_vendor_create)
    return render("crud/detail.html", res=res, obj=obj, related=related, history=history,
                  attachments=attachments_for(res.name, obj.id) if res.attachable else [],
                  can_edit=can_edit, fields=res.all_fields(is_vendor_user()))


def _form_values(res, obj):
    errors = []
    extra = dict(getattr(obj, "extra", None) or {})
    for f in res.all_fields(is_vendor_user()):
        if f.readonly:
            continue
        raw = request.forms.getunicode(f.name)
        if f.type == "bool":
            val = raw in ("1", "on", "true")
        else:
            val = f.parse(raw)
            if raw and raw.strip() and val is None and f.type in ("date", "datetime", "int"):
                errors.append(f"「{f.label}」の形式が正しくありません")
        if f.required and val in (None, ""):
            errors.append(f"「{f.label}」は必須です")
        if f.extra:
            extra[f.name] = val.isoformat() if hasattr(val, "isoformat") else val
        else:
            mf = obj._meta.fields.get(f.name)
            if val is None and mf is not None and not mf.null:
                # NULL 不可の列は未入力なら既定値を使う（必須チェックは上で実施済み）
                if mf.default is not None and getattr(obj, f.name, None) in (None, ""):
                    setattr(obj, f.name, mf.default() if callable(mf.default) else mf.default)
                continue
            setattr(obj, f.name, val)
    if hasattr(obj, "extra"):
        obj.extra = extra
    if is_vendor_user():
        if res.vendor_field:
            setattr(obj, res.vendor_field, current_user().vendor_id)
        # 保守ベンダーが他社の接続・資産などを参照先に指定できないようにする
        vid = current_user().vendor_id
        for f in res.all_fields(True):
            if f.type == "fk" and not f.extra and f.name != res.vendor_field:
                val = obj.__data__.get(f.name)
                if val is not None and val not in {k for k, _ in fk_choices(f, vid)}:
                    errors.append(f"「{f.label}」の選択が正しくありません")
    if hasattr(obj, "updated_at"):
        from ..models import now
        obj.updated_at = now()
    return errors


def _check_edit(res):
    check(res, edit=True)
    if is_vendor_user() and not res.allow_vendor_create:
        abort(403)


@app.route("/r/<name>/new", method=["GET", "POST"])
@require()
def create(name):
    res = get_res(name)
    _check_edit(res)
    obj = res.model(**res.defaults)
    if request.method == "GET":
        # クエリ文字列で初期値を渡せる（例: /r/backup_checks/new?target=3）
        for f in res.fields:
            if f.name in request.query:
                v = f.parse(request.query.get(f.name))
                if f.extra:
                    obj.extra = {**(obj.extra or {}), f.name: v}
                else:
                    setattr(obj, f.name, v)
        if res.name == "backup_checks" and not obj.checked_on:
            obj.checked_on = util.today()
            obj.checker = current_user().display_name
        if res.name == "worklogs" and not obj.started_at:
            from ..models import now
            obj.started_at = now()
        return render("crud/form.html", res=res, obj=obj, errors=[], is_new=True,
                      fields=res.all_fields(is_vendor_user()), back=safe_path(request.query.get("back"), None))
    errors = _form_values(res, obj)
    if errors:
        return render("crud/form.html", res=res, obj=obj, errors=errors, is_new=True,
                      fields=res.all_fields(is_vendor_user()), back=safe_path(request.forms.get("back"), None))
    if res.name == "worklogs":
        obj.entered_by = current_user()
    if res.name == "tasks":
        obj.created_by = current_user().display_name
    obj.save()
    audit.log("create", res.name, obj.id, f"{res.title}: {obj}", audit.snapshot(obj))
    hooks.emit("record.saved", resource=res.name, obj=obj, created=True)
    _after_save(res, obj)
    flash(f"{res.title}を登録しました")
    redirect_to(safe_path(request.forms.get("back"), f"/r/{name}/{obj.id}"))


@app.route("/r/<name>/<oid:int>/edit", method=["GET", "POST"])
@require()
def edit(name, oid):
    res = get_res(name)
    _check_edit(res)
    obj = get_obj(res, oid)
    if request.method == "GET":
        return render("crud/form.html", res=res, obj=obj, errors=[], is_new=False,
                      fields=res.all_fields(is_vendor_user()), back=safe_path(request.query.get("back"), None))
    before = audit.snapshot(obj)
    errors = _form_values(res, obj)
    if errors:
        return render("crud/form.html", res=res, obj=obj, errors=errors, is_new=False,
                      fields=res.all_fields(is_vendor_user()), back=safe_path(request.forms.get("back"), None))
    obj.save()
    changes = audit.diff(before, audit.snapshot(obj))
    if changes:
        audit.log("update", res.name, obj.id, f"{res.title}: {obj}", changes)
    hooks.emit("record.saved", resource=res.name, obj=obj, created=False)
    _after_save(res, obj)
    flash("保存しました")
    redirect_to(safe_path(request.forms.get("back"), f"/r/{name}/{obj.id}"))


def _after_save(res, obj):
    if res.name == "tasks":
        if obj.status == "done" and not obj.completed_on:
            obj.completed_on = util.today()
            obj.progress = 100
            obj.save()


@app.post("/r/<name>/<oid:int>/delete")
@require()
def delete(name, oid):
    res = get_res(name)
    _check_edit(res)
    obj = get_obj(res, oid)
    snap = audit.snapshot(obj)
    label = str(obj)
    for att in attachments_for(res.name, obj.id):
        _remove_attachment_file(att)
        att.delete_instance()
    obj.delete_instance()
    audit.log("delete", res.name, oid, f"{res.title}: {label}", snap)
    hooks.emit("record.deleted", resource=res.name, id=oid)
    flash(f"{label} を削除しました", "warning")
    redirect_to(res.back_url or f"/r/{name}")


# ---------------------------------------------------------------- CSV
@app.route("/r/<name>/export.csv")
@require()
def export_csv(name):
    res = get_res(name)
    check(res)
    q, *_ = build_query(res)
    header, rows = export_rows(res, q)
    audit.log("export", res.name, None, f"{res.title} CSV出力 {len(rows)}件")
    body = util.write_csv(header, rows)
    fname = f"{res.name}_{util.today():%Y%m%d}.csv"
    return HTTPResponse(body, headers={"Content-Type": "text/csv; charset=utf-8",
                                       "Content-Disposition": f'attachment; filename="{fname}"'})


@app.route("/r/<name>/template.csv")
@require()
def template_csv(name):
    res = get_res(name)
    check(res, edit=True)
    body = util.write_csv([f.label for f in res.fields], [])
    return HTTPResponse(body, headers={"Content-Type": "text/csv; charset=utf-8",
                                       "Content-Disposition": f'attachment; filename="{res.name}_template.csv"'})


@app.route("/r/<name>/import", method=["GET", "POST"])
@require()
def import_view(name):
    res = get_res(name)
    _check_edit(res)
    importers = hooks.asset_importers if res.name == "assets" else {}
    if request.method == "GET":
        return render("crud/import.html", res=res, result=None, importers=importers)
    up = request.files.get("file")
    if not up:
        flash("CSVファイルを選択してください", "danger")
        redirect_to(f"/r/{name}/import")
    text = util.decode_bytes(up.file.read())
    fmt = request.forms.get("format")
    if fmt and fmt in importers:
        # プラグインのパーサ（スキャン結果・AD/端末管理ツールの出力等）→ 項目ラベルの dict のリスト → CSV
        rows = importers[fmt]["parse"](text)
        header = list(dict.fromkeys(k for r in rows for k in r))
        text = util.write_csv(header, [[r.get(h) for h in header] for r in rows]).decode("utf-8-sig")
    vendor = current_user().vendor_id if is_vendor_user() else None
    created, updated, errors = import_csv(res, text, vendor=vendor)
    audit.log("import", res.name, None, f"{res.title} CSV取込 新規{created} 更新{updated} エラー{len(errors)}",
              {"file": up.raw_filename, "errors": errors[:50]})
    return render("crud/import.html", res=res, result=dict(created=created, updated=updated, errors=errors),
                  importers=importers)


# ---------------------------------------------------------------- 添付
@app.post("/r/<name>/<oid:int>/attach")
@require()
def attach(name, oid):
    res = get_res(name)
    _check_edit(res)
    get_obj(res, oid)
    files = request.files.getall("files")
    n = 0
    for up in files:
        try:
            if save_upload(up, res.name, oid, request.forms.getunicode("note")):
                n += 1
        except ValueError as e:
            flash(str(e), "danger")
    if n:
        flash(f"{n}件のファイルを添付しました")
    redirect_to(safe_path(request.forms.get("back"), f"/r/{name}/{oid}"))


def _attachment_allowed(att, edit=False):
    """添付の持ち主の閲覧権限で判定。"""
    owner = att.owner_type
    if owner in REGISTRY:
        res = REGISTRY[owner]
        if not has_perm(res.perm_edit if edit else res.perm_view):
            return False
        if is_vendor_user():
            return scoped(res).where(res.model.id == att.owner_id).exists()
        return True
    if owner == "checklist_answer":
        # 回答が属するチェックリスト（院内用／各ベンダーの事業者確認用）単位で判定
        ans = ChecklistAnswer.get_or_none(ChecklistAnswer.id == att.owner_id)
        rnd = ChecklistRound.get_or_none(ChecklistRound.id == ans.round_id) if ans else None
        if not rnd:
            return has_perm("admin")
        if is_vendor_user():
            return rnd.vendor_id is not None and rnd.vendor_id == current_user().vendor_id                 and (not edit or has_perm("vendor_checklist.edit"))
        if edit:
            return has_perm("vendor_checklist.edit" if rnd.vendor_id else "checklist.edit")
        return has_perm("checklist.view")
    perm_map = {"account_review": ("accounts.view", "accounts.edit")}
    view, ed = perm_map.get(owner, ("admin", "admin"))
    if is_vendor_user():
        return False
    return has_perm(ed if edit else view)


@app.route("/files/<aid:int>")
@require()
def download(aid):
    att = Attachment.get_or_none(Attachment.id == aid)
    if not att or not _attachment_allowed(att):
        abort(404)
    path = os.path.join(config.settings.upload_dir, att.stored_name)
    if not os.path.exists(path):
        abort(404, "ファイルが見つかりません")
    ctype = att.content_type or "application/octet-stream"
    inline = bool(request.query.get("inline")) and (ctype.startswith("image/") and ctype != "image/svg+xml"
                                                    or ctype == "application/pdf")
    with open(path, "rb") as f:
        body = f.read()
    from urllib.parse import quote
    disp = "inline" if inline else "attachment"
    headers = {"Content-Type": ctype, "Content-Length": str(len(body)),
               "Content-Disposition": f"{disp}; filename=\"file\"; filename*=UTF-8''{quote(att.original_name)}",
               "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"}
    return HTTPResponse(body, headers=headers)


def _remove_attachment_file(att):
    path = os.path.join(config.settings.upload_dir, att.stored_name)
    try:
        os.remove(path)
    except OSError:
        pass


@app.post("/files/<aid:int>/delete")
@require()
def delete_file(aid):
    att = Attachment.get_or_none(Attachment.id == aid)
    if not att or not _attachment_allowed(att, edit=True) or is_vendor_user():
        abort(403)
    _remove_attachment_file(att)
    att.delete_instance()
    audit.log("delete", att.owner_type, att.owner_id, f"添付削除: {att.original_name}", {"sha256": att.sha256})
    flash("添付を削除しました", "warning")
    redirect_to(safe_path(request.forms.get("back"), "/"))


@app.route("/tasks")
@require("tasks.view")
def tasks_index():
    redirect_to("/r/tasks")
