# カスタマイズガイド

施設ごとの調整は `custom/` フォルダに置きます。本体を更新しても上書きされません。
多くの変更は**コード改修なし**でできます。業務固有の帳票や他システム連携が必要な場合はプラグインで拡張します。

## 1. 台帳に項目を追加する（custom/fields.json）

```json
{
  "assets": [
    {"name": "lease_end", "label": "リース満了日", "type": "date", "list": true},
    {"name": "antivirus", "label": "ウイルス対策ソフト", "type": "select",
     "choices": {"defender": "Microsoft Defender", "other": "その他", "none": "なし"}}
  ]
}
```

- 対象: `assets`（IT資産）、`vendors`（ベンダー）、`systems`（医療情報システム）
- type: `text` / `textarea` / `int` / `date` / `bool` / `select`
- `list: true` で一覧の列にも表示。CSV入出力・印刷・変更履歴にも自動で反映されます。
- 値は各レコードの `extra`（JSON）に保存されるため、DB の変更は不要です。

## 2. 項目名・台帳名の変更、項目の非表示（custom/labels.json）

```json
{
  "assets": {
    "title": "医療情報機器台帳",
    "labels": {"location": "設置場所（部屋番号）"},
    "hide": ["mac_address"]
  }
}
```

台帳名: `assets` `systems` `zones` `departments` `staff` `vendors` `connections` `worklogs` `mdssds`
`backup_targets` `backup_checks` `contacts` `procedures` `drills` `documents` `trainings` `tasks` `vulnmatches`

## 3. 権限（custom/permissions.json）

ロール（`admin` `manager` `executive` `staff` `vendor`）ごとに、持たせる権限の一覧で**置き換え**ます。

```json
{ "staff": ["dashboard", "checklist.view", "tasks.view", "bcp.view", "docs.view", "training.view", "assets.view"] }
```

権限名の一覧は `medsecuritymanager/web.py` の `DEFAULT_PERMS` を参照。

## 4. チェックリスト項目マスタ（改訂版・独自の点検表）

1. 画面「チェックリスト → 項目マスタ」で現行版を「JSON書き出し」
2. `code`（例 `R9-facility`）、`edition`（例 `令和9年度版`）、`items` を新しい版に合わせて編集
3. 「版の取込」で取り込む（または `custom/checklists/` に置いて再起動／`python manage.py import-checklist file.json`）
4. 取り込んだ版が「使用中」になり、次に開始する点検から新しい項目が使われます

```json
{
  "code": "R9-facility", "kind": "facility", "edition": "令和9年度版",
  "title": "…チェックリスト（医療機関・薬局確認用）", "source": "通知番号など", "guideline": "第○版",
  "note": "記入上の注意",
  "items": [
    {"code": "1-①", "section_no": 1, "section": "体制構築", "scope": null,
     "text": "医療情報システム安全管理責任者を設置している。", "help": "解説", "guideline_refs": "経営管理編 3.1.2②",
     "onsite_check": false, "allow_na": false, "links": {"IT資産台帳": "/r/assets"}}
  ]
}
```

- `kind` は `facility`（医療機関確認用）／`vendor`（事業者確認用）
- 年度比較は `code`（項目番号）で対応づけるので、改訂後も同じ番号の項目は比較できます
- 院内独自の点検表（例: 年次のセキュリティ自己点検）も同じ形式で作れます

## 5. アカウントCSVの列対応（custom/import_profiles/accounts_<名前>.json）

システムが出力する CSV の列名が標準と違う場合に定義します。

```json
{
  "label": "○○電子カルテ 利用者一覧",
  "columns": {"account_id": "利用者コード", "display_name": "利用者名", "staff_code": "職員番号",
              "department": "所属", "is_admin": "権限グループ", "is_enabled": "利用区分", "last_login": "最終ログイン日時"},
  "admin_values": ["システム管理"],
  "disabled_values": ["利用停止"]
}
```

## 6. 画面・帳票の差し替え（custom/templates/）

`medsecuritymanager/templates/` と同じ相対パスでファイルを置くと、そちらが優先されます。
例: 立入検査用の印刷様式を自施設の様式にしたい → `custom/templates/checklist/print.html`

## 7. プラグイン（custom/plugins/*.py）

起動時に読み込まれ、`setup(hooks)` が呼ばれます。例は `custom/plugins/_example_nmap_import.py`（先頭の `_` を外すと有効）。

> **注意**
> - プラグインは本体と同じ権限で動く Python コードです。信頼できるものだけを置き、`custom/plugins/` への書込みは管理者に限定してください。
> - プラグインやテンプレートの差し替えは本体と一体となって動作するため、原則として AGPL-3.0-or-later の対象（派生物）となります。
>   改変版をネットワーク越しに利用させる場合はソースコードの提供が必要です。ソースを公開できない場合は商用ライセンスをご検討ください
>   （[COMMERCIAL-LICENSE.md](../COMMERCIAL-LICENSE.md)）。

| フック | 用途 |
|---|---|
| `hooks.asset_importers["key"] = {"label", "parse"}` | 資産の取込形式を追加（nmap・AD・端末管理ツール・IT資産管理ソフトの出力 等）。`parse(text)` は「項目ラベル→値」の dict のリストを返す |
| `hooks.account_importers["key"] = {"label", "parse"}` | アカウント一覧の独自形式。`parse(text)` は `account_id, display_name, staff_code, department, is_admin, is_enabled, last_login, is_shared` の dict のリスト |
| `hooks.alerts.append(fn)` | ダッシュボードの警告を追加（`level, category, title, detail, url, due`） |
| `hooks.menu.append({...})` | メニューを追加（`label, url, icon, perm`） |
| `hooks.route_setups.append(fn)` | `fn(app)` で Bottle のルートを追加（独自画面・独自帳票・API） |
| `hooks.on("record.saved", fn)` | 登録・更新時のイベント（`resource, obj, created`）。他システムへの連携に |
| `hooks.on("record.deleted", fn)` / `hooks.on("checklist.answered", fn)` | 削除・チェックリスト回答時のイベント |

台帳そのものを追加する場合は、プラグイン内でモデルを定義して `medsecuritymanager.resources.register(Resource(...))` を呼びます。

## 8. カスタマイズ案件になりやすいポイント

- 電子カルテ・部門システムごとのアカウント一覧の取込（CSV形式の個別対応、定期自動取込）
- 資産の自動収集（ネットワークスキャン、Active Directory、IT資産管理ツール連携）
- 施設独自の帳票（理事会報告、保健所提出用、委員会資料）
- 複数施設（法人内の病院・診療所・介護施設）の一括管理
- 研修管理システム（MedTraining Manager）・文書管理（MedDoc Manager）との連携
- SSO（院内 AD 認証）、通知（院内メール・チャット）

ご相談は 門王 https://monou.jp/contact へ。
