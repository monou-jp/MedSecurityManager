# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""デモデータ投入と定期リセット（公開デモサイト用）。

すべて架空のデータです。実在の施設・事業者・人物とは関係ありません。
"""
import datetime as dt
import os
import random
import shutil
import time

from . import accounts, audit, checklist, config, seeds, util
from .db import db
from .models import (ALL_MODELS, Asset, BackupCheck, BackupTarget, Department, Drill, MdsSds,
                     NetworkZone, RegDocument, RemoteConnection, RemoteWorkLog, Staff, System, Task, Training,
                     User, Vendor, Vulnerability, create_tables, get_setting, set_setting)
from .security import hash_password

DEMO_USERS = [
    ("admin", "木下 健", "admin", "demo-admin-2026"),
    ("joho", "情報システム担当（デモ）", "manager", "demo-joho-2026"),
    ("incho", "松本 隆", "executive", "demo-incho-2026"),
    ("shokuin", "佐藤 美咲", "staff", "demo-staff-2026"),
    ("yamaguchi", "山口 由美", "staff", "demo-yamaguchi-2026"),
    ("hasegawa", "長谷川 恵子", "manager", "demo-hasegawa-2026"),
    ("nakamura", "中村 博之", "manager", "demo-nakamura-2026"),
    ("vendor", "さくらメディカル保守（デモ）", "vendor", "demo-vendor-2026"),
]

# ログイン画面に表示するデモアカウント（DEMO_USERS のうち代表的なロール）
_DEMO_CARDS = [
    ("admin", "システム管理者（ユーザー・設定・項目マスタ）", "#3b5266"),
    ("joho", "情報システム担当（台帳・棚卸し・チェックリスト回答）", "#2b4c7e"),
    ("incho", "院長・経営層（ダッシュボード・1枚サマリーの閲覧）", "#569e3d"),
    ("shokuin", "一般職員（チェックリスト・BCP・規程の閲覧）", "#683b8c"),
    ("vendor", "保守ベンダー（自社分の作業記録・事業者確認用）", "#2a8f85"),
]
_USERS = {u: (name, pw) for u, name, _, pw in DEMO_USERS}
DEMO_ACCOUNTS = [
    {"username": u, "password": _USERS[u][1], "name": _USERS[u][0], "desc": desc,
     "initial": _USERS[u][0][:1], "color": color}
    for u, desc, color in _DEMO_CARDS
]

LAST = ["佐藤", "鈴木", "高橋", "田中", "伊藤", "渡辺", "山本", "中村", "小林", "加藤", "吉田", "山田", "佐々木",
        "山口", "松本", "井上", "木村", "林", "斎藤", "清水"]
FIRST = ["花子", "太郎", "美咲", "健太", "陽子", "誠", "由美", "翔", "恵", "大輔", "真理", "拓也", "彩", "修", "優子"]


def seed(today=None):
    rnd = random.Random(20261001)
    today = today or util.today()
    fy = util.fiscal_year(today)
    d = lambda days: today + dt.timedelta(days=days)  # noqa: E731

    set_setting("facility_name", "デモ記念病院（架空）")
    set_setting("facility_type", "病院（120床）")
    set_setting("security_manager", "副院長 デモ 一郎")
    set_setting("setup_done", "1")
    set_setting("setup_step", "5")
    seeds.seed_departments()
    seeds.seed_zones()
    seeds.seed_bcp()
    from .models import Contact
    demo_phones = {"医療情報システム安全管理責任者": ("副院長 デモ 一郎", "内線 101", "090-0000-1101"),
                   "院長・理事長（経営層）": ("院長 デモ 太郎", "内線 100", "090-0000-1100"),
                   "情報システム担当（企画管理者）": ("情報システム室 デモ 花子", "内線 230", "PHS 7230"),
                   "事務長": ("事務長 デモ 次郎", "内線 110", "090-0000-1110")}
    for c in Contact.select():
        if c.role in demo_phones:
            c.name, c.phone, c.phone2 = demo_phones[c.role]
            c.save()
        elif c.organization == "電子カルテ保守事業者":
            c.organization, c.phone, c.phone2 = "さくらメディカルシステム（架空）", "0120-000-001", "夜間 090-0000-0001"
            c.save()
        elif c.organization == "ネットワーク保守事業者":
            c.organization, c.phone = "丹波ネットワークサービス（架空）", "0795-00-0002"
            c.save()
    depts = list(Department.select())
    z = {n.name: n for n in NetworkZone.select()}

    v1 = Vendor.create(name="さくらメディカルシステム株式会社（架空）", contact_person="保守窓口", phone="0120-000-001",
                       emergency_phone="090-0000-0001", email="support@example.jp",
                       contract_summary="電子カルテ・サーバ・端末OSのパッチ適用、バックアップ監視",
                       contract_until=d(240), has_manager=True)
    v2 = Vendor.create(name="丹波ネットワークサービス（架空）", contact_person="技術部", phone="0795-00-0002",
                       contract_summary="院内LAN・VPN装置・UTMの保守", contract_until=d(45), has_manager=True)
    v3 = Vendor.create(name="ひかり医療画像株式会社（架空）", contact_person="サービス課", phone="06-0000-0003",
                       contract_summary="PACS・モダリティ連携", contract_until=d(400))
    v4 = Vendor.create(name="レセプトワークス（架空）", phone="078-000-0004", contract_summary="レセコン保守（リモート）")

    sys_emr = System.create(name="電子カルテ", category="電子カルテ", vendor=v1, network_zone=z["電子カルテ系"],
                            app_2fa="ICカード＋パスワード（令和9年度更改時に全端末対応予定）", review_interval_days=180)
    sys_rece = System.create(name="レセコン", category="医事会計", vendor=v4, network_zone=z["電子カルテ系"],
                             app_2fa="未実装（次回更改時予定）", review_interval_days=180)
    sys_pacs = System.create(name="PACS", category="画像管理", vendor=v3, network_zone=z["医療機器系"],
                             review_interval_days=365)
    System.create(name="Windowsドメイン（AD）", category="認証基盤", vendor=v1, network_zone=z["電子カルテ系"],
                           review_interval_days=180)

    # 職員
    staff = []
    for i in range(36):
        name = f"{LAST[i % len(LAST)]} {FIRST[(i * 7) % len(FIRST)]}"
        dept = depts[i % len(depts)]
        status = "active"
        retired_on = transferred_on = None
        if i in (3, 17, 29):
            status, retired_on = "retired", d(-rnd.randint(20, 200))
        if i == 11:
            status = "leave"
        if i in (5, 22):
            transferred_on = d(-rnd.randint(10, 60))
        staff.append(Staff.create(code=str(1001 + i), name=name, department=dept,
                                  job_title=["医師", "看護師", "薬剤師", "臨床検査技師", "事務"][i % 5], status=status,
                                  retired_on=retired_on, transferred_on=transferred_on, hired_on=d(-365 * (1 + i % 9))))

    # IT資産
    def asset(**kw):
        kw.setdefault("status", "active")
        return Asset.create(**kw)

    asset(mgmt_no="S-001", asset_type="server", name="EMR-SV01", maker="架空電機", model="SV-3000",
                 os="Windows Server 2019", os_version="1809", ip_address="10.10.1.11", location="サーバ室",
                 department=depts[-1], system=sys_emr, vendor=v1, network_zone=z["電子カルテ系"], eos_date=dt.date(2029, 1, 9),
                 remote_maintenance=True, two_factor="みなし措置（踏み台端末経由）", last_patched_on=d(-20),
                 software="電子カルテ サーバ 5.2")
    asset(mgmt_no="S-002", asset_type="server", name="RECE-SV01", maker="架空電機", model="SV-2000",
          os="Windows Server 2016", os_version="1607", ip_address="10.10.1.21", location="サーバ室",
          department=depts[1], system=sys_rece, vendor=v4, network_zone=z["電子カルテ系"], eos_date=dt.date(2027, 1, 12),
          remote_maintenance=True, two_factor="未実装", last_patched_on=d(-75))
    asset(mgmt_no="S-003", asset_type="server", name="PACS-SV01", maker="架空イメージング", model="PX-500",
          os="Windows Server 2022", ip_address="10.20.1.10", location="サーバ室", system=sys_pacs, vendor=v3,
          network_zone=z["医療機器系"], eos_date=dt.date(2031, 10, 14), remote_maintenance=True, last_patched_on=d(-40))
    asset(mgmt_no="S-004", asset_type="storage", name="BK-NAS01", maker="架空ストレージ", model="NAS-8",
          firmware="4.2.1", ip_address="10.10.1.50", location="サーバ室", vendor=v1, network_zone=z["電子カルテ系"],
          eos_date=d(150))
    vpn = asset(mgmt_no="N-001", asset_type="network", name="保守用VPN装置", maker="架空ネットワークス", model="VX-100",
                firmware="7.0.12", ip_address="192.0.2.10", location="サーバ室", vendor=v2, network_zone=z["保守接続（DMZ）"],
                eos_date=d(-30), remote_maintenance=True, note="ファーム更新予定（ベンダー調整中）")
    asset(mgmt_no="N-002", asset_type="network", name="コアスイッチ", maker="架空ネットワークス", model="CS-48",
          firmware="12.1", ip_address="10.10.0.1", location="サーバ室", vendor=v2, network_zone=z["電子カルテ系"],
          eos_date=dt.date(2030, 3, 31))
    asset(mgmt_no="N-003", asset_type="network", name="UTM（インターネット境界）", maker="架空ネットワークス", model="UT-60",
          firmware="7.2.8", location="サーバ室", vendor=v2, network_zone=z["インターネット系"], eos_date=dt.date(2028, 6, 30))
    asset(mgmt_no="N-004", asset_type="network", name="オン資用ルータ", maker="架空通信", model="RT-10",
          location="医事課", network_zone=z["オンライン資格確認"], vendor=v4)
    for i in range(14):
        win10 = i in (2, 9)
        asset(mgmt_no=f"T-{101 + i:03d}", asset_type="terminal", name=f"EMR-PC{101 + i}", maker="架空PC",
              model="DT-7" if i % 2 else "NB-5", os="Windows 10 Enterprise" if win10 else "Windows 11 Enterprise",
              os_version="22H2" if win10 else "24H2", ip_address=f"10.10.2.{101 + i}",
              location=f"{depts[i % len(depts)].name}", department=depts[i % len(depts)], system=sys_emr, vendor=v1,
              network_zone=z["電子カルテ系"], eos_date=dt.date(2025, 10, 14) if win10 else d(400),
              usb_restricted=i % 5 != 0, two_factor="ICカード" if i % 3 else "パスワードのみ",
              last_patched_on=d(-rnd.randint(5, 50)), software="電子カルテ クライアント 5.2",
              note="LTSC化または更新を検討" if win10 else None)
    asset(mgmt_no="M-001", asset_type="medical", name="CT装置", maker="架空メディカル", model="CT-128",
          os="Windows 10 IoT Enterprise LTSC 2019", location="放射線部", department=depts[6], system=sys_pacs, vendor=v3,
          network_zone=z["医療機器系"], is_medical_device=True, remote_maintenance=True, eos_date=dt.date(2029, 1, 9))
    asset(mgmt_no="M-002", asset_type="medical", name="生体情報モニタ（中央）", maker="架空メディカル", model="CM-20",
          location="看護部 3階病棟", department=depts[3], network_zone=z["医療機器系"], is_medical_device=True)
    asset(mgmt_no="P-001", asset_type="printer", name="複合機（医事）", maker="架空事務機", model="MFP-45",
          firmware="3.10", location="医事課", network_zone=z["インターネット系"])

    # 外部接続
    c1 = RemoteConnection.create(vendor=v1, system=sys_emr, asset=vpn, method="IPsec-VPN", device_name="保守用VPN装置 VX-100",
                                 device_firmware="7.0.12", line="光回線（固定IP）", source_restricted=True,
                                 always_on=False, approval_required=True, last_reviewed_on=d(-100))
    RemoteConnection.create(vendor=v4, system=sys_rece, method="クラウド型リモート", device_name="リモート保守ソフト",
                            line="インターネット", source_restricted=False, always_on=True, approval_required=False,
                            note="常時接続・接続元制限なし。見直しをベンダーに依頼中")
    RemoteConnection.create(vendor=v3, system=sys_pacs, method="SSL-VPN", device_name="PACS保守ルータ",
                            source_restricted=True, approval_required=True, last_reviewed_on=d(-400))
    for i in range(6):
        st = dt.datetime.combine(d(-i * 9 - 2), dt.time(14, 0))
        RemoteWorkLog.create(vendor=v1, connection=c1, started_at=st, ended_at=st + dt.timedelta(minutes=45),
                             worker="保守担当 架空", purpose=["月例パッチ適用", "ログ確認", "障害調査", "バックアップ監視設定変更"][i % 4],
                             target="EMR-SV01", approved_by="情報システム担当", result="完了")
    MdsSds.create(vendor=v1, system=sys_emr, product="電子カルテ 5.x", version="2025年版", received_on=d(-300),
                  review_due=d(65))
    MdsSds.create(vendor=v3, system=sys_pacs, product="PACS PX", version="2023年版", received_on=d(-900),
                  review_due=d(-170))

    # バックアップ
    b1 = BackupTarget.create(name="電子カルテDB", system=sys_emr, method="NAS（日次）＋LTOテープ（週次・オフライン）",
                             frequency="日次", generations=7, offline=True, storage_location="サーバ室／事務長室金庫",
                             check_interval_days=7, restore_test_interval_days=180, rpo_hours=24, rto_hours=48)
    b2 = BackupTarget.create(name="レセコンDB", system=sys_rece, method="外付けHDD", frequency="日次", generations=2,
                             offline=False, storage_location="医事課", check_interval_days=30)
    b3 = BackupTarget.create(name="PACS画像", system=sys_pacs, method="ストレージ冗長化＋外部保管サービス", frequency="随時",
                             generations=3, offline=True, immutable=True, check_interval_days=30, restore_test_interval_days=365)
    b4 = BackupTarget.create(name="ファイルサーバ（共有フォルダ）", method="NAS スナップショット", generations=14,
                             offline=False, check_interval_days=30)
    for i in range(10):
        BackupCheck.create(target=b1, checked_on=d(-i * 7 - 1), checker="情報システム担当", result="ok",
                           is_restore_test=(i == 6), restore_result="テスト環境に復元し起動を確認" if i == 6 else None,
                           restore_minutes=95 if i == 6 else None)
    BackupCheck.create(target=b2, checked_on=d(-45), checker="医事課", result="ok", offline_ok=False)
    BackupCheck.create(target=b3, checked_on=d(-12), checker="情報システム担当", result="ok")
    BackupCheck.create(target=b4, checked_on=d(-3), checker="情報システム担当", result="ng", note="スナップショット容量不足の警告")

    # 文書・訓練・研修
    RegDocument.create(title="医療情報システム運用管理規程", category="rule", version="第3版", established_on=d(-1500),
                       revised_on=d(-340), review_due=d(25), owner="情報システム室", checklist_codes="4-①")
    RegDocument.create(title="サイバー攻撃を想定した事業継続計画（BCP）", category="bcp", version="第1版", established_on=d(-200),
                       review_due=d(165), owner="事務部", checklist_codes="3-③")
    RegDocument.create(title="インシデント発生時の連絡体制図", category="contact", version="2026.04", revised_on=d(-150),
                       review_due=d(215), checklist_codes="3-①")
    RegDocument.create(title="医療情報システムの契約における当事者間の役割分担に関する確認表", category="contract",
                       checklist_codes="2-⑥")
    Drill.create(held_on=d(-290), title="ランサムウェア感染想定の机上訓練", scenario="電子カルテ停止、紙運用へ切替",
                 participants="経営層・各部署長・情報システム室・保守ベンダー", duration_minutes=90,
                 findings="夜間の連絡先が古かった。紙の指示箋が不足。", improvements="連絡体制表を更新、紙様式を各病棟に配備")
    Training.create(held_on=d(-120), title="全職員向け情報セキュリティ研修", category="全職員", attendees=168, target_count=185,
                    instructor="情報システム室")
    Training.create(held_on=d(-30), title="標的型メール訓練", category="標的型メール訓練", attendees=150, target_count=185,
                    note="開封率 8%")

    # チェックリスト（前年度は完了、今年度は回答途中）
    tpl = checklist.active_template("facility")
    if tpl:
        prev = checklist.create_round(tpl, fy - 1, 1, checker="情報システム担当")
        for a in checklist.answers_of(prev):
            a.answer = "no" if a.item.code in ("2-⑦", "2-⑪", "2-⑫", "2-⑬", "3-③", "2-③", "2-⑨") else "yes"
            a.checked_on = dt.date(fy - 1, 9, 30)
            a.target_on = dt.date(fy, 3, 31) if a.answer == "no" else None
            a.save()
        prev.status, prev.completed_on = "done", dt.date(fy - 1, 9, 30)
        prev.save()
        cur = checklist.create_round(tpl, fy, 1, checker="情報システム担当")
        plan = {"2-⑦": "no", "2-⑪": "no", "2-⑫": "no", "2-⑨": "no", "2-⑭": "", "2-⑬": "", "4-①": ""}
        for a in checklist.answers_of(cur):
            a.answer = plan.get(a.item.code, "yes")
            if a.answer:
                a.checked_on = d(-5)
            if a.answer == "no":
                a.target_on = dt.date(fy + 1, 3, 31)
                a.note = {"2-⑦": "端末ログインは8桁運用。二要素認証導入まで13桁へ変更予定",
                          "2-⑪": "令和9年度の電子カルテ更改でICカード認証を全端末に導入予定",
                          "2-⑫": "踏み台端末によるみなし措置を検討中",
                          "2-⑨": "一部端末でUSB制限未設定（資産台帳の『USB等の接続制限』参照）"}.get(a.item.code)
            a.save()
        checklist.make_tasks_for_round(cur, created_by="デモ")
        vt = checklist.active_template("vendor")
        if vt:
            vr = checklist.create_round(vt, fy, 1, vendor=v1, checker="さくらメディカル 品質管理")
            for a in checklist.answers_of(vr):
                a.answer = "yes" if a.item.code not in ("2-⑫",) else "no"
                a.checked_on = d(-20)
                a.target_on = dt.date(fy + 1, 3, 31) if a.answer == "no" else None
                a.save()
    Task.create(title="保守用VPN装置のファームウェア更新（サポート終了対応）", source_type="asset", assignee="丹波ネットワークサービス",
                due_on=d(-3), status="doing", progress=40, priority="high", checklist_code="2-⑥")
    Task.create(title="レセコンのリモート保守を接続元制限付きの方式へ変更", source_type="manual", assignee="情報システム担当",
                due_on=d(30), status="todo", priority="high", checklist_code="2-⑭")
    Task.create(title="Windows 10 端末2台の更新", source_type="asset", assignee="情報システム担当", due_on=d(60),
                status="todo", priority="mid", checklist_code="2-⑥")

    # アカウント棚卸し（電子カルテ）
    lines = ["ユーザーID,氏名,職員番号,部署,権限,状態,最終ログイン"]
    for i, s in enumerate(staff):
        last = d(-rnd.randint(0, 20)) if i not in (8, 25) else d(-200)
        admin = "管理者" if i in (0, 35) else "一般"
        lines.append(f"u{s.code},{s.name},{s.code},{s.department.name},{admin},有効,{last}")
    lines += [f"nurse3f,3階病棟共用,,看護部,一般,有効,{d(-1)}", f"vendor_sakura,さくら保守,,,管理者,有効,{d(-9)}",
              f"test01,テスト用,,,一般,有効,{d(-400)}", f"u9999,退職 済子,9999,事務部,一般,無効,{d(-500)}"]
    batch = accounts.import_accounts(sys_emr, "\n".join(lines), "emr_accounts_demo.csv")
    accounts.reconcile(batch, "情報システム担当", 90, 90)

    # 脆弱性（架空のサンプル）
    Vulnerability.create(vuln_id="JVNDB-DEMO-0001", title="VX-100 シリーズのVPN機能における認証回避の脆弱性（デモ用の架空情報）",
                         product="VX-100", vendor_name="架空ネットワークス", cvss="9.8", severity="緊急", published_on=d(-15),
                         source="デモ")
    Vulnerability.create(vuln_id="JVNDB-DEMO-0002", title="NAS-8 ファームウェアの任意コード実行の脆弱性（デモ用の架空情報）",
                         product="NAS-8", vendor_name="架空ストレージ", cvss="7.5", severity="重要", published_on=d(-40),
                         source="デモ")
    from . import vulns
    vulns.match_all()

    # ユーザー
    for username, name, role, pw in DEMO_USERS:
        User.create(username=username, display_name=name, password_hash=hash_password(pw), role=role,
                    vendor=v1 if role == "vendor" else None, password_changed_at=util.now_dt())
    audit.log("demo_seed", "system", None, "デモデータを投入", user=None)


def reset():
    """全テーブルを作り直してデモデータを投入（添付ファイルも削除）。"""
    db.drop_tables(list(reversed(ALL_MODELS)), safe=True)
    create_tables()
    checklist.ensure_templates()
    if os.path.isdir(config.settings.upload_dir):
        shutil.rmtree(config.settings.upload_dir, ignore_errors=True)
    seed()
    set_setting("demo_last_reset", str(int(time.time())))


def maybe_auto_reset():
    """デモモード時、前回リセットから reset_hours 経過していればリセット（cron 不要の簡易方式）。"""
    hours = config.settings.demo_reset_hours
    if hours <= 0:
        return
    last = util.parse_int(get_setting("demo_last_reset", "0"), 0)
    if time.time() - last < hours * 3600:
        return
    lock = os.path.join(config.settings.data_dir, ".demo_reset.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - os.path.getmtime(lock) > 600:
            os.remove(lock)
        return
    try:
        os.close(fd)
        reset()
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass
