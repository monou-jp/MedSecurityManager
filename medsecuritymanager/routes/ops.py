# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""バックアップ・ベンダー/外部接続・インシデント/BCP・脆弱性 の一覧画面と印刷。"""
from bottle import abort, request

from .. import audit, util, vulns
from ..models import (CONTACT_CATEGORIES, PROCEDURE_CATEGORIES, VULN_STATUS, Asset, BackupCheck, BackupTarget,
                      Contact, Drill, MdsSds, Procedure, RegDocument, RemoteConnection, RemoteWorkLog, Vendor,
                      Vulnerability, VulnMatch, get_setting)
from ..web import app, flash, has_perm, is_vendor_user, redirect_to, render, require


# ---------------------------------------------------------------- バックアップ
def backup_status(t):
    checks = sorted(t.checks, key=lambda c: (c.checked_on, c.id))
    last = checks[-1] if checks else None
    restores = [c for c in checks if c.is_restore_test]
    last_restore = restores[-1] if restores else None
    today = util.today()
    due = (last.checked_on + util.dt_delta(t.check_interval_days)) if last else None
    rdue = (last_restore.checked_on + util.dt_delta(t.restore_test_interval_days)) if last_restore else None
    state = "ok"
    if not last or due < today or (last and last.result == "ng"):
        state = "danger"
    elif due and (due - today).days <= 7 or not last_restore or rdue < today:
        state = "warning"
    return dict(last=last, last_restore=last_restore, due=due, rdue=rdue, state=state)


@app.route("/backups")
@require("backups.view")
def backups():
    targets = list(BackupTarget.select().order_by(BackupTarget.name))
    recent = list(BackupCheck.select().order_by(BackupCheck.checked_on.desc(), BackupCheck.id.desc()).limit(15))
    return render("ops/backups.html", targets=targets, status={t.id: backup_status(t) for t in targets},
                  recent=recent)


@app.route("/backups/<tid:int>")
@require("backups.view")
def backup_detail(tid):
    redirect_to(f"/r/backup_targets/{tid}")


@app.route("/backups/print")
@require("backups.view")
def backups_print():
    fy = util.parse_int(request.query.get("fy"), util.fiscal_year())
    start, end = util.fy_range(fy)
    targets = list(BackupTarget.select().order_by(BackupTarget.name))
    checks = {t.id: list(BackupCheck.select().where((BackupCheck.target == t) & (BackupCheck.checked_on >= start)
                                                    & (BackupCheck.checked_on <= end))
                         .order_by(BackupCheck.checked_on)) for t in targets}
    audit.log("print", "backups", None, f"バックアップ確認記録 {util.wareki_fy(fy)} を印刷表示")
    return render("ops/backups_print.html", targets=targets, checks=checks, fy=fy)


# ---------------------------------------------------------------- ベンダー・外部接続
@app.route("/vendors")
@require("vendors.view")
def vendors():
    if is_vendor_user():  # 全ベンダーの一覧は見せない（自社分は絞り込み済みの台帳画面へ）
        redirect_to("/vendor-portal")
    vs = list(Vendor.select().order_by(Vendor.name))
    conns = list(RemoteConnection.select().order_by(RemoteConnection.vendor))
    logs = list(RemoteWorkLog.select().order_by(RemoteWorkLog.started_at.desc()).limit(10)) \
        if has_perm("worklog.view") else []
    mds = {v.id: list(MdsSds.select().where(MdsSds.vendor == v)) for v in vs}
    return render("ops/vendors.html", vendors=vs, conns=conns, logs=logs, mds=mds)


@app.route("/vendors/<vid:int>")
@require("vendors.view")
def vendor_detail(vid):
    if is_vendor_user():
        redirect_to("/vendor-portal")
    redirect_to(f"/r/vendors/{vid}")


@app.route("/vendors/connections/print")
@require("vendors.view")
def connections_print():
    if is_vendor_user():
        redirect_to("/r/connections")
    conns = list(RemoteConnection.select().order_by(RemoteConnection.vendor))
    audit.log("print", "connections", None, "外部接続点一覧を印刷表示")
    return render("ops/connections_print.html", conns=conns)


# ---------------------------------------------------------------- インシデント・BCP
@app.route("/bcp")
@require("bcp.view")
def bcp():
    contacts = list(Contact.select().order_by(Contact.sort, Contact.id))
    procs = list(Procedure.select().order_by(Procedure.sort, Procedure.id))
    drills = list(Drill.select().order_by(Drill.held_on.desc()).limit(10))
    docs = list(RegDocument.select().where(RegDocument.category.in_(["bcp", "contact", "rule"])))
    return render("ops/bcp.html", contacts=contacts, procs=procs, drills=drills, docs=docs,
                  CONTACT_CATEGORIES=CONTACT_CATEGORIES, PROCEDURE_CATEGORIES=PROCEDURE_CATEGORIES)


@app.route("/bcp/contacts")
@require("bcp.view")
def bcp_contacts():
    redirect_to("/r/contacts")


@app.route("/bcp/print/contacts")
@require("bcp.view")
def print_contacts():
    contacts = list(Contact.select().order_by(Contact.sort, Contact.id))
    grouped = [(k, label, [c for c in contacts if c.category == k]) for k, label in CONTACT_CATEGORIES.items()]
    audit.log("print", "contacts", None, "連絡体制表を印刷表示")
    return render("ops/print_contacts.html", grouped=[g for g in grouped if g[2]],
                  manager=get_setting("security_manager", ""))


@app.route("/bcp/print/procedure/<pid:int>")
@require("bcp.view")
def print_procedure(pid):
    p = Procedure.get_or_none(Procedure.id == pid) or abort(404)
    contacts = list(Contact.select().where(Contact.category == "internal").order_by(Contact.sort).limit(4))
    audit.log("print", "procedures", p.id, f"手順を印刷表示: {p.title}")
    return render("ops/print_procedure.html", p=p, lines=parse_procedure(p.body), contacts=contacts,
                  PROCEDURE_CATEGORIES=PROCEDURE_CATEGORIES)


def parse_procedure(body):
    out = []
    for line in (body or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("# "):
            out.append(("h", s[2:]))
        elif s.startswith(("- ", "・")):
            out.append(("c", s[2:] if s.startswith("- ") else s[1:]))
        else:
            out.append(("p", s))
    return out


# ---------------------------------------------------------------- 脆弱性
@app.route("/vulns")
@require("vulns.view")
def vulns_index():
    status = request.query.get("status", "open")
    q = VulnMatch.select().join(Vulnerability).switch(VulnMatch).join(Asset)
    if status == "open":
        q = q.where(VulnMatch.status.in_(["new", "doing"]))
    elif status in VULN_STATUS:
        q = q.where(VulnMatch.status == status)
    matches = list(q.order_by(Vulnerability.published_on.desc(), VulnMatch.id.desc()).limit(300))
    recent = list(Vulnerability.select().order_by(Vulnerability.imported_at.desc(), Vulnerability.id.desc()).limit(30))
    return render("ops/vulns.html", matches=matches, recent=recent, status=status, VULN_STATUS=VULN_STATUS,
                  total=Vulnerability.select().count())


@app.post("/vulns/import")
@require("vulns.edit")
def vulns_import():
    up = request.files.get("file")
    if not up or not up.raw_filename:
        flash("ファイルを選択してください", "danger")
        redirect_to("/vulns")
    try:
        rows = vulns.parse(util.decode_bytes(up.file.read()), up.raw_filename)
    except Exception as e:  # XML 解析エラー等
        flash(f"読み取れませんでした: {e}", "danger")
        redirect_to("/vulns")
    new = vulns.import_rows(rows)
    made = vulns.match_all()
    audit.log("import", "vulns", None, f"脆弱性情報取込 {len(rows)}件（新規{new}）照合候補 {made}件", {"file": up.raw_filename})
    flash(f"{len(rows)}件を取り込みました（新規 {new}件）。資産台帳との照合候補 {made}件。")
    redirect_to("/vulns")


@app.post("/vulns/rematch")
@require("vulns.edit")
def vulns_rematch():
    made = vulns.match_all()
    audit.log("update", "vulns", None, f"脆弱性の再照合 {made}件")
    flash(f"再照合しました。新しい照合候補 {made}件。")
    redirect_to("/vulns")


@app.post("/vulns/match/<mid:int>")
@require("vulns.edit")
def vulns_update(mid):
    m = VulnMatch.get_or_none(VulnMatch.id == mid) or abort(404)
    before = audit.snapshot(m)
    st = request.forms.get("status")
    if st in VULN_STATUS:
        m.status = st
    m.note = request.forms.getunicode("note") or m.note
    m.updated_at = util.now_dt()
    m.save()
    audit.log("update", "vulnmatches", m.id, f"{m.vuln.vuln_id} × {m.asset.name}: {VULN_STATUS[m.status]}",
              audit.diff(before, audit.snapshot(m)))
    if request.headers.get("HX-Request"):
        return render("ops/_vuln_row.html", m=m, VULN_STATUS=VULN_STATUS, saved=True)
    redirect_to("/vulns")
