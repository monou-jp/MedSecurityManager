# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王（monou.jp）加藤 真也
"""初期設定ウィザードとデモで使う標準マスタ・ひな形。"""
from .models import Contact, Department, NetworkZone, Procedure

DEFAULT_DEPARTMENTS = ["事務部", "医事課", "診療部", "看護部", "薬剤部", "検査部", "放射線部", "リハビリテーション部",
                       "地域連携室", "情報システム室"]

DEFAULT_ZONES = [
    ("電子カルテ系", False, "電子カルテ・オーダリング・部門システム。インターネット接続不可。"),
    ("医療機器系", False, "モダリティ・生体モニタ等。原則として他区分と分離。"),
    ("インターネット系", True, "メール・Web閲覧・オンライン資格確認以外の業務用。"),
    ("オンライン資格確認", True, "オンライン資格確認・電子処方箋等の閉域接続（IP-VPN／IPsec+IKE）。"),
    ("保守接続（DMZ）", False, "リモート保守用VPN装置・踏み台端末。"),
]

DEFAULT_CONTACTS = [
    ("internal", "院内", "医療情報システム安全管理責任者", "", "", "", "最初の連絡先", 10),
    ("internal", "院内", "院長・理事長（経営層）", "", "", "", "業務継続の判断", 20),
    ("internal", "院内", "情報システム担当（企画管理者）", "", "", "", "", 30),
    ("internal", "院内", "事務長", "", "", "", "外部対応・広報", 40),
    ("vendor", "電子カルテ保守事業者", "保守窓口", "", "", "", "夜間・休日の連絡先も記入", 50),
    ("vendor", "ネットワーク保守事業者", "保守窓口", "", "", "", "", 60),
    ("gov", "厚生労働省 医政局 参事官（医療情報担当）室", "サイバー攻撃・システム障害の報告", "",
     "03-6812-7837", "", "チェックリストマニュアル（令和8年度版）記載の連絡先。最新情報を確認してください。", 70),
    ("police", "都道府県警察 サイバー犯罪相談窓口", "被害相談・届出", "", "", "", "所在地の都道府県警察の番号を記入", 80),
    ("gov", "保健所・都道府県 医務主管課", "報告・相談", "", "", "", "", 90),
    ("security", "セキュリティ事業者（初動対応支援）", "フォレンジック・復旧支援", "", "", "", "契約があれば記入", 100),
]

DEFAULT_PROCEDURES = [
    ("initial", "サイバー攻撃が疑われるときの初動対応", """# まず落ち着いて、次の順に行う
- 異常のある端末のネットワークケーブルを抜く／無線LANを切る（電源は切らない）
- 画面の表示（脅迫文・エラー）をスマホで撮影し、時刻をメモする
- 情報システム担当・安全管理責任者に電話で連絡する（連絡体制表を参照）
- 同じ症状の端末がほかにないか部署内で確認する
# 情報システム担当が行うこと
- 被害範囲の確認（どのシステム・ネットワーク区分か）
- 必要に応じてインターネット接続・VPN装置・保守回線を遮断する
- バックアップ（特にオフライン媒体）を接続しない・保全する
- 保守事業者へ連絡し、ログの保全を依頼する
- 経営層へ報告し、診療継続／制限の判断を仰ぐ
- 厚生労働省・警察・保健所へ連絡する
- 対応経過を時刻とともに記録する""", 10),
    ("paper", "電子カルテ停止時の紙運用への切替", """# 切替の判断
- 復旧見込みが立たない場合、責任者の判断で紙運用へ切り替える
- 院内放送・掲示で全部署に周知する
# 各部署の対応
- 紙カルテ・指示箋・検査伝票・処方箋（予備様式）を配布する
- 受付は紙の受付簿で患者を管理する（後で電子カルテへ入力）
- 直近の処方・アレルギー等は印刷済みの患者サマリー等で確認する
- 検査部・放射線部は手書き依頼で運用し、結果は紙で返却する
- 会計は仮会計とし、後日精算する
# 復旧後
- 紙で記録した内容を電子カルテへ入力し、入力済みを確認する
- 紙記録は保管規程に従って保管する""", 20),
    ("recovery", "復旧・再開の手順", """- 原因の特定と、侵入経路（VPN装置・保守回線等）の遮断・修正を確認する
- 安全が確認されたバックアップから復元する（感染前の世代を選ぶ）
- パスワードを一斉変更する（管理者アカウント・保守アカウントを優先）
- 段階的に端末を接続し、動作とウイルス対策ソフトの検知状況を確認する
- 経営層が再開を判断し、職員へ周知する
- 事後に報告書を作成し、BCP・規程を見直す""", 30),
]


def seed_departments(names=None):
    for i, n in enumerate(names or DEFAULT_DEPARTMENTS):
        n = n.strip()
        if n:
            Department.get_or_create(name=n, defaults={"sort": i * 10})


def seed_zones():
    for i, (n, inet, desc) in enumerate(DEFAULT_ZONES):
        NetworkZone.get_or_create(name=n, defaults={"internet": inet, "description": desc, "sort": i * 10})


def seed_bcp():
    if not Contact.select().exists():
        for cat, org, role, name, phone, phone2, note, sort in DEFAULT_CONTACTS:
            Contact.create(category=cat, organization=org, role=role, name=name, phone=phone, phone2=phone2,
                           note=note, sort=sort)
    if not Procedure.select().exists():
        for cat, title, body, sort in DEFAULT_PROCEDURES:
            Procedure.create(category=cat, title=title, body=body, sort=sort)
