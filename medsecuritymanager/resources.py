# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""汎用台帳（CRUD）定義。

各台帳の「項目・一覧列・検索・絞り込み・CSV・添付・関連表示」をここで宣言的に定義する。
画面・CSV入出力・操作ログは routes/crud.py がこの定義から自動生成する。

カスタマイズ:
- 項目の追加は custom/fields.json（コード改修不要、値は extra(JSON) に保存）
- 項目ラベルの変更・非表示は custom/labels.json
- 台帳そのものの追加はプラグインから register(Resource(...)) で可能
"""
import datetime as dt
import json
import os

from . import config, util
from .models import (ASSET_STATUS, ASSET_TYPES, CONTACT_CATEGORIES, DOC_CATEGORIES, PRIORITY,
                     PROCEDURE_CATEGORIES, STAFF_STATUS, TASK_STATUS, Asset, BackupCheck, BackupTarget,
                     Contact, Department, Drill, MdsSds, NetworkZone, Procedure, RegDocument,
                     RemoteConnection, RemoteWorkLog, Staff, System, Task, Training, Vendor, VULN_STATUS,
                     VulnMatch, Vulnerability)


class F:
    def __init__(self, name, label, type="text", choices=None, required=False, help=None, model=None,
                 list=False, placeholder=None, extra=False, readonly=False, hide_for_vendor=False):
        self.name, self.label, self.type = name, label, type
        self.choices = choices
        self.required, self.help, self.model = required, help, model
        self.list, self.placeholder, self.extra = list, placeholder, extra
        self.readonly, self.hide_for_vendor = readonly, hide_for_vendor

    # ---- 値の取得・表示
    def raw(self, obj):
        if self.extra:
            return (obj.extra or {}).get(self.name)
        if self.type == "fk":
            return obj.__data__.get(self.name)
        return getattr(obj, self.name, None)

    def display(self, obj):
        v = self.raw(obj)
        if v in (None, ""):
            return ""
        if self.type == "fk":
            rel = getattr(obj, self.name, None)
            return str(rel) if rel else ""
        if self.type == "select":
            return (self.choices or {}).get(v, v)
        if self.type == "bool":
            return "○" if v else ""
        if self.type == "date":
            return util.fmt_date(v if not isinstance(v, str) else util.parse_date(v))
        if self.type == "datetime":
            return v.strftime("%Y/%m/%d %H:%M") if hasattr(v, "strftime") else str(v)
        return str(v)

    def options(self):
        if self.type == "select":
            return list((self.choices or {}).items())
        if self.type == "fk":
            vendor_id = None
            try:
                from .web import current_user
                u = current_user()
                if u and u.role == "vendor":
                    vendor_id = u.vendor_id or -1
            except Exception:  # リクエスト外（CLI 等）
                pass
            return fk_choices(self, vendor_id)
        return []

    # ---- 入力値の変換
    def parse(self, value):
        if self.type == "bool":
            return util.parse_bool(value)
        if value is None:
            return None
        value = str(value).strip()
        if value == "":
            return None if self.type != "text" or not self.required else ""
        if self.type == "int":
            return util.parse_int(value)
        if self.type == "date":
            return util.parse_date(value)
        if self.type == "datetime":
            return util.parse_datetime(value)
        if self.type == "fk":
            return util.parse_int(value)
        return value


def fk_choices(field, vendor_id=None):
    """参照先の選択肢。vendor_id 指定時（保守ベンダーのユーザー）は自社に紐づくものだけに絞る。"""
    model = field.model
    q = model.select()
    if vendor_id is not None:
        if model is Vendor:
            q = q.where(Vendor.id == vendor_id)
        elif "vendor" in model._meta.fields:
            q = q.where(model._meta.fields["vendor"] == vendor_id)
        elif model in (Department, NetworkZone):
            pass  # 施設共通の区分（機微情報なし）
        else:
            return []
    return [(o.id, str(o)) for o in q]


class Resource:
    def __init__(self, name, model, title, fields, list_cols, perm_view, perm_edit, search=(),
                 filters=(), order=None, key_field=None, vendor_field=None, related=(), icon="table",
                 description=None, defaults=None, attachable=True, csv=True, printable=True,
                 title_field=None, allow_vendor_create=False, back_url=None):
        self.name, self.model, self.title = name, model, title
        self.fields = list(fields)
        self.list_cols = list(list_cols)
        self.perm_view, self.perm_edit = perm_view, perm_edit
        self.search, self.filters = list(search), list(filters)
        self.order = order
        self.key_field = key_field
        self.vendor_field = vendor_field
        self.related = list(related)            # (見出し, resource名, FK項目名)
        self.icon, self.description = icon, description
        self.defaults = defaults or {}
        self.attachable, self.csv, self.printable = attachable, csv, printable
        self.title_field = title_field
        self.allow_vendor_create = allow_vendor_create
        self.back_url = back_url

    def field(self, name):
        return next((f for f in self.fields if f.name == name), None)

    def all_fields(self, for_vendor=False):
        return [f for f in self.fields if not (for_vendor and f.hide_for_vendor)]


REGISTRY = {}


def register(res):
    REGISTRY[res.name] = res
    return res


def _load_custom(filename):
    path = os.path.join(config.settings.custom_dir, filename)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


# ---------------------------------------------------------------- 定義
YN = None

register(Resource(
    "assets", Asset, "IT資産台帳", icon="pc-display", perm_view="assets.view", perm_edit="assets.edit",
    description="サーバ・端末・ネットワーク機器・ネットワーク接続の医療機器（チェックリスト 2-①）",
    key_field="mgmt_no", vendor_field="vendor", search=["mgmt_no", "name", "maker", "model", "os", "ip_address",
                                                         "hostname", "location", "user_name", "software"],
    filters=["asset_type", "status", "network_zone", "department", "vendor"],
    list_cols=["mgmt_no", "asset_type", "name", "os", "network_zone", "location", "eos_date", "status"],
    order="mgmt_no", defaults={"status": "active", "asset_type": "terminal"},
    related=[("脆弱性照合結果", "vulnmatches", "asset")],
    fields=[
        F("mgmt_no", "管理番号"), F("asset_type", "種別", "select", ASSET_TYPES, required=True),
        F("name", "名称・コンピュータ名", required=True), F("maker", "メーカー"), F("model", "機種・型番"),
        F("os", "OS"), F("os_version", "OSバージョン"), F("firmware", "ファームウェア"),
        F("software", "主要ソフトウェアとバージョン", "textarea", placeholder="例: ○○電子カルテ 2.0"),
        F("ip_address", "IPアドレス"), F("mac_address", "MACアドレス"), F("hostname", "ホスト名"),
        F("location", "設置場所"), F("department", "管理部署", "fk", model=Department),
        F("user_name", "利用者"), F("system", "所属システム", "fk", model=System),
        F("vendor", "保守ベンダー", "fk", model=Vendor),
        F("network_zone", "ネットワーク区分", "fk", model=NetworkZone),
        F("eos_date", "サポート終了日", "date", help="期限前に警告します（既定180日前・設定で変更可）"),
        F("purchased_on", "導入日", "date"), F("status", "状態", "select", ASSET_STATUS),
        F("is_medical_device", "医療機器", "bool"), F("remote_maintenance", "リモート保守あり", "bool",
                                                       help="チェックリスト 2-②"),
        F("two_factor", "ログイン二要素認証", placeholder="例: 実装済 / R10更改時予定 / みなし措置（踏み台）"),
        F("usb_restricted", "USB等の接続制限", "bool", help="チェックリスト 2-⑨"),
        F("last_patched_on", "最終パッチ適用日", "date", help="チェックリスト 2-⑥"),
        F("note", "備考", "textarea"),
    ]))

register(Resource(
    "systems", System, "医療情報システム", icon="diagram-3", perm_view="assets.view", perm_edit="masters.edit",
    description="電子カルテ・レセコン・PACS 等。アカウント棚卸しとバックアップの単位",
    search=["name", "category"], list_cols=["name", "category", "vendor", "network_zone", "app_2fa"],
    vendor_field="vendor", related=[("IT資産", "assets", "system"), ("バックアップ対象", "backup_targets", "system"),
                                    ("MDS/SDS", "mdssds", "system")],
    fields=[F("name", "システム名", required=True), F("category", "分類", placeholder="電子カルテ / レセコン / 部門システム"),
            F("vendor", "提供・保守事業者", "fk", model=Vendor), F("network_zone", "ネットワーク区分", "fk", model=NetworkZone),
            F("app_2fa", "アプリログイン二要素認証", help="チェックリスト 2-⑪"),
            F("review_interval_days", "アカウント棚卸し周期（日）", "int"), F("description", "説明", "textarea")],
    defaults={"review_interval_days": 180}))

register(Resource(
    "zones", NetworkZone, "ネットワーク区分", icon="bounding-box", perm_view="assets.view", perm_edit="masters.edit",
    search=["name"], list_cols=["name", "internet", "description"], order="sort", attachable=True,
    description="電子カルテ系／インターネット系 など。構成図ファイルを添付できます",
    related=[("この区分の資産", "assets", "network_zone")],
    fields=[F("name", "区分名", required=True), F("internet", "インターネット接続あり", "bool"),
            F("description", "説明・接続ルール", "textarea"), F("sort", "並び順", "int")]))

register(Resource(
    "departments", Department, "部署", icon="building", perm_view="staff.view", perm_edit="staff.edit",
    search=["name"], list_cols=["name", "sort"], order="sort", attachable=False, key_field="name",
    fields=[F("name", "部署名", required=True), F("sort", "並び順", "int")]))

register(Resource(
    "staff", Staff, "職員名簿", icon="person-vcard", perm_view="staff.view", perm_edit="staff.edit",
    description="アカウント棚卸しの突合に使います（患者情報は扱いません）",
    key_field="code", search=["code", "name", "kana", "job_title"], filters=["status", "department"],
    list_cols=["code", "name", "department", "job_title", "status", "retired_on", "transferred_on"],
    order="code", attachable=False, defaults={"status": "active"},
    fields=[F("code", "職員番号"), F("name", "氏名", required=True), F("kana", "フリガナ"),
            F("department", "部署", "fk", model=Department), F("job_title", "職種"),
            F("status", "在籍区分", "select", STAFF_STATUS), F("hired_on", "入職日", "date"),
            F("retired_on", "退職日", "date"), F("transferred_on", "直近の異動日", "date"),
            F("note", "備考", "textarea")]))

register(Resource(
    "vendors", Vendor, "保守ベンダー", icon="briefcase", perm_view="vendors.view", perm_edit="vendors.edit",
    search=["name", "contact_person", "phone", "email"], list_cols=["name", "contact_person", "phone",
                                                                    "emergency_phone", "contract_until"],
    key_field="name", back_url="/vendors",
    related=[("リモート保守回線・VPN機器", "connections", "vendor"), ("リモート作業記録", "worklogs", "vendor"),
             ("MDS/SDS", "mdssds", "vendor"), ("担当システム", "systems", "vendor"), ("保守対象の資産", "assets", "vendor")],
    fields=[F("name", "事業者名", required=True), F("contact_person", "担当者"), F("phone", "電話"),
            F("emergency_phone", "緊急連絡先（夜間・休日）"), F("email", "メール"), F("address", "所在地"),
            F("contract_summary", "保守契約の範囲", "textarea", help="責任分界の確認に使います（事業者確認用の「対象外」）"),
            F("contract_until", "契約期限", "date"),
            F("has_manager", "事業者内の管理責任者設置", "bool"),
            F("checklist_collected_on", "事業者確認用チェックリスト回収日", "date"),
            F("note", "備考", "textarea")]))

register(Resource(
    "connections", RemoteConnection, "リモート保守回線・VPN機器", icon="router", perm_view="vendors.view",
    perm_edit="vendors.edit", vendor_field="vendor", back_url="/vendors",
    description="外部接続点の一覧（チェックリスト 2-②、2-⑭）",
    search=["device_name", "method", "line"], filters=["vendor"],
    list_cols=["vendor", "method", "device_name", "device_firmware", "source_restricted", "always_on",
               "last_reviewed_on"],
    fields=[F("vendor", "ベンダー", "fk", model=Vendor, required=True), F("system", "対象システム", "fk", model=System),
            F("method", "接続方式", placeholder="IPsec-VPN / SSL-VPN / 専用線 / クラウド型リモート"),
            F("device_name", "VPN装置・接続機器"), F("device_firmware", "装置ファームウェア"),
            F("asset", "資産台帳の機器", "fk", model=Asset), F("line", "回線"),
            F("source_restricted", "接続元制限あり", "bool"), F("always_on", "常時接続", "bool"),
            F("approval_required", "接続時の事前承認", "bool"), F("last_reviewed_on", "最終確認日", "date"),
            F("note", "備考", "textarea")], defaults={"approval_required": True}))

register(Resource(
    "worklogs", RemoteWorkLog, "リモート作業記録", icon="journal-text", perm_view="worklog.view",
    perm_edit="worklog.edit", vendor_field="vendor", allow_vendor_create=True, order="-started_at",
    search=["worker", "purpose", "target"], filters=["vendor"], back_url="/vendors",
    list_cols=["started_at", "ended_at", "vendor", "worker", "purpose", "approved_by"],
    fields=[F("vendor", "ベンダー", "fk", model=Vendor, required=True, hide_for_vendor=True),
            F("connection", "使用した接続", "fk", model=RemoteConnection),
            F("started_at", "開始日時", "datetime", required=True), F("ended_at", "終了日時", "datetime"),
            F("worker", "作業者", required=True), F("purpose", "作業目的・内容", "textarea", required=True),
            F("target", "対象機器・システム"), F("approved_by", "院内承認者"), F("result", "結果・特記事項", "textarea")]))

register(Resource(
    "mdssds", MdsSds, "MDS/SDS", icon="file-earmark-check", perm_view="vendors.view", perm_edit="vendors.edit",
    vendor_field="vendor", back_url="/vendors", description="医療情報セキュリティ開示書の保管・期限管理（2-③）",
    search=["product", "version"], filters=["vendor"],
    list_cols=["vendor", "system", "doc_type", "product", "version", "received_on", "review_due"],
    fields=[F("vendor", "ベンダー", "fk", model=Vendor, required=True), F("system", "システム", "fk", model=System),
            F("doc_type", "種別", "select", {"MDS/SDS": "MDS/SDS", "MDS": "MDS", "SDS": "SDS"}),
            F("product", "製品・サービス名"), F("version", "版"), F("received_on", "受領日", "date"),
            F("review_due", "次回見直し期限", "date"), F("note", "備考", "textarea")],
    defaults={"doc_type": "MDS/SDS"}))

register(Resource(
    "backup_targets", BackupTarget, "バックアップ対象", icon="hdd-stack", perm_view="backups.view",
    perm_edit="backups.edit", back_url="/backups", search=["name", "method", "storage_location"],
    list_cols=["name", "system", "method", "generations", "offline", "check_interval_days"],
    related=[("確認記録", "backup_checks", "target")],
    fields=[F("name", "対象名", required=True), F("system", "システム", "fk", model=System),
            F("method", "方式", placeholder="NAS / テープ / 外付けHDD / クラウド / 遠隔地"),
            F("frequency", "取得頻度", placeholder="日次 / 週次"), F("generations", "世代数", "int"),
            F("offline", "オフライン保管あり", "bool", help="3世代目以降はオフライン（書込不可）推奨"),
            F("immutable", "改ざん不可（イミュータブル）", "bool"), F("storage_location", "保管場所"),
            F("check_interval_days", "確認周期（日）", "int"), F("restore_test_interval_days", "復元テスト周期（日）", "int"),
            F("rpo_hours", "目標復旧時点 RPO（時間）", "int"), F("rto_hours", "目標復旧時間 RTO（時間）", "int"),
            F("note", "復旧手順・備考", "textarea")],
    defaults={"generations": 3, "check_interval_days": 30, "restore_test_interval_days": 365}))

register(Resource(
    "backup_checks", BackupCheck, "バックアップ確認記録", icon="check2-square", perm_view="backups.view",
    perm_edit="backups.edit", order="-checked_on", filters=["target", "result"], back_url="/backups",
    list_cols=["checked_on", "target", "checker", "result", "is_restore_test", "restore_result"],
    fields=[F("target", "対象", "fk", model=BackupTarget, required=True), F("checked_on", "確認日", "date", required=True),
            F("checker", "確認者", required=True), F("result", "結果", "select", {"ok": "正常", "ng": "異常"}),
            F("generations_ok", "世代数どおり保持", "bool"), F("offline_ok", "オフライン媒体を確認", "bool"),
            F("is_restore_test", "復元テストを実施", "bool"), F("restore_result", "復元テスト結果"),
            F("restore_minutes", "復元所要時間（分）", "int"), F("note", "備考", "textarea")],
    defaults={"result": "ok", "generations_ok": True, "offline_ok": True}))

register(Resource(
    "contacts", Contact, "連絡体制表", icon="telephone", perm_view="bcp.view", perm_edit="bcp.edit",
    back_url="/bcp", order="sort", filters=["category"], search=["organization", "name", "role", "phone"],
    list_cols=["category", "organization", "role", "name", "phone", "phone2", "hours"], attachable=False,
    fields=[F("category", "区分", "select", CONTACT_CATEGORIES, required=True), F("organization", "組織・部署"),
            F("role", "役割"), F("name", "氏名"), F("phone", "電話"), F("phone2", "電話2（携帯・夜間）"),
            F("email", "メール"), F("hours", "対応時間帯"), F("note", "備考", "textarea"), F("sort", "並び順", "int")]))

register(Resource(
    "procedures", Procedure, "対応手順", icon="list-ol", perm_view="bcp.view", perm_edit="bcp.edit",
    back_url="/bcp", order="sort", filters=["category"], search=["title", "body"],
    list_cols=["category", "title", "owner"],
    fields=[F("category", "区分", "select", PROCEDURE_CATEGORIES, required=True), F("title", "表題", required=True),
            F("body", "手順（1行1項目。行頭「- 」でチェック欄付き、「# 」で見出し）", "textarea", required=True),
            F("owner", "担当"), F("sort", "並び順", "int")]))

register(Resource(
    "drills", Drill, "訓練記録", icon="flag", perm_view="bcp.view", perm_edit="bcp.edit", back_url="/bcp",
    order="-held_on", search=["title", "scenario"], list_cols=["held_on", "title", "duration_minutes"],
    fields=[F("held_on", "実施日", "date", required=True), F("title", "訓練名", required=True),
            F("scenario", "想定シナリオ", "textarea"), F("participants", "参加者", "textarea"),
            F("duration_minutes", "所要時間（分）", "int"), F("findings", "気づき・課題", "textarea"),
            F("improvements", "改善事項", "textarea")]))

register(Resource(
    "documents", RegDocument, "規程・文書台帳", icon="folder2-open", perm_view="docs.view", perm_edit="docs.edit",
    description="運用管理規程・BCP・連絡体制図など、立入検査で現物確認される文書（4-①、3-①、3-③）",
    search=["title", "owner", "checklist_codes"], filters=["category"],
    list_cols=["category", "title", "version", "revised_on", "review_due", "checklist_codes"],
    fields=[F("title", "文書名", required=True), F("category", "区分", "select", DOC_CATEGORIES),
            F("version", "版"), F("established_on", "制定日", "date"), F("revised_on", "改定日", "date"),
            F("review_due", "次回見直し期限", "date"), F("owner", "所管"),
            F("checklist_codes", "関連チェック項目", placeholder="例: 4-①, 3-③"), F("note", "備考", "textarea")]))

register(Resource(
    "trainings", Training, "研修記録", icon="mortarboard", perm_view="training.view", perm_edit="training.edit",
    description="職員向け情報セキュリティ研修（MedTraining Manager 連携用に外部IDを保持）",
    order="-held_on", search=["title", "target", "instructor"],
    list_cols=["held_on", "title", "category", "attendees", "target_count"],
    fields=[F("held_on", "実施日", "date", required=True), F("title", "研修名", required=True),
            F("category", "区分", placeholder="全職員 / 管理者 / 新人 / 標的型メール訓練"), F("target", "対象"),
            F("attendees", "受講者数", "int"), F("target_count", "対象者数", "int"), F("instructor", "講師"),
            F("external_ref", "外部システムID", help="MedTraining Manager 等の研修ID"), F("note", "備考", "textarea")]))

register(Resource(
    "tasks", Task, "改善タスク", icon="list-check", perm_view="tasks.view", perm_edit="tasks.edit",
    order="due_on", search=["title", "description", "assignee", "checklist_code"],
    filters=["status", "priority", "source_type"],
    list_cols=["status", "priority", "title", "assignee", "due_on", "progress"],
    defaults={"status": "todo", "priority": "mid", "progress": 0},
    fields=[F("title", "件名", required=True), F("description", "内容・経過", "textarea"),
            F("status", "状況", "select", TASK_STATUS), F("priority", "優先度", "select", PRIORITY),
            F("assignee", "担当"), F("due_on", "期限", "date"), F("progress", "進捗（%）", "int"),
            F("checklist_code", "関連チェック項目"),
            F("source_type", "発生元", "select", {"manual": "手動", "checklist": "チェックリスト", "asset": "IT資産",
                                                  "account": "アカウント棚卸し", "backup": "バックアップ",
                                                  "vuln": "脆弱性", "drill": "訓練"}),
            F("completed_on", "完了日", "date")]))

register(Resource(
    "vulnmatches", VulnMatch, "脆弱性照合結果", icon="shield-exclamation", perm_view="vulns.view",
    perm_edit="vulns.edit", filters=["status"], list_cols=["vuln", "asset", "matched_by", "status"],
    back_url="/vulns", csv=True, attachable=False,
    fields=[F("vuln", "脆弱性", "fk", model=Vulnerability, required=True), F("asset", "資産", "fk", model=Asset, required=True),
            F("matched_by", "照合理由", readonly=True), F("status", "対応状況", "select", VULN_STATUS),
            F("note", "対応内容・判断理由", "textarea")], defaults={"status": "new"}))


def apply_customizations():
    """custom/fields.json（項目追加）と custom/labels.json（ラベル変更・非表示）を反映。"""
    fields = _load_custom("fields.json")
    for res_name, defs in fields.items():
        res = REGISTRY.get(res_name)
        if not res or not hasattr(res.model, "extra"):
            continue
        for d in defs:
            if res.field(d["name"]):
                continue
            res.fields.append(F(d["name"], d.get("label", d["name"]), d.get("type", "text"),
                                choices=d.get("choices"), help=d.get("help"), extra=True,
                                placeholder=d.get("placeholder")))
            if d.get("list"):
                res.list_cols.append(d["name"])
    labels = _load_custom("labels.json")
    for res_name, conf in labels.items():
        res = REGISTRY.get(res_name)
        if not res:
            continue
        for name, label in (conf.get("labels") or {}).items():
            f = res.field(name)
            if f:
                f.label = label
        hide = set(conf.get("hide") or [])
        res.fields = [f for f in res.fields if f.name not in hide or f.required]
        res.list_cols = [c for c in res.list_cols if c not in hide]
        if conf.get("title"):
            res.title = conf["title"]


apply_customizations()


# ---------------------------------------------------------------- CSV
def export_rows(res, query):
    fields = res.fields
    header = [f.label for f in fields]
    rows = []
    for obj in query:
        row = []
        for f in fields:
            v = f.raw(obj)
            if f.type == "fk":
                v = f.display(obj)
            elif f.type == "select":
                v = f.display(obj)
            elif f.type == "bool":
                v = "1" if v else "0"
            elif isinstance(v, dt.datetime):
                v = v.strftime("%Y-%m-%d %H:%M")
            elif isinstance(v, dt.date):
                v = v.strftime("%Y-%m-%d")
            row.append(v)
        rows.append(row)
    return header, rows


AUTO_CREATE_FK = {Department, NetworkZone, Vendor, System}


def import_csv(res, text, vendor=None):
    """CSV取込。ヘッダは項目ラベルまたは項目名。key_field が一致する行は更新。戻り値: (新規, 更新, エラー一覧)"""
    rows = util.read_csv(text)
    by_header = {}
    for f in res.fields:
        by_header[f.label] = f
        by_header[f.name] = f
    created = updated = 0
    errors = []
    from .db import db
    with db.atomic():
        for n, row in enumerate(rows, start=2):
            values = {}
            for h, v in row.items():
                f = by_header.get(h)
                if not f or f.readonly:
                    continue
                if f.type == "select":
                    inv = {lbl: key for key, lbl in (f.choices or {}).items()}
                    v = inv.get(v, v) if v else None
                    values[f.name] = v
                elif f.type == "fk":
                    if not v:
                        values[f.name] = None
                        continue
                    rel = f.model
                    label_field = "title" if hasattr(rel, "title") and not hasattr(rel, "name") else "name"
                    obj = rel.get_or_none(getattr(rel, label_field) == v) if hasattr(rel, label_field) else None
                    if obj is None and v.isdigit():
                        obj = rel.get_or_none(rel.id == int(v))
                    if vendor and obj is not None and obj.id not in {k for k, _ in fk_choices(f, vendor)}:
                        obj = None  # 保守ベンダーは他社の記録を参照できない
                    elif obj is None and rel in AUTO_CREATE_FK and not vendor:
                        obj = rel.create(name=v)
                    if obj is None:
                        errors.append(f"{n}行目: 「{f.label}」の {v} が見つかりません")
                        continue
                    values[f.name] = obj.id
                else:
                    values[f.name] = f.parse(v)
            existing_obj = None
            if res.key_field and values.get(res.key_field):
                eq = res.model.select().where(getattr(res.model, res.key_field) == values[res.key_field])
                if vendor and res.vendor_field:
                    eq = eq.where(getattr(res.model, res.vendor_field) == vendor)
                existing_obj = eq.first()
            missing = [f.label for f in res.fields if f.required and not values.get(f.name)
                       and not res.defaults.get(f.name) and not (vendor and f.name == res.vendor_field)
                       and not (existing_obj and f.name not in values)]
            if missing:
                errors.append(f"{n}行目: 必須項目が空です（{', '.join(missing)}）")
                continue
            obj = existing_obj
            if obj is None:
                obj = res.model(**{k: v for k, v in res.defaults.items()})
                is_new = True
            else:
                is_new = False
            extra = dict(getattr(obj, "extra", None) or {})
            for f in res.fields:
                if f.name not in values:
                    continue
                if f.extra:
                    extra[f.name] = values[f.name]
                elif f.type == "fk":
                    setattr(obj, f.name, values[f.name])
                else:
                    setattr(obj, f.name, values[f.name])
            if hasattr(obj, "extra"):
                obj.extra = extra
            if hasattr(obj, "updated_at"):
                obj.updated_at = dt.datetime.now().replace(microsecond=0)
            if vendor and res.vendor_field:
                setattr(obj, res.vendor_field, vendor)
            obj.save()
            created += is_new
            updated += not is_new
    return created, updated, errors
