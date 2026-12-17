# 導入手順

- [共通: 最初に決めること](#共通-最初に決めること)
- [A. 院内サーバ（Linux）で常駐させる【推奨】](#a-院内サーバlinuxで常駐させる推奨)
- [B. Windows サーバ・PC で動かす](#b-windows-サーバpc-で動かす)
- [C. Docker で動かす](#c-docker-で動かす)
- [D. 既存の Apache（院内）・レンタルサーバ（CGI）](#d-既存の-apache院内レンタルサーバcgi)
- [E. 公開デモサイトとして動かす](#e-公開デモサイトとして動かす)
- [F. PostgreSQL を使う場合](#f-postgresql-を使う場合)
- [オフライン導入](#オフライン導入インターネットに出られない院内サーバ)
- [HTTPS 化（リバースプロキシ）](#https-化リバースプロキシ)
- [セキュリティ設定チェックリスト](#セキュリティ設定チェックリスト)
- [バージョンアップ](#バージョンアップ)
- [困ったときは](#困ったときは)

## 共通: 最初に決めること

- **データの置き場所**（`data/`）: DB・添付ファイル・バックアップ・Cookie 署名用の秘密鍵（`.secret_key`）が入ります。
  Web公開ディレクトリの外に置き、バックアップ対象にしてください。
- **設定ファイル**: `config.sample.ini` を `config.ini` にコピーして編集します。設定項目はファイル内のコメント参照。
  すべての設定は環境変数 `MSM_<セクション>_<キー>`（例: `MSM_SECURITY_COOKIE_SECURE=true`）でも指定できます。
- 初回アクセスで**初期設定ウィザード**が起動し、施設名・最初の管理者・部署・職員・主なシステムを登録します。
  **最初の管理者を作成するまでは、サーバに到達できる誰でもウィザードを開けます。**
  設置後すぐに管理者を作成するか、`[security] setup_token` を設定してください
  （コマンドで作る場合: `python manage.py create-admin <ユーザー名>`）。

---

## A. 院内サーバ（Linux）で常駐させる【推奨】

```bash
sudo useradd -r -m -d /opt/medsecuritymanager msm
sudo -u msm -i
cd /opt/medsecuritymanager
git clone https://github.com/monou-jp/MedSecurityManager.git app
cd app
python3 -m venv venv
venv/bin/pip install -r requirements.txt     # 閉域網の場合は下記「オフライン導入」参照
cp config.sample.ini config.ini              # 必要に応じて編集
chmod 600 config.ini
venv/bin/python manage.py initdb
venv/bin/python manage.py create-admin admin # 最初の管理者（ウィザードで作る場合は省略可）
```

常駐化（systemd）の例 `/etc/systemd/system/medsecuritymanager.service`:

```ini
[Unit]
Description=MedSecurityManager
After=network.target

[Service]
User=msm
WorkingDirectory=/opt/medsecuritymanager/app
ExecStart=/opt/medsecuritymanager/app/venv/bin/waitress-serve --listen=127.0.0.1:8080 --threads=8 wsgi:application
Restart=always
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now medsecuritymanager
```

上の例は `127.0.0.1` で待ち受け、前段の nginx / Apache で HTTPS 化する構成です（[HTTPS 化](#https-化リバースプロキシ)）。
HTTPS を使わず院内LANから直接アクセスさせる場合は `--listen=0.0.0.0:8080` とし、ファイアウォールで院内のみ許可してください。

定期バックアップ（cron の例。毎日2時、14世代保持）:

```cron
0 2 * * * cd /opt/medsecuritymanager/app && venv/bin/python manage.py backup --keep 14 >/dev/null
```

## B. Windows サーバ・PC で動かす

1. Python 3（python.org のインストーラ）をインストール（「Add python.exe to PATH」にチェック）
2. フォルダ（例 `C:\MedSecurityManager`）にソース一式を展開（GitHub の「Code → Download ZIP」でも可）
3. コマンドプロンプトで:
   ```bat
   cd C:\MedSecurityManager
   py -m venv venv
   venv\Scripts\pip install -r requirements.txt
   copy config.sample.ini config.ini
   venv\Scripts\python manage.py runserver --host 0.0.0.0 --port 8080
   ```
4. 常駐させる場合は「タスクスケジューラ」で「コンピューターの起動時」に上記の `runserver` コマンドを登録するか、
   [NSSM](https://nssm.cc/) 等でサービス化します（`waitress` がインストールされていれば自動で使われます）。
5. Windows ファイアウォールで 8080 番ポートを院内ネットワークからのみ許可します。
6. 定期バックアップはタスクスケジューラで `venv\Scripts\python manage.py backup --keep 14` を毎日実行します。

## C. Docker で動かす

```bash
git clone https://github.com/monou-jp/MedSecurityManager.git
cd MedSecurityManager
docker compose up -d          # → http://localhost:8080/ で初期設定ウィザード
```

- データ（DB・添付・バックアップ・秘密鍵・`config.ini`）は名前付きボリューム `msm-data`（コンテナ内 `/data`）に保存されます。
- 設定は `docker-compose.yml` の `environment` に `MSM_<セクション>_<キー>` で指定します。
  `/data/config.ini` を置いて設定することもできます。
- 既定では `127.0.0.1:8080` だけで待ち受けます。院内の他の端末から使う場合は `ports` を `"8080:8080"` に変更してください。
- デモデータで試す: `docker compose run --rm app python manage.py seed-demo`
- 管理コマンド: `docker compose exec app python manage.py backup` など
- カスタマイズ（`custom/`）を使う場合は、`docker-compose.yml` のコメントを外して `./custom` をマウントします。

## D. 既存の Apache（院内）・レンタルサーバ（CGI）

Xserver・ロリポップ等のレンタルサーバや、院内の既存 Apache でも CGI として動作します。

1. ソース一式をアップロード（例 `public_html/medsecuritymanager/`）
2. 依存ライブラリをソースと同じ場所の `lib/` に入れる（サーバの SSH で、または手元で作ってアップロード）:
   ```bash
   pip install -t lib bottle Jinja2 peewee MarkupSafe
   ```
3. `index.cgi` の1行目をサーバの Python パスに合わせ、パーミッションを 705（または 755）に
   （Windows で編集する場合は改行コードを LF のまま保存してください。CRLF になると CGI が動きません）
4. `htaccess.sample` を `.htaccess` にリネーム（`data/` `custom/` `config.ini` などへの直接アクセスを遮断します）
5. `config.ini` を作成し、次を設定:
   - **`[security] setup_token`**（必須。インターネットから到達できるため、ウィザードの乗っ取りを防ぎます）
   - **`[paths] data_dir` を公開ディレクトリの外に**（例: `/home/アカウント/msm-data`）
   - URL から index.cgi を隠す場合は `[web] base_path = /medsecuritymanager`（設置したパス）
   - HTTPS で運用する場合は `[security] cookie_secure = true`
6. ブラウザで開くと初期設定ウィザードが始まります

注意:

- CGI はアクセスのたびに起動するため、表示に 0.5〜1 秒程度かかります。院内の多人数運用では A / B / C を推奨します。
- 患者情報は扱いませんが、職員のアカウント情報・機器構成・外部接続点の情報を扱います。レンタルサーバで実運用する場合は、
  HTTPS・IP 制限（.htaccess の `Require ip`）・管理者の二要素認証必須化（`require_2fa_for_admin = true`）を必ず設定してください。

## E. 公開デモサイトとして動かす

`config.ini`:

```ini
[demo]
enabled = true
reset_hours = 24
```

```bash
python manage.py reset-demo     # デモデータ投入（既存データは消えます）
```

- ログイン画面にデモアカウントが表示され、上部に「公開デモ」帯が出ます。
- `reset_hours` 経過後の最初のアクセスで自動的に初期状態へ戻ります（cron 不要）。cron が使えるなら
  `0 4 * * * cd /path && python3 manage.py reset-demo` でも構いません。
- デモモードでは、パスワード・二要素認証の変更と既存ユーザーの変更はできません（他の閲覧者が使えなくなるのを防ぐため）。
- **デモモードでは誰でも管理者としてログインできます。実データを入れる環境では絶対に有効にしないでください。**

## F. PostgreSQL を使う場合

```bash
pip install psycopg2-binary
```

```ini
[database]
url = postgresql://msm:パスワード@localhost:5432/medsecuritymanager
```

`python manage.py initdb` でテーブルが作られます。バックアップは `pg_dump` を併用してください（[OPERATION.md](OPERATION.md)）。

## オフライン導入（インターネットに出られない院内サーバ）

インターネットに接続できる PC で（院内サーバと同じ OS・Python のバージョンで実行してください）:

```bash
pip download -r requirements.txt -d wheels
```

`wheels/` をソースと一緒に院内サーバへ持ち込み:

```bash
pip install --no-index --find-links wheels -r requirements.txt
```

画面の CSS/JS（Bootstrap・Alpine.js・htmx・Bootstrap Icons）は同梱済みのため、外部への通信は発生しません。

## HTTPS 化（リバースプロキシ）

nginx の例（waitress は `127.0.0.1:8080` で待ち受け）:

```nginx
server {
    listen 443 ssl;
    server_name msm.example.local;
    ssl_certificate     /etc/ssl/msm.crt;
    ssl_certificate_key /etc/ssl/msm.key;
    client_max_body_size 25m;          # 添付ファイルの上限（[upload] max_mb）より少し大きく

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }
}
```

`config.ini`:

```ini
[security]
cookie_secure = true
trust_proxy = true     ; 操作ログに実際の接続元IPを記録（プロキシ経由でしか到達できない場合のみ true）
```

院内CAや自己署名証明書を使う場合は、各端末に証明書を配布してください。

## セキュリティ設定チェックリスト

運用を始める前に確認してください。

- [ ] 院内ネットワークからのみアクセスできる（インターネットに直接公開していない／レンタルサーバなら IP 制限している）
- [ ] HTTPS で運用し、`cookie_secure = true` にしている
- [ ] 最初の管理者を作成済み（または `setup_token` を設定済み）
- [ ] 管理者に二要素認証を必須化している（`require_2fa_for_admin = true`）
- [ ] `[demo] enabled = false` になっている
- [ ] `data/`・`config.ini`・`custom/` が Web から参照できない（CGI なら `.htaccess` を設置し、`data_dir` を公開ディレクトリ外に）
- [ ] `config.ini` と `data/.secret_key` を本システムの実行ユーザー以外が読めない（Linux なら `chmod 600`）
- [ ] リバースプロキシ配下でない場合は `trust_proxy = false` のまま
- [ ] `python manage.py backup` を定期実行し、バックアップを別媒体に保管している
- [ ] 保守ベンダー用アカウントは、所属ベンダーを正しく選択して発行している（自社分以外は見えません）
- [ ] 退職・異動した職員の本システムのアカウントを無効化している（「ユーザー・権限」画面）

本システムはチェックリスト2-⑦（パスワード方針）・2-⑪（二要素認証）・2-⑬（操作ログ）の考え方に沿った機能を持っていますが、
最終的な安全管理は施設の運用によります。

## バージョンアップ

1. `python manage.py backup` でバックアップを取る
2. 新しい版を取得する（`git pull`、または `config.ini`・`data/`・`custom/` 以外のファイルを新しい版で上書き）
3. `pip install -r requirements.txt` で依存ライブラリを更新
4. 再起動（新しいテーブル・列は起動時に自動で追加されます。列の削除・型変更を伴う版は、リリースノートの移行手順に従ってください）

Docker の場合は `git pull && docker compose up -d --build` です。

### 旧名称（MedSecBoard）からの移行

- パッケージ名が `medsecboard` → `medsecuritymanager` に、環境変数の接頭辞が `MSB_` → `MSM_` に変わりました。
- 既定の DB ファイル名が `data/medsecboard.db` → `data/medsecuritymanager.db` に変わりました。
  既存のデータを使い続けるには、ファイル名を変更するか `config.ini` で `[database] url = sqlite:///data/medsecboard.db` を指定してください。
- ログイン Cookie 名が変わるため、移行後は全員再ログインが必要です。
- 旧名称のバックアップ zip も `python manage.py restore` で復元できます。

## 困ったときは

| 症状 | 確認すること |
|---|---|
| 「CSRFトークンが一致しません」 | ブラウザを再読込してやり直す。HTTP で運用しているのに `cookie_secure = true` になっていないか |
| ログインしてもすぐログイン画面に戻る | 同上（`cookie_secure`）。リバースプロキシのパスと `[web] base_path` が一致しているか |
| CGI で 500 エラー | `index.cgi` の1行目の Python パス、パーミッション、改行コード（LF）、`lib/` に依存ライブラリがあるか |
| 二要素認証のコードが通らない | スマホとサーバの時刻がずれていないか（NTP で同期） |
| 管理者がロックされた | 別の管理者が「ユーザー・権限」でロック解除。管理者が1人なら `lockout_minutes` 経過を待つか、`python manage.py create-admin` で別の管理者を作成 |
