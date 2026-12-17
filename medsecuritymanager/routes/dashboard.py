# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""ダッシュボード・経営層向けサマリー・ベンダーポータル。"""
from bottle import request

from .. import alerts as alerts_mod
from .. import audit, checklist, util
from ..models import (ASSET_TYPES, AccountReview, Asset, BackupCheck, BackupTarget, ChecklistRound,
                      ChecklistTemplate, Drill, RemoteConnection, RemoteWorkLog, System, Task, Training,
                      Vendor, get_setting)
from ..web import app, current_user, has_perm, is_vendor_user, redirect_to, render, require


def section_rates(rnd):
    secs = {}
    for a in checklist.answers_of(rnd):
        s = secs.setdefault(a.item.section_no, dict(name=a.item.section, yes=0, applicable=0, no=0, blank=0))
        if a.answer == "na":
            continue
        s["applicable"] += 1
        if a.answer == "yes":
            s["yes"] += 1
        elif a.answer == "no":
            s["no"] += 1
        else:
            s["blank"] += 1
    for s in secs.values():
        s["rate"] = round(s["yes"] * 100 / s["applicable"]) if s["applicable"] else 0
    return [secs[k] for k in sorted(secs)]


def overview():
    fy = util.fiscal_year()
    rnd = checklist.latest_facility_round(fy)
    prev = checklist.latest_facility_round(fy - 1)
    al = alerts_mod.compute()
    today = util.today()
    open_tasks = Task.select().where(Task.status != "done")
    assets = Asset.select().where(Asset.status != "disposed")
    by_type = {}
    for a in assets:
        by_type[a.asset_type] = by_type.get(a.asset_type, 0) + 1
    eos_past = assets.where(Asset.eos_date < today).count()
    targets = list(BackupTarget.select())
    last_restore = (BackupCheck.select().where(BackupCheck.is_restore_test).order_by(BackupCheck.checked_on.desc())
                    .first())
    reviews = []
    for s in System.select():
        r = AccountReview.select().where(AccountReview.system == s).order_by(AccountReview.reviewed_on.desc()).first()
        reviews.append(dict(system=s, review=r,
                            open=sum(1 for f in r.findings if not f.resolution and f.kind != "admin") if r else 0))
    return dict(
        fy=fy, rnd=rnd, stats=checklist.stats(rnd) if rnd else None, sections=section_rates(rnd) if rnd else [],
        prev_stats=checklist.stats(prev) if prev and prev.id != (rnd.id if rnd else None) else None,
        alerts=al, alert_counts=alerts_mod.counts(al),
        tasks=list(open_tasks.order_by(Task.due_on.is_null(), Task.due_on).limit(8)),
        task_total=open_tasks.count(),
        task_overdue=open_tasks.where(Task.due_on < today).count(),
        asset_total=assets.count(), assets_by_type=[(ASSET_TYPES.get(k, k), v) for k, v in sorted(by_type.items())],
        eos_past=eos_past, backup_targets=len(targets), last_restore=last_restore,
        backup_overdue=sum(1 for a in al if a["category"] == "バックアップ" and a["title"].startswith("確認期限超過")),
        reviews=reviews, last_drill=Drill.select().order_by(Drill.held_on.desc()).first(),
        last_training=Training.select().order_by(Training.held_on.desc()).first(),
        connections=RemoteConnection.select().count(),
        unrestricted=RemoteConnection.select().where(RemoteConnection.source_restricted == False).count(),  # noqa
    )


@app.route("/")
@require()
def dashboard():
    if is_vendor_user():
        redirect_to("/vendor-portal")
    if not has_perm("dashboard"):
        redirect_to("/account")
    ctx = overview()
    if not has_perm("accounts.view"):
        ctx["reviews"] = []
    return render("dashboard.html", **ctx)


@app.route("/summary")
@require("summary.view")
def summary():
    ctx = overview()
    audit.log("print", "summary", None, "経営層向けサマリーを表示")
    return render("summary.html", manager=get_setting("security_manager", ""), **ctx)


@app.route("/alerts")
@require("dashboard")
def alerts_page():
    al = alerts_mod.compute()
    cat = request.query.get("category")
    cats = sorted({a["category"] for a in al})
    if cat:
        al = [a for a in al if a["category"] == cat]
    return render("alerts.html", alerts=al, cats=cats, cat=cat)


@app.route("/vendor-portal")
@require("vendor.portal")
def vendor_portal():
    user = current_user()
    v = Vendor.get_or_none(Vendor.id == user.vendor_id)
    rounds = []
    if v:
        rounds = list(ChecklistRound.select().join(ChecklistTemplate)
                      .where((ChecklistRound.vendor == v) & (ChecklistTemplate.kind == "vendor"))
                      .order_by(ChecklistRound.fiscal_year.desc()))
    return render("vendor_portal.html", vendor=v, rounds=rounds,
                  connections=list(RemoteConnection.select().where(RemoteConnection.vendor == v)) if v else [],
                  logs=list(RemoteWorkLog.select().where(RemoteWorkLog.vendor == v)
                            .order_by(RemoteWorkLog.started_at.desc()).limit(10)) if v else [],
                  assets=Asset.select().where(Asset.vendor == v).count() if v else 0,
                  stats={r.id: checklist.stats(r) for r in rounds})
