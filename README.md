# 日本株 IR 情報収集エージェント

GitHub Actions で毎営業日 JST 19:00 に自動実行し、監視銘柄の IR 開示を取得・要約して Obsidian Vault に保存するシステムです。

---

## システム概要

```
[TDnet 非公式 API]          [EDINET API]
        |                        |
        v                        v
  当日の開示リスト取得      当日の開示リスト取得
        |                        |
   証券コードでフィルタ    企業名で部分一致フィルタ
        |                        |
   PDF テキスト抽出 (最大5P)    (本文なし)
        |                        |
        +----------+-------------+
                   |
              Gemini API
           (3〜5行の投資家向け要約)
                   |
         +---------+---------+
         |                   |
  個別ノート保存         日次サマリ更新
  IR/{code}_{会社名}/    IR/_daily/
  {YYYY-MM-DD}.md        {YYYY-MM-DD}.md
         |
  .cache/processed_ids.json に ID 記録
  (GitHub Actions Cache で永続化)
```

---

## セットアップ手順

### Step 1: GitHub リポジトリ作成

1. [github.com/new](https://github.com/new) でリポジトリを作成します。
2. **Public** にすることを推奨します。Private リポジトリでは GitHub Actions の無料枠が月 2,000 分に制限されますが、Public であれば無制限です。
3. このリポジトリのファイルをすべてプッシュしてください。

```bash
git init
git add .
git commit -m "first commit"
git remote add origin https://github.com/<あなたのユーザー名>/<リポジトリ名>.git
git push -u origin main
```

---

### Step 2: Gemini API キー取得

1. [Google AI Studio](https://aistudio.google.com/) にアクセスします。
2. 右上の **「Get API key」** をクリックします。
3. 「Create API key」で新しいキーを生成します。
4. **無料・クレジットカード不要** で利用できます（2025年時点）。
5. 生成されたキーをコピーして保管してください。

---

### Step 3: EDINET API キー取得

1. [EDINET（金融庁）](https://disclosure.edinet-fsa.go.jp/) にアクセスします。
2. 画面右上「EDINET API」または「API利用登録」からユーザー登録します。
3. 登録後、マイページから API キーを発行します。
4. **無料** で利用できます。

---

### Step 4: GitHub Secrets への登録

1. GitHubリポジトリの **Settings → Secrets and variables → Actions** を開きます。
2. **「New repository secret」** を2回クリックして以下を登録します。

| Secret 名 | 値 |
| --- | --- |
| `GEMINI_API_KEY` | Step 2 で取得したキー |
| `EDINET_API_KEY` | Step 3 で取得したキー |

---

### Step 5: stocks.json の編集

`stocks.json` に監視したい銘柄を追加・削除します。形式は `"証券コード": "企業名"` です。

```json
{
  "7203": "トヨタ自動車",
  "6758": "ソニーグループ",
  "9999": "新しい銘柄名"
}
```

> **企業名は EDINET の `filerName` と部分一致で照合**するため、正式社名に近い表記を使ってください。

---

### Step 6: Obsidian Git プラグイン設定

Obsidian で自動取得した IR ノートを参照するには、**Obsidian Git** プラグインを使います。

1. Obsidian → 設定 → コミュニティプラグイン → **Obsidian Git** をインストール
2. プラグイン設定で以下を設定します。
   - **Vault のルート** を Git リポジトリの `obsidian_vault/` フォルダに設定
   - **Auto pull interval**: 60（分）など好みの間隔
3. 毎日 JST 19:00 以降に Obsidian を開くと IR ノートが同期されます。

---

## 生成されるノートのサンプル

### 個別ノート: `obsidian_vault/IR/7203_トヨタ自動車/2024-05-10.md`

```markdown
---
company: トヨタ自動車
code: 7203
date: 2024-05-10
tags: [IR, 日本株, "7203"]
---

### 19:03 | 2024年3月期 決算短信（連結）

- **ソース**: [https://...](https://...)

売上高は45.0兆円（前期比+21%）と過去最高を更新。営業利益は5.3兆円で計画を大幅上回る。
EPS は1,018円、配当は前期比40円増の75円に。為替メリットが主な増益要因で、
今期業績予想は保守的な設定のため株価インパクトはやや**ポジティブ**。

---
```

### 日次サマリ: `obsidian_vault/IR/_daily/2024-05-10.md`

```markdown
# IR 日次サマリ 2024-05-10

| 時刻 | 銘柄コード | 企業名 | タイトル | ソース |
| --- | --- | --- | --- | --- |
| 19:03 | 7203 | トヨタ自動車 | 2024年3月期 決算短信 | [リンク](...) |
| 19:15 | 6758 | ソニーグループ | 第4四半期 業績補足 | [リンク](...) |

## 各銘柄の要約

### 7203 トヨタ自動車 — 2024年3月期 決算短信

売上高は45.0兆円（前期比+21%）...（以下省略）
```

---

## 費用まとめ

| 項目 | 費用 |
| --- | --- |
| GitHub Actions（Public リポジトリ） | **無料**（無制限） |
| Gemini API（Flash Lite） | **無料**（無料枠あり） |
| EDINET API | **無料** |
| TDnet 非公式 API | **無料** |
| **合計** | **¥0 / 月** |

---

## カスタマイズ方法

### 銘柄を追加する

`stocks.json` に追記するだけです。

```json
"4755": "楽天グループ"
```

### 実行時刻を変更する

`.github/workflows/ir_agent.yml` の `cron` 行を編集します（UTC 表記）。

```yaml
- cron: "0 9 * * 1-5"  # UTC 09:00 = JST 18:00 に変更する場合
```

### Gemini モデルを変更する

`ir_agent.py` の定数を変更します。

```python
GEMINI_MODEL = "gemini-2.5-flash"  # より高性能なモデルに変更
```

> モデル変更時は [Google AI Studio](https://aistudio.google.com/) で利用可能なモデル ID を確認してください。無料枠の有無もあわせて確認することを推奨します。

### 要約の行数・スタイルを変更する

`ir_agent.py` の `summarize()` 関数内の `prompt` 変数を編集してください。
