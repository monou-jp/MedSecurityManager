# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""データモデル。

方針:
- 患者個人情報は一切持たない（職員・アカウント・機器・記録のみ）。
- 主要な台帳（資産・ベンダー・システム）は extra(JSON) を持ち、custom/fields.json で
  コード改修なしに項目を追加できる。
"""
import datetime as dt
import json

from peewee import (BooleanField, CharField, DateField, DateTimeField, ForeignKeyField,
                    IntegerField, Model, TextField)

from .db import db


def now():
    return dt.datetime.now().replace(microsecond=0)


class JSONField(TextField):
    def db_value(self, value):
        return json.dumps(value or {}, ensure_ascii=False)

    def python_value(self, value):
        if not value:
            return {}
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return {}


class BaseModel(Model):
    class Meta:
        database = db

    def __str__(self):
        for attr in ("name", "title", "display_name", "account_id", "code"):
            if hasattr(self, attr) and getattr(self, attr):
                return str(getattr(self, attr))
        return f"#{self.id}"


# ---------------------------------------------------------------- 選択肢
ROLES = {
    "admin": "システム管理者",
    "manager": "情報システム担当",
    "executive": "経営層（閲覧）",
    "staff": "一般職員（閲覧）",
    "vendor": "保守ベンダー",
}
STAFF_STATUS = {"active": "在籍", "leave": "休職", "retired": "退職"}
ASSET_TYPES = {
    "server": "サーバ", "terminal": "端末（PC）", "network": "ネットワーク機器",
    "medical": "医療機器（NW接続）", "mobile": "スマホ・タブレット", "printer": "プリンタ・複合機",
    "storage": "ストレージ・NAS", "other": "その他",
}
ASSET_STATUS = {"active": "稼働", "stopped": "停止", "spare": "予備", "disposed": "廃棄"}
TASK_STATUS = {"todo": "未着手", "doing": "対応中", "hold": "保留", "done": "完了"}
PRIORITY = {"high": "高", "mid": "中", "low": "低"}
ANSWERS = {"": "未回答", "yes": "はい", "no": "いいえ", "na": "対象外"}
CONTACT_CATEGORIES = {
    "internal": "院内", "vendor": "ベンダー・事業者", "security": "セキュリティ専門家",
    "police": "警察", "gov": "行政（厚労省・保健所等）", "other": "その他",
}
PROCEDURE_CATEGORIES = {
    "initial": "初動対応", "paper": "紙運用への切替", "recovery": "復旧・再開", "other": "その他",
}
FINDING_KINDS = {
    "retired": "退職者のアカウント残存",
    "leave": "休職者のアカウント有効",
    "transferred": "異動者（権限見直し要）",
    "inactive": "長期未使用",
    "shared": "共有ID・汎用ID",
    "admin": "管理者権限",
    "unmatched": "職員名簿と不一致",
    "disabled_ok": "無効化済み（参考）",
}
VULN_STATUS = {"new": "未確認", "na": "影響なし", "doing": "対応中", "done": "対応済"}
DOC_CATEGORIES = {
    "rule": "運用管理規程等", "bcp": "BCP", "contact": "連絡体制図", "ledger": "台帳",
    "procedure": "手順書", "contract": "契約書・確認表", "other": "その他",
}


# ---------------------------------------------------------------- 基本マスタ
class Setting(BaseModel):
    key = CharField(unique=True)
    value = TextField(default="")


class Department(BaseModel):
    name = CharField(unique=True)
    sort = IntegerField(default=0)

    class Meta:
        order_by = ("sort", "id")


class Staff(BaseModel):
    code = CharField(null=True, index=True)            # 職員番号
    name = CharField()
    kana = CharField(null=True)
    department = ForeignKeyField(Department, null=True, backref="staff", on_delete="SET NULL")
    job_title = CharField(null=True)                   # 職種
    status = CharField(default="active")
    hired_on = DateField(null=True)
    retired_on = DateField(null=True)
    transferred_on = DateField(null=True)              # 直近の異動日
    note = TextField(null=True)


class Vendor(BaseModel):
    name = CharField()
    contact_person = CharField(null=True)
    phone = CharField(null=True)
    emergency_phone = CharField(null=True)
    email = CharField(null=True)
    address = CharField(null=True)
    contract_summary = TextField(null=True)            # 保守契約の範囲
    contract_until = DateField(null=True)
    has_manager = BooleanField(default=False)          # 事業者内に管理責任者を設置
    checklist_collected_on = DateField(null=True)      # 事業者確認用チェックリスト回収日
    note = TextField(null=True)
    extra = JSONField(default=dict)


class User(BaseModel):
    username = CharField(unique=True)
    display_name = CharField()
    password_hash = CharField()
    role = CharField(default="staff")
    staff = ForeignKeyField(Staff, null=True, on_delete="SET NULL")
    vendor = ForeignKeyField(Vendor, null=True, on_delete="SET NULL")
    is_active = BooleanField(default=True)
    totp_secret = CharField(null=True)
    totp_enabled = BooleanField(default=False)
    totp_last_counter = IntegerField(null=True)        # 使用済みTOTPの時刻カウンタ（再利用防止）
    session_nonce = CharField(null=True)               # 変更すると発行済みセッションがすべて無効になる
    failed_count = IntegerField(default=0)
    locked_until = DateTimeField(null=True)
    last_login_at = DateTimeField(null=True)
    password_changed_at = DateTimeField(null=True)
    must_change_password = BooleanField(default=False)
    created_at = DateTimeField(default=now)

    @property
    def role_label(self):
        return ROLES.get(self.role, self.role)


class AuditLog(BaseModel):
    """操作ログ。hash は直前レコードの hash を含めて計算するハッシュチェーン（改ざん検知用）。"""
    at = DateTimeField(default=now, index=True)
    user_id = IntegerField(null=True)
    username = CharField(null=True)
    action = CharField()                               # create/update/delete/login/export/...
    target_type = CharField(null=True)
    target_id = CharField(null=True)
    summary = TextField(null=True)
    detail = JSONField(default=dict)
    ip = CharField(null=True)
    prev_hash = CharField(null=True)
    hash = CharField(null=True)


class NetworkZone(BaseModel):
    name = CharField(unique=True)                      # 電子カルテ系 / インターネット系 / 医療機器系...
    description = TextField(null=True)
    internet = BooleanField(default=False)             # インターネット接続有無
    sort = IntegerField(default=0)


class System(BaseModel):
    """医療情報システム（電子カルテ・レセコン・PACS等）。アカウント棚卸し・バックアップの単位。"""
    name = CharField()
    category = CharField(null=True)
    vendor = ForeignKeyField(Vendor, null=True, backref="systems", on_delete="SET NULL")
    network_zone = ForeignKeyField(NetworkZone, null=True, on_delete="SET NULL")
    app_2fa = CharField(null=True)                     # アプリログイン二要素認証の状況
    review_interval_days = IntegerField(default=180)   # アカウント棚卸し周期
    description = TextField(null=True)
    extra = JSONField(default=dict)


class Asset(BaseModel):
    mgmt_no = CharField(null=True, index=True)
    asset_type = CharField(default="terminal")
    name = CharField()
    maker = CharField(null=True)
    model = CharField(null=True)
    os = CharField(null=True)
    os_version = CharField(null=True)
    firmware = CharField(null=True)
    software = TextField(null=True)                    # 主要ソフトとバージョン
    ip_address = CharField(null=True)
    mac_address = CharField(null=True)
    hostname = CharField(null=True)
    location = CharField(null=True)
    department = ForeignKeyField(Department, null=True, on_delete="SET NULL")
    user_name = CharField(null=True)                   # 利用者
    system = ForeignKeyField(System, null=True, backref="assets", on_delete="SET NULL")
    vendor = ForeignKeyField(Vendor, null=True, backref="assets", on_delete="SET NULL")
    network_zone = ForeignKeyField(NetworkZone, null=True, backref="assets", on_delete="SET NULL")
    eos_date = DateField(null=True)                    # サポート終了日
    purchased_on = DateField(null=True)
    status = CharField(default="active")
    is_medical_device = BooleanField(default=False)
    remote_maintenance = BooleanField(default=False)
    two_factor = CharField(null=True)                  # OSログイン二要素認証の状況
    usb_restricted = BooleanField(default=False)
    last_patched_on = DateField(null=True)
    note = TextField(null=True)
    extra = JSONField(default=dict)
    updated_at = DateTimeField(default=now)


class MdsSds(BaseModel):
    vendor = ForeignKeyField(Vendor, backref="mds_sds", on_delete="CASCADE")
    system = ForeignKeyField(System, null=True, on_delete="SET NULL")
    doc_type = CharField(default="MDS/SDS")
    product = CharField(null=True)
    version = CharField(null=True)
    received_on = DateField(null=True)
    review_due = DateField(null=True)                  # 次回見直し（更新依頼）期限
    note = TextField(null=True)


class RemoteConnection(BaseModel):
    vendor = ForeignKeyField(Vendor, backref="connections", on_delete="CASCADE")
    system = ForeignKeyField(System, null=True, on_delete="SET NULL")
    asset = ForeignKeyField(Asset, null=True, on_delete="SET NULL")   # VPN機器等
    method = CharField(default="VPN")
    device_name = CharField(null=True)
    device_firmware = CharField(null=True)
    line = CharField(null=True)                        # 回線種別
    source_restricted = BooleanField(default=False)    # 接続元制限
    always_on = BooleanField(default=False)            # 常時接続
    approval_required = BooleanField(default=True)     # 接続時の事前承認
    last_reviewed_on = DateField(null=True)
    note = TextField(null=True)

    def __str__(self):
        return f"{self.vendor.name} {self.device_name or self.method}"


class RemoteWorkLog(BaseModel):
    vendor = ForeignKeyField(Vendor, backref="work_logs", on_delete="CASCADE")
    connection = ForeignKeyField(RemoteConnection, null=True, on_delete="SET NULL")
    started_at = DateTimeField()
    ended_at = DateTimeField(null=True)
    worker = CharField()
    purpose = TextField()
    target = CharField(null=True)
    approved_by = CharField(null=True)
    result = TextField(null=True)
    entered_by = ForeignKeyField(User, null=True, on_delete="SET NULL")


# ---------------------------------------------------------------- チェックリスト
class ChecklistTemplate(BaseModel):
    code = CharField(unique=True)                      # 例: R8-facility
    title = CharField()
    kind = CharField(default="facility")               # facility / vendor
    edition = CharField()                              # 例: 令和8年度版
    source = TextField(null=True)
    guideline = CharField(null=True)
    is_active = BooleanField(default=True)
    note = TextField(null=True)


class ChecklistItem(BaseModel):
    template = ForeignKeyField(ChecklistTemplate, backref="items", on_delete="CASCADE")
    code = CharField()                                 # 例: 2-⑥
    section_no = IntegerField()
    section = CharField()
    scope = CharField(null=True)                       # 医療情報システム全般/端末/サーバ/ネットワーク機器
    text = TextField()
    help = TextField(null=True)
    guideline_refs = TextField(null=True)
    onsite_check = BooleanField(default=False)         # 立入検査で現物確認
    allow_na = BooleanField(default=False)
    links = JSONField(default=dict)                    # 関連機能（資産台帳等）へのリンク
    sort = IntegerField(default=0)


class ChecklistRound(BaseModel):
    template = ForeignKeyField(ChecklistTemplate, backref="rounds", on_delete="CASCADE")
    fiscal_year = IntegerField()
    round_no = IntegerField(default=1)
    vendor = ForeignKeyField(Vendor, null=True, backref="checklist_rounds", on_delete="SET NULL")
    checker = CharField(null=True)
    started_on = DateField(null=True)
    completed_on = DateField(null=True)
    status = CharField(default="draft")                # draft / done
    note = TextField(null=True)


class ChecklistAnswer(BaseModel):
    round = ForeignKeyField(ChecklistRound, backref="answers", on_delete="CASCADE")
    item = ForeignKeyField(ChecklistItem, on_delete="CASCADE")
    answer = CharField(default="")
    checked_on = DateField(null=True)
    target_on = DateField(null=True)
    note = TextField(null=True)
    updated_by = CharField(null=True)
    updated_at = DateTimeField(default=now)


class Attachment(BaseModel):
    owner_type = CharField(index=True)
    owner_id = IntegerField(index=True)
    original_name = CharField()
    stored_name = CharField()
    content_type = CharField(null=True)
    size = IntegerField(default=0)
    sha256 = CharField(null=True)
    note = CharField(null=True)
    uploaded_by = CharField(null=True)
    uploaded_at = DateTimeField(default=now)


class Task(BaseModel):
    title = CharField()
    description = TextField(null=True)
    source_type = CharField(default="manual")          # checklist/asset/account/backup/vuln/drill/manual
    source_id = IntegerField(null=True)
    checklist_code = CharField(null=True)
    assignee = CharField(null=True)
    due_on = DateField(null=True)
    status = CharField(default="todo")
    progress = IntegerField(default=0)
    priority = CharField(default="mid")
    completed_on = DateField(null=True)
    created_by = CharField(null=True)
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)


# ---------------------------------------------------------------- アカウント棚卸し
class AccountImport(BaseModel):
    system = ForeignKeyField(System, backref="account_imports", on_delete="CASCADE")
    imported_at = DateTimeField(default=now)
    imported_by = CharField(null=True)
    filename = CharField(null=True)
    row_count = IntegerField(default=0)
    profile = CharField(null=True)


class Account(BaseModel):
    system = ForeignKeyField(System, backref="accounts", on_delete="CASCADE")
    batch = ForeignKeyField(AccountImport, backref="accounts", on_delete="CASCADE")
    account_id = CharField()
    display_name = CharField(null=True)
    staff_code = CharField(null=True)
    department_text = CharField(null=True)
    is_admin = BooleanField(default=False)
    is_enabled = BooleanField(default=True)
    is_shared = BooleanField(default=False)
    last_login_on = DateField(null=True)
    staff = ForeignKeyField(Staff, null=True, on_delete="SET NULL")
    match_method = CharField(null=True)


class AccountReview(BaseModel):
    system = ForeignKeyField(System, backref="reviews", on_delete="CASCADE")
    batch = ForeignKeyField(AccountImport, null=True, on_delete="SET NULL")
    reviewed_on = DateField()
    reviewer = CharField()
    status = CharField(default="open")                 # open / closed
    summary = TextField(null=True)
    corrective_action = TextField(null=True)
    inactive_days = IntegerField(default=90)
    created_at = DateTimeField(default=now)


class AccountFinding(BaseModel):
    review = ForeignKeyField(AccountReview, backref="findings", on_delete="CASCADE")
    account = ForeignKeyField(Account, null=True, on_delete="SET NULL")
    account_label = CharField(null=True)               # 取込データ削除後も読めるように保持
    kind = CharField()
    detail = TextField(null=True)
    resolution = CharField(default="")                 # '' / fixed / accepted
    resolution_note = TextField(null=True)
    resolved_on = DateField(null=True)


# ---------------------------------------------------------------- バックアップ
class BackupTarget(BaseModel):
    name = CharField()
    system = ForeignKeyField(System, null=True, backref="backups", on_delete="SET NULL")
    method = CharField(null=True)                      # 方式（NAS/テープ/クラウド/外付けHDD…）
    generations = IntegerField(default=3)
    offline = BooleanField(default=False)              # オフライン（書込不可）保管あり
    immutable = BooleanField(default=False)            # イミュータブル（改ざん不可）
    storage_location = CharField(null=True)
    frequency = CharField(null=True)                   # 日次・週次など
    check_interval_days = IntegerField(default=30)
    restore_test_interval_days = IntegerField(default=365)
    rto_hours = IntegerField(null=True)
    rpo_hours = IntegerField(null=True)
    note = TextField(null=True)


class BackupCheck(BaseModel):
    target = ForeignKeyField(BackupTarget, backref="checks", on_delete="CASCADE")
    checked_on = DateField()
    checker = CharField()
    result = CharField(default="ok")                   # ok / ng
    generations_ok = BooleanField(default=True)
    offline_ok = BooleanField(default=True)
    is_restore_test = BooleanField(default=False)
    restore_result = CharField(null=True)
    restore_minutes = IntegerField(null=True)
    note = TextField(null=True)


# ---------------------------------------------------------------- BCP
class Contact(BaseModel):
    category = CharField(default="internal")
    organization = CharField(null=True)
    role = CharField(null=True)
    name = CharField(null=True)
    phone = CharField(null=True)
    phone2 = CharField(null=True)
    email = CharField(null=True)
    hours = CharField(null=True)                       # 対応時間帯
    note = TextField(null=True)
    sort = IntegerField(default=0)


class Procedure(BaseModel):
    category = CharField(default="initial")
    title = CharField()
    body = TextField()                                 # 1行1手順（先頭 "- " でチェック項目）
    owner = CharField(null=True)
    sort = IntegerField(default=0)
    updated_at = DateTimeField(default=now)


class Drill(BaseModel):
    held_on = DateField()
    title = CharField()
    scenario = TextField(null=True)
    participants = TextField(null=True)
    duration_minutes = IntegerField(null=True)
    findings = TextField(null=True)
    improvements = TextField(null=True)


class RegDocument(BaseModel):
    """規程・BCP・連絡体制図などの文書台帳（立入検査で現物確認されるもの）。"""
    title = CharField()
    category = CharField(default="rule")
    version = CharField(null=True)
    established_on = DateField(null=True)
    revised_on = DateField(null=True)
    review_due = DateField(null=True)
    owner = CharField(null=True)
    checklist_codes = CharField(null=True)             # 関連チェック項目 例: 4-①,3-③
    note = TextField(null=True)


# ---------------------------------------------------------------- 脆弱性・研修
class Vulnerability(BaseModel):
    vuln_id = CharField(index=True)                    # JVNDB-xxxx / CVE-xxxx
    title = TextField()
    product = TextField(null=True)
    vendor_name = CharField(null=True)
    cvss = CharField(null=True)
    severity = CharField(null=True)
    published_on = DateField(null=True)
    url = CharField(null=True)
    description = TextField(null=True)
    source = CharField(null=True)
    imported_at = DateTimeField(default=now)

    def __str__(self):
        return f"{self.vuln_id} {self.title[:40]}"


class VulnMatch(BaseModel):
    vuln = ForeignKeyField(Vulnerability, backref="matches", on_delete="CASCADE")
    asset = ForeignKeyField(Asset, backref="vuln_matches", on_delete="CASCADE")
    matched_by = CharField(null=True)
    status = CharField(default="new")
    note = TextField(null=True)
    updated_at = DateTimeField(default=now)


class Training(BaseModel):
    held_on = DateField()
    title = CharField()
    category = CharField(null=True)                    # 全職員向け / 管理者向け / 新人
    target = CharField(null=True)
    attendees = IntegerField(null=True)
    target_count = IntegerField(null=True)
    instructor = CharField(null=True)
    external_ref = CharField(null=True)                # MedTraining Manager 側ID等
    note = TextField(null=True)


ALL_MODELS = [
    Setting, Department, Staff, Vendor, User, AuditLog, NetworkZone, System, Asset, MdsSds,
    RemoteConnection, RemoteWorkLog, ChecklistTemplate, ChecklistItem, ChecklistRound,
    ChecklistAnswer, Attachment, Task, AccountImport, Account, AccountReview, AccountFinding,
    BackupTarget, BackupCheck, Contact, Procedure, Drill, RegDocument, Vulnerability, VulnMatch,
    Training,
]


def create_tables():
    db.create_tables(ALL_MODELS, safe=True)
    migrate_add_columns()


def migrate_add_columns():
    """既存DBに不足している列を追加する（バージョンアップ時の簡易マイグレーション）。

    追加された列はすべて NULL 許容または既定値付きで定義すること。列の削除・型変更は行わない。
    """
    from playhouse.migrate import PostgresqlMigrator, SqliteMigrator, migrate
    from peewee import PostgresqlDatabase, SqliteDatabase
    real = db.obj
    if isinstance(real, SqliteDatabase):
        migrator = SqliteMigrator(real)
    elif isinstance(real, PostgresqlDatabase):
        migrator = PostgresqlMigrator(real)
    else:
        return
    ops = []
    for model in ALL_MODELS:
        table = model._meta.table_name
        existing = {c.name for c in db.get_columns(table)}
        for field in model._meta.sorted_fields:
            if field.column_name not in existing:
                ops.append(migrator.add_column(table, field.column_name, field))
    if ops:
        with db.atomic():
            migrate(*ops)


def get_setting(key, default=""):
    s = Setting.get_or_none(Setting.key == key)
    return s.value if s else default


def set_setting(key, value):
    s, _ = Setting.get_or_create(key=key, defaults={"value": ""})
    s.value = "" if value is None else str(value)
    s.save()
