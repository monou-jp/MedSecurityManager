# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""チェックリストの項目マスタ管理と集計。

項目マスタは JSON（medsecuritymanager/data/checklists/ と custom/checklists/）。
改訂版が出たら JSON を追加して `python manage.py import-checklist <file>` で取り込む。
過去年度の回答は当時のテンプレートに紐づいたまま残るので、改訂後も年度比較ができる。
"""
import glob
import json
import os

from . import config, util
from .db import db
from .models import (ChecklistAnswer, ChecklistItem, ChecklistRound, ChecklistTemplate, Task)


def checklist_files():
    files = sorted(glob.glob(os.path.join(config.PKG_DIR, "data", "checklists", "*.json")))
    files += sorted(glob.glob(os.path.join(config.settings.custom_dir, "checklists", "*.json")))
    return files


def import_template(path_or_dict, replace=False):
    data = path_or_dict
    if isinstance(path_or_dict, str):
        with open(path_or_dict, encoding="utf-8") as f:
            data = json.load(f)
    with db.atomic():
        tpl = ChecklistTemplate.get_or_none(ChecklistTemplate.code == data["code"])
        if tpl and not replace:
            return tpl, False
        if tpl and replace:
            if ChecklistRound.select().where(ChecklistRound.template == tpl).exists():
                # 回答済みの版は壊さない: 項目の文言・解説だけ更新し、新規項目は追加
                existing = {i.code: i for i in tpl.items}
                for n, it in enumerate(data["items"]):
                    obj = existing.get(it["code"]) or ChecklistItem(template=tpl, code=it["code"])
                    _apply_item(obj, it, n)
                    obj.save()
                tpl.title = data["title"]
                tpl.note = data.get("note")
                tpl.save()
                return tpl, True
            ChecklistItem.delete().where(ChecklistItem.template == tpl).execute()
        else:
            tpl = ChecklistTemplate(code=data["code"])
        tpl.title = data["title"]
        tpl.kind = data.get("kind", "facility")
        tpl.edition = data.get("edition", "")
        tpl.source = data.get("source")
        tpl.guideline = data.get("guideline")
        tpl.note = data.get("note")
        tpl.is_active = data.get("is_active", True)
        tpl.save()
        for n, it in enumerate(data["items"]):
            obj = ChecklistItem(template=tpl, code=it["code"])
            _apply_item(obj, it, n)
            obj.save()
        # 同種の旧版は非アクティブ化（新年度の回答は新しい版で開始）
        if tpl.is_active:
            (ChecklistTemplate.update(is_active=False)
             .where((ChecklistTemplate.kind == tpl.kind) & (ChecklistTemplate.id != tpl.id)).execute())
        return tpl, True


def _apply_item(obj, it, n):
    obj.section_no = it.get("section_no") or int(str(it["code"]).split("-")[0])
    obj.section = it.get("section", "")
    obj.scope = it.get("scope")
    obj.text = it["text"]
    obj.help = it.get("help")
    obj.guideline_refs = it.get("guideline_refs")
    obj.onsite_check = bool(it.get("onsite_check"))
    obj.allow_na = bool(it.get("allow_na"))
    obj.links = it.get("links") or {}
    obj.sort = it.get("sort", n)


def export_template(tpl):
    return dict(code=tpl.code, kind=tpl.kind, edition=tpl.edition, title=tpl.title, source=tpl.source,
                guideline=tpl.guideline, note=tpl.note,
                items=[dict(code=i.code, section_no=i.section_no, section=i.section, scope=i.scope,
                            text=i.text, help=i.help, guideline_refs=i.guideline_refs,
                            onsite_check=i.onsite_check, allow_na=i.allow_na, links=i.links, sort=i.sort)
                       for i in tpl.items.order_by(ChecklistItem.sort)])


def ensure_templates():
    """未登録の同梱テンプレートだけ登録（既存は変更しない）。"""
    for f in checklist_files():
        try:
            import_template(f, replace=False)
        except Exception:  # 壊れたJSONで起動不能にしない
            import logging
            logging.getLogger(__name__).exception("checklist import failed: %s", f)


def active_template(kind="facility"):
    return (ChecklistTemplate.select().where((ChecklistTemplate.kind == kind) & (ChecklistTemplate.is_active))
            .order_by(ChecklistTemplate.id.desc()).first())


def items_of(tpl):
    return list(tpl.items.order_by(ChecklistItem.sort, ChecklistItem.id))


def create_round(tpl, fiscal_year, round_no=1, vendor=None, checker=None):
    with db.atomic():
        rnd = ChecklistRound.create(template=tpl, fiscal_year=fiscal_year, round_no=round_no,
                                    vendor=vendor, checker=checker, started_on=util.today())
        prev = previous_round(rnd)
        prev_ans = {a.item.code: a for a in prev.answers} if prev else {}
        for it in items_of(tpl):
            p = prev_ans.get(it.code)
            # 前回の回答メモを引き継ぐ（回答そのものは毎回確認し直す前提で空にする）
            ChecklistAnswer.create(round=rnd, item=it, answer="", note=p.note if p else None)
    return rnd


def previous_round(rnd):
    q = (ChecklistRound.select().join(ChecklistTemplate)
         .where((ChecklistTemplate.kind == rnd.template.kind) & (ChecklistRound.id != rnd.id)))
    vid = rnd.__data__.get("vendor")
    q = q.where(ChecklistRound.vendor == vid) if vid else q.where(ChecklistRound.vendor.is_null())
    q = (q.where((ChecklistRound.fiscal_year < rnd.fiscal_year) |
                ((ChecklistRound.fiscal_year == rnd.fiscal_year) & (ChecklistRound.round_no < rnd.round_no)))
         .order_by(ChecklistRound.fiscal_year.desc(), ChecklistRound.round_no.desc()))
    return q.first()


def answers_of(rnd):
    return list(ChecklistAnswer.select(ChecklistAnswer, ChecklistItem).join(ChecklistItem)
                .where(ChecklistAnswer.round == rnd).order_by(ChecklistItem.sort, ChecklistItem.id))


def stats(rnd):
    ans = answers_of(rnd)
    c = {"yes": 0, "no": 0, "na": 0, "": 0}
    for a in ans:
        c[a.answer if a.answer in c else ""] += 1
    applicable = len(ans) - c["na"]
    rate = round(c["yes"] * 100 / applicable) if applicable else 0
    missing_target = sum(1 for a in ans if a.answer == "no" and not a.target_on)
    missing_date = sum(1 for a in ans if a.answer and not a.checked_on)
    return dict(total=len(ans), yes=c["yes"], no=c["no"], na=c["na"], blank=c[""], rate=rate,
                missing_target=missing_target, missing_date=missing_date,
                complete=(c[""] == 0 and missing_target == 0 and missing_date == 0))


def latest_facility_round(fy=None):
    q = (ChecklistRound.select().join(ChecklistTemplate)
         .where((ChecklistTemplate.kind == "facility") & (ChecklistRound.vendor.is_null())))
    if fy:
        q = q.where(ChecklistRound.fiscal_year == fy)
    return q.order_by(ChecklistRound.fiscal_year.desc(), ChecklistRound.round_no.desc()).first()


def comparison(kind="facility", vendor=None, years=5):
    """年度比較: {item_code: {fy: answer}} と 項目文言・年度一覧。各年度は最終回の回答を採用。"""
    q = (ChecklistRound.select().join(ChecklistTemplate).where(ChecklistTemplate.kind == kind))
    q = q.where(ChecklistRound.vendor == vendor) if vendor else q.where(ChecklistRound.vendor.is_null())
    by_year = {}
    for r in q.order_by(ChecklistRound.fiscal_year, ChecklistRound.round_no):
        by_year[r.fiscal_year] = r
    fys = sorted(by_year)[-years:]
    table, labels, rates = {}, {}, {}
    for fy in fys:
        r = by_year[fy]
        rates[fy] = stats(r)["rate"]
        for a in answers_of(r):
            table.setdefault(a.item.code, {})[fy] = a.answer
            labels[a.item.code] = (a.item.sort, a.item.text)
    codes = sorted(labels, key=lambda c: (labels[c][0], c))
    return dict(years=fys, codes=codes, labels={c: labels[c][1] for c in codes}, table=table, rates=rates,
                rounds=by_year)


def make_tasks_for_round(rnd, created_by=None):
    """「いいえ」の項目を改善タスク化（既存の未完了タスクがあれば重複作成しない）。"""
    made = 0
    for a in answers_of(rnd):
        if a.answer != "no":
            continue
        exists = Task.select().where((Task.source_type == "checklist") & (Task.checklist_code == a.item.code)
                                     & (Task.status != "done")).exists()
        if exists:
            continue
        Task.create(title=f"[{a.item.code}] {a.item.text[:60]}", description=a.note,
                    source_type="checklist", source_id=a.id, checklist_code=a.item.code,
                    due_on=a.target_on, priority="high" if a.item.onsite_check else "mid",
                    created_by=created_by)
        made += 1
    return made
