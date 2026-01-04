# SecureDocQA

Markdown 仕様書向け・安全なドキュメント QA／差分検知 API

SecureDocQA は、仕様書を安全に管理し、質問応答（QA）や仕様差分の検知を行うための軽量な API 基盤です。
FastAPI + Embeddings + LLM を用いて、「読むだけでなく、仕様の不整合を見つける」ことを目的としています。

---

## 背景（Why）

システム開発の現場で、以下のような課題が日常的に発生します。

- 機能仕様書・DB 定義書・補足資料が別ファイルで管理され、レビュー時に差分を見落とす
- 検索・比較・自動チェックが難しい

本プロジェクトでは、
仕様書を機械が理解・比較できる形（Markdown）で扱い、
QA と差分検知を両立させる仕組みを構築することを目的としました。

---

## このプロジェクトで実現したこと（What）

### 1. Markdown 仕様書を前提とした安定した RAG 構成

- Markdown（.md）を一次情報として採用
- 見出し（`#`, `##`, `###`）単位でチャンキング
- 文字化け・構造崩壊を回避し、高精度な検索・抽出を実現

---

### 2. 安全なドキュメント管理（認証・可視性制御）

- ユーザー登録・ログイン機能
- ドキュメントは public / private を指定してアップロード可能
- private ドキュメントは `user:{user_id}` 単位でアクセス制御

業務仕様書を前提としたセキュアな設計になっています。

---

### 3. 仕様書 QA（Extractive / RAG）

- アップロードした仕様書に対して質問応答が可能
- 回答は 引用箇所付きで出力します。

---

### 4. 仕様書間の差分検知（比較 API）

- 2 つのドキュメントを指定し、キーワードを軸に差分を検出
- 例：
  - 詳細設計書：「論理削除を行う」
  - テーブル定義書：`is_deleted` / `deleted_at` が存在しない
    → 設計と DB 定義の不整合を検知

---

## 技術スタック（How）

### バックエンド

- FastAPI
- SQLAlchemy（PostgreSQL）
- Chroma（永続ベクトル DB）
- LangChain + Anthropic Claude

### LLM / Embeddings

- Anthropic Claude（`langchain_anthropic`）

---

## 全体構成

- FastAPI (`main.py`)
  - 認証
  - ドキュメントアップロード
  - チャンキング & ベクトル化
  - QA / 比較 API
- Chroma
  - `./data/chroma` に永続化

---

## クイックスタート

### 1. 仮想環境の作成（Windows PowerShell）

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

## API 使用例 (詳細)

以下に主要な API エンドポイントの使い方とサンプルレスポンス例を示します。

- Register (新規登録)

```bash
curl -X POST http://127.0.0.1:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"secret"}'
```

成功レスポンス (201/200):

```json
{
  "id": 1,
  "email": "me@example.com",
  "message": "User registered successfully"
}
```

- Login (ログイン → トークン取得)

```bash
curl -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"secret"}'
```

成功レスポンス:

```json
{
  "access_token": "<TOKEN>",
  "token_type": "bearer",
  "expires_in": 3600
}
```

- Upload document (ファイルアップロード)

`POST /docs/upload` は multipart/form-data を受け取ります。

例:

```bash
curl -X POST http://127.0.0.1:8000/docs/upload \
  -H "Authorization: Bearer <TOKEN>" \
  -F "file=@./docs/spec.md" \
  -F "visibility=private"
```

成功レスポンス例:

```json
{
  "doc_id": 10,
  "filename": "spec.md",
  "visibility": "private",
  "classification": "user:2",
  "chunks": 12,
  "message": "Document uploaded successfully"
}
```

- Compare by keyword (差分検査)

`POST /docs/compare-by-keyword` に `doc_id1`, `doc_id2`, `keyword` を指定します。

```bash
curl -X POST http://127.0.0.1:8000/docs/compare-by-keyword \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <TOKEN>' \
  -d '{"doc_id1":9,"doc_id2":10,"keyword":"論理削除"}'
```

レスポンス例 (差分あり):

```json
{
  "keyword": "論理削除",
  "doc1_result": {
    "doc_id": 9,
    "filename": "spec.md",
    "found": true,
    "extracted_content": "..."
  },
  "doc2_result": {
    "doc_id": 10,
    "filename": "table.md",
    "found": false,
    "extracted_content": "見つかりませんでした"
  },
  "difference_analysis": "...具体的な修正提案...",
  "has_difference": true
}
```

- QA (質問応答)

`POST /qa` では `question` と `mode` (extractive|rag) を指定します。

```bash
curl -X POST http://127.0.0.1:8000/qa \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <TOKEN>' \
  -d '{"question":"論理削除の運用は？","top_k":4,"mode":"extractive"}'
```

レスポンス例 (extractive):

```json
{
  "mode": "extractive",
  "answer": "（LLM生成なし）関連箇所の抜粋です：...",
  "citations": [
    { "doc_id": 9, "page": 0, "source": "spec.md", "snippet": "..." }
  ]
}
```

- Debug: document chunks

`GET /docs/{doc_id}/debug` はドキュメントのチャンクを確認するデバッグ用エンドポイントです（認証要）。

```bash
curl -X GET http://127.0.0.1:8000/docs/10/debug -H 'Authorization: Bearer <TOKEN>'
```

レスポンスはチャンク数や先頭チャンクのプレビュー等を返します。

---
