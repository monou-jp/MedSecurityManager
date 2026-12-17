# ライセンスについて（デュアルライセンス）

MedSecurityManager は **デュアルライセンス** で提供しています。利用者はどちらか一方を選べます。

| | オープンソース版 | 商用ライセンス版 |
|---|---|---|
| ライセンス | [GNU Affero General Public License v3.0 or later](LICENSE)（AGPL-3.0-or-later） | 著作権者との個別契約 |
| 費用 | 無償 | 有償 |
| 改変したソースコードの公開 | **必要**（改変版をネットワーク越しに利用させる場合も含む。AGPL 第13条） | **不要** |
| 改変版・組込み製品の再配布 | AGPL の条件（ソース提供・同一ライセンス）に従う | 契約で定める条件に従う |
| 保証・サポート | なし（AGPL 第15条・第16条） | 契約により提供可能 |

## オープンソース版（AGPL-3.0-or-later）で使う場合

院内でそのまま使う・設定ファイルや `custom/` で調整して使う、といった通常の利用は無償でできます。
次の点に注意してください。

- **改変版を院外・院内の利用者にネットワーク越しに使わせる場合**、その利用者に**改変版の完全なソースコード**を
  入手できるようにする必要があります（AGPL 第13条）。画面下部の「ソースコード」リンクは、この義務のために
  `config.ini` の `[web] source_url` で改変版のソースの場所に変更できます。
- `custom/plugins/` のプラグインや `custom/templates/` のテンプレートは本体と一体となって動作するため、
  原則として本体の派生物（AGPL の対象）になると考えてください。
- 改変版を配布する場合は、AGPL の全文と著作権表示を含め、同じライセンスで配布してください。

これは利用条件の概要であり、正確な条件は [LICENSE](LICENSE)（AGPL 本文）が優先します。

## 商用ライセンス版

次のような場合は、ソースコードの公開を条件としない**商用ライセンス**を個別にご提供します。

- 自社製品・クラウドサービス（SaaS）に組み込み、改変部分のソースコードを公開できない
- 医療機関向けに独自改修した版を、ソースコードを開示せずに提供したい
- 保証・サポート・SLA を契約で定めたい

ご相談窓口: 門王（monou.jp） **https://monou.jp/contact**

商用ライセンスの条件（対象範囲・期間・費用・サポート）は個別契約で定めます。

## 外部からの貢献とデュアルライセンス

デュアルライセンスを継続するため、プルリクエスト等で受け付けた貢献は、
[コントリビューター・ライセンス契約（CLA）](CLA.md) に同意いただいたものに限り取り込みます。
詳しくは [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

## 同梱しているサードパーティ製品

| 製品 | ライセンス |
|---|---|
| Bootstrap 5.3.8 | MIT |
| Bootstrap Icons 1.13.2 | MIT |
| Alpine.js 3.17.4 | MIT |
| htmx 2.0.11 | Zero-Clause BSD |

いずれも AGPL・商用ライセンスのどちらとも両立します（`medsecuritymanager/static/vendor/LICENSES.txt`）。
実行時に利用する Python ライブラリ（bottle・Jinja2・peewee・waitress 等）は同梱せず、各自インストールします。

---

## English summary

MedSecurityManager is dual-licensed:

1. **AGPL-3.0-or-later** — free of charge. If you modify the software and let users interact with it over a
   network, you must offer them the complete corresponding source code of your modified version (AGPL §13).
2. **Commercial license** — for use without the source-disclosure requirements of the AGPL (e.g. embedding in a
   proprietary product or SaaS). Contact: https://monou.jp/contact

Contributions are accepted only under the [Contributor License Agreement](CLA.md), which allows the copyright holder
to continue offering both licenses.
