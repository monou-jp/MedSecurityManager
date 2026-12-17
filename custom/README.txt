このフォルダは施設ごとのカスタマイズ置き場です（本体を更新しても上書きされません）。
  fields.json        台帳に項目を追加（fields.json.sample を参照）
  labels.json        項目名の変更・非表示・台帳名の変更
  permissions.json   ロールごとの権限の上書き
  templates/         画面テンプレートの差し替え（medsecuritymanager/templates と同じパスに置く）
  plugins/           プラグイン（*.py の setup(hooks) が起動時に呼ばれる）
  checklists/        チェックリスト項目マスタ（改訂版や独自の点検表のJSON）
  import_profiles/   アカウントCSVの列対応（accounts_<名前>.json）
詳細は docs/CUSTOMIZE.md を参照。
